# -*- coding: utf-8 -*-
"""扫描收件箱：识别支付宝/微信账单文件，规范化成统一账单。"""
from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

from ..models import Bill
from .alipay import parse_alipay
from .wechat import parse_wechat
from .family_card import is_family_card_image, parse_family_card_image


def _decode(raw: bytes) -> list:
    """尝试多种编码读取文本行。支付宝旧导出为 GBK，新导出为 UTF-8。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码，请确认是支付宝/微信导出的账单文件")


def _parse_text(content: list, keep_neutral: bool):
    for parser in (parse_alipay, parse_wechat):
        try:
            bills = parser(content, keep_neutral=keep_neutral)
        except Exception:
            continue
        if bills is not None:
            return bills
    return None


def _parse_excel(p, keep_neutral: bool):
    """尝试解析 Excel 文件（微信账单）"""
    try:
        import openpyxl
    except ImportError:
        return None
    
    try:
        wb = openpyxl.load_workbook(p, read_only=True)
        ws = wb.active
        
        # 查找数据行
        header_i = None
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if not row or not row[0]:
                continue
            row_data = [str(cell) if cell is not None else "" for cell in row]
            names = [c.strip() for c in row_data]
            
            # 检查是否是微信账单格式
            if (names and names[0] == "交易时间" and 
                "交易对方" in names and "商品" in names):
                header_i = i
                break
            elif (names and names[0] == "交易时间" and 
                  "交易对方" in names):
                header_i = i
                break
            # 支持实际文件格式
            elif (names and names[0] == "交易时间" and 
                  "交易对方" in names and "金额(元)" in names):
                header_i = i
                break
        
        if header_i is None:
            return None
        
        # 读取数据
        bills = []
        names = None
        all_lines = []
        
        # 找到真正的表头行（header_i + 1）
        true_header_i = header_i + 1
        
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i < true_header_i:
                # 使用真正的表头行
                if i == true_header_i - 1:
                    names = [str(cell) if cell is not None else "" for cell in row]
                continue
            if not row or not row[0]:
                continue
            
            row_data = [str(cell) if cell is not None else "" for cell in row]
            if len(row_data) < len(names):
                row_data.extend([""] * (len(names) - len(row_data)))
            
            # 构建类似CSV的行数据
            fake_row = []
            for name in names:
                j = names.index(name)
                fake_row.append(row_data[j])
            
            # 将列表转换为CSV格式的字符串
            fake_row_str = ",".join(fake_row)
            all_lines.append(fake_row_str)
        
        wb.close()
        
        # 添加表头行
        if names and all_lines:
            header_str = ",".join(names)
            all_lines.insert(0, header_str)
            return parse_wechat(all_lines, keep_neutral)
        
        return None
    except Exception:
        return None


def _drop_zero_amount(bills: list):
    """剔除金额为 0 的记录，返回 (保留列表, 剔除数量)。"""
    kept = [b for b in bills if round(b.amount, 2) != 0]
    return kept, len(bills) - len(kept)


def _dedup(bills: list) -> list:
    """跨支付宝/微信去重（同一笔消费可能两个平台都出现）。"""
    seen = set()
    out = []
    for b in bills:
        key = (b.month, b.tx_time, b.merchant, b.description, round(b.amount, 2))
        if key in seen:
            continue
        seen.add(key)
        out.append(b)
    out.sort(key=lambda b: b.tx_time)
    return out


def _is_qinqin(b) -> bool:
    """支付宝账单里商品名/对方含「亲情卡」的记录。"""
    return b.source == "alipay" and "亲情卡" in (b.description or b.merchant or "")


def _record_to_bill(r: dict):
    """把一条亲情卡截图明细转成 Bill（金额为原始值，退款随后统一扣除）。"""
    if round(r["amount"], 2) <= 0:
        return None
    tx_time = f"{r['month']}-{r['day']:02d} {r['hour']:02d}:{r['minute']:02d}:00"
    return Bill(
        source="alipay",
        tx_time=tx_time,
        month=r["month"],
        bill_type="支出",
        amount=round(r["amount"], 2),
        refund=round(r["refund"], 2),
        merchant=r["merchant"] or "亲情卡",
        description="亲情卡",
        pay_method="亲情卡",
        status="交易成功",
    )


def _match_record(bill_amount: float, rec: dict):
    """Return 'gross', 'net' or None.

    Alipay may export either the gross amount or the amount already reduced by
    a partial refund; screenshots always show the gross amount plus the refund.
    """
    gross = round(rec["amount"], 2)
    if abs(gross - bill_amount) < 0.005:
        return "gross"
    if abs(round(rec["amount"] - rec["refund"], 2) - bill_amount) < 0.005:
        return "net"
    return None


def _dedup_fc_records(records: list) -> list:
    """Merge the same transaction captured in overlapping or duplicated screenshots."""
    best = {}
    for rec in records:
        key = (rec["month"], rec["day"], rec["hour"], rec["minute"],
               round(rec["amount"], 2))
        if key not in best or len(rec.get("merchant") or "") > len(best[key].get("merchant") or ""):
            best[key] = rec
    return list(best.values())


def _apply_family_card(bills: list, records: list) -> list:
    """用亲情卡截图明细补全支付宝亲情卡记录。

    - 能按「月份+日期+金额」匹配上的：用截图的商品名替换，退款取两者较大值；
    - 支付宝里没有的截图记录：补成新账单；
    - 截图里没有的支付宝亲情卡记录：保留原记录（无商品名）并提示。
    退款统一在 _apply_refunds 里扣除。
    """
    qinqin = [b for b in bills if _is_qinqin(b)]
    others = [b for b in bills if not _is_qinqin(b)]

    if not qinqin:
        extra = [b for b in (_record_to_bill(r) for r in records) if b]
        return others + extra

    used = [False] * len(records)
    unmatched = 0
    for b in qinqin:
        day = int(b.tx_time[8:10]) if len(b.tx_time) >= 10 and b.tx_time[8:10].isdigit() else -1
        amt = round(b.amount, 2)
        hit = None
        matched_on = None
        for i, r in enumerate(records):
            if used[i] or r["month"] != b.month or r["day"] != day:
                continue
            matched_on = _match_record(amt, r)
            if matched_on:
                hit = i
                break
        if hit is None:
            unmatched += 1
            continue
        used[hit] = True
        if records[hit]["merchant"]:
            b.merchant = records[hit]["merchant"]
        if matched_on == "gross":
            b.refund = max(b.refund, records[hit]["refund"])

    extra = [b for b in (_record_to_bill(r) for i, r in enumerate(records) if not used[i]) if b]

    if unmatched:
        print(f"提示：{unmatched} 笔亲情卡未在截图里找到明细，已保留支付宝原始记录（无商品名）。")

    return others + qinqin + extra


def _apply_refunds(bills: list) -> list:
    """按退款金额扣减支出账单；全额退款（净额<=0）的不计入。"""
    out = []
    for b in bills:
        if b.bill_type == "支出" and b.refund > 0:
            net = round(b.amount - b.refund, 2)
            if net <= 0.005:      # 已全额退款，不计入
                continue
            b.amount = net
        out.append(b)
    return out


def _archive_done(inbox: Path, used_files: set) -> int:
    """把已处理的输入文件移动到 inbox/done/ 下，避免下次重复处理。"""
    if not used_files:
        return 0
    done_dir = inbox / "done"
    done_dir.mkdir(exist_ok=True)
    moved = 0
    for name in sorted(used_files):
        src = Path(name)
        if not src.is_file():
            continue
        dst = done_dir / src.name
        if dst.exists():
            i = 1
            while dst.exists():
                dst = done_dir / f"{src.stem}_{i}{src.suffix}"
                i += 1
        try:
            shutil.move(str(src), str(dst))
            moved += 1
        except OSError as e:
            print(f"归档 {src.name} 失败：{e}")
    return moved


def _want_months(cfg):
    """把 config/命令行的 month 归一成月份集合；未指定时返回 None。

    支持：字符串 "2025-01"、逗号分隔 "2025-01,2025-02"、
    列表 ["2025-01", "2025-02"]、以及 ["2025-01,2025-02"]（命令行 --month 会这样传）。
    """
    raw = cfg.get("month")
    if not raw:
        return None
    if isinstance(raw, str):
        raw = [raw]
    months = set()
    for item in raw:
        for m in str(item).split(","):
            m = m.strip()
            if m:
                months.add(m)
    return months or None


def fetch_all(cfg) -> list:
    keep = bool(cfg.get("keep_neutral_rows", False))
    want_months = _want_months(cfg)

    inbox = cfg.path("inbox_dir")
    files = sorted(p for p in inbox.iterdir() if p.is_file())
    if not files:
        print("收件箱中没有文件，请把支付宝/微信导出的账单放进来。")
        return []

    bills = []
    images = []
    file_months = {}          # 输入文件 -> 它包含的月份集合，用于决定是否归档
    for p in files:
        if is_family_card_image(p):
            images.append(p)
            continue
        got = None
        if p.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(p) as z:
                    for name in z.namelist():
                        if name.lower().endswith((".csv", ".txt")):
                            raw = z.read(name)
                            lines = _decode(raw)
                            got = _parse_text(lines, keep)
                            if got:
                                break
            except (zipfile.BadZipFile, ValueError) as e:
                print(f"跳过 {p.name}: {e}")
        elif p.suffix.lower() == ".xlsx":
            # 尝试解析Excel文件（微信账单）
            got = _parse_excel(p, keep)
        elif p.suffix.lower() in (".csv", ".txt"):
            try:
                got = _parse_text(_decode(p.read_bytes()), keep)
            except ValueError as e:
                print(f"跳过 {p.name}: {e}")

        if got:
            file_months[str(p)] = {b.month for b in got}
            bills.extend(got)
            print(f"解析 {p.name}: {len(got)} 笔")
        else:
            print(f"跳过 {p.name}: 不是可识别的支付宝/微信账单")

    # Collapse duplicate imports first: family-card matching only renames one
    # copy, and the final dedupe cannot merge named and unnamed copies.
    bills = _dedup(bills)

    # 亲情卡消费记录截图 -> 补全支付宝里的亲情卡记录
    fc_records = []
    cache_dir = cfg.path("output_dir") / "ocr_cache"
    for p in images:
        recs = parse_family_card_image(p, cache_dir=cache_dir)
        if recs:
            file_months[str(p)] = {r["month"] for r in recs}
            fc_records.extend(recs)
            print(f"解析 {p.name}: 亲情卡明细 {len(recs)} 笔")
        else:
            print(f"跳过 {p.name}: 未能从图片识别出亲情卡明细")
    if fc_records:
        bills = _apply_family_card(bills, _dedup_fc_records(fc_records))

    # 扣除退款（支付宝「成功退款」+ 亲情卡截图退款），全额退款的不计入
    bills = _apply_refunds(bills)

    if not bills:
        print("没有解析出任何账单记录。")
        return []

    if want_months:
        bills = [b for b in bills if b.month in want_months]
    bills = _dedup(bills)

    # 跳过金额为 0 的记录（如医保全额支付、0 元订单）
    if not cfg.get("keep_zero_amount", False):
        kept, dropped = _drop_zero_amount(bills)
        if dropped:
            print(f"跳过 {dropped} 笔金额为 0 的记录")
        bills = kept

    months = sorted({b.month for b in bills})
    print(f"共 {len(bills)} 笔（去重后），月份：{', '.join(months)}")

    # 把已处理的输入文件归档到 inbox/done/，避免下次重复处理。
    # 只有「文件里所有月份都被本次处理」时才归档：跨月文件若只处理了部分月份，
    # 则保留在 inbox，供下次处理其余月份。
    if cfg.get("archive_done", True):
        used = {name for name, ms in file_months.items()
                if ms and (want_months is None or ms <= want_months)}
        moved = _archive_done(inbox, used)
        if moved:
            print(f"已归档 {moved} 个文件到 {inbox / 'done'}")

    return bills