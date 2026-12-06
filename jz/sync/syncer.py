# -*- coding: utf-8 -*-
"""从随手记导出的账本文件同步真实使用的分类到 config.json。

用法：python run.py sync [--dry-run]
前提：把随手记导出的账本（Excel .xlsx / CSV / ZIP，含「分类」列，网页版 suishouji.com
或 App 导出）放进 data/history。注意只有账本里实际用过的分类才会被同步进来
（在随手记里定义过、但从未使用的分类不会出现在导出记录中）。
"""
from __future__ import annotations

import csv
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

SUPPORTED_SUFFIXES = (".csv", ".txt", ".xlsx", ".zip")
CATEGORY_COLS = ("分类", "一级分类")
SUBCATEGORY_COLS = ("子分类", "二级分类")
ACCOUNT_COLS = ("账户", "账户1", "资金账户", "账户名称")
NO_SUB = ("无", "-", "—")      # 导出里表示「没有子分类」的占位值
_HEADER_SCAN = 10              # 表头可能不在第一行（前面有导出说明文字）


def _decode_lines(raw: bytes) -> list:
    """把 csv 原始字节按 UTF-8 / GB18030 解码成文本行。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码")


def _read_rows(p):
    """按行读取单个账本文件，返回「单元格列表」结构，兼容 Excel 与纯文本/CSV。

    - .xlsx：用 openpyxl 读单元格（需要 pip install openpyxl）
    - 其他：先按 UTF-8/GB18030 解码，再用 csv.reader 拆成单元格
    """
    if p.suffix.lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise ValueError(f"读取 {p.name} 需要先安装 openpyxl：pip install openpyxl")
        wb = openpyxl.load_workbook(p, read_only=True)
        try:
            sheet = wb.active
            return [[str(c) if c is not None else "" for c in row]
                    if row else [] for row in sheet.iter_rows(values_only=True)]
        finally:
            wb.close()
    return [list(r) for r in csv.reader(_decode_lines(p.read_bytes()))]


def _tables_from(p) -> list:
    """把收件箱里的一个文件统一展开成「候选账本表」列表，每个候选表是 [[单元格, ...], ...]。

    - 普通 CSV/TXT/XLSX：一文件一表
    - ZIP：把里面所有 CSV/TXT 各解压成一表，逐个供表头检测
    """
    if p.suffix.lower() == ".zip":
        tables = []
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if name.lower().endswith((".csv", ".txt")):
                    try:
                        lines = _decode_lines(z.read(name))
                    except ValueError:
                        continue
                    tables.append([list(r) for r in csv.reader(lines)])
        if not tables:
            raise ValueError("zip 里没有可读取的 CSV/TXT 文件")
        return tables
    return [_read_rows(p)]


def _pick(names, candidates):
    for c in candidates:
        if c in names:
            return c
    return None


def _candidates(mapping: dict, key: str, defaults) -> list:
    """history_csv_mapping 里自定义列名优先于默认列名。"""
    custom = mapping.get(key)
    return [custom] + list(defaults) if custom else list(defaults)


def collect_history(cfg) -> dict:
    """扫描 history 目录里的随手记账本文件，收集实际用过的分类/子分类/账户。

    支持 CSV / TXT / Excel(.xlsx) / ZIP（zip 里是 csv/txt）。
    自动跳过不含「分类」列的文件（confirmed.csv、支付宝历史账单等）。
    返回 {"cats": Counter, "subs": {分类: Counter}, "accounts": Counter, "files": [文件名]}
    """
    hdir = cfg.path("history_dir")
    mapping = (cfg.get("history_csv_mapping") or {}).get("随手记") or {}
    cat_cols = _candidates(mapping, "category", CATEGORY_COLS)
    sub_cols = _candidates(mapping, "subcategory", SUBCATEGORY_COLS)
    acc_cols = _candidates(mapping, "account", ACCOUNT_COLS)

    cats = Counter()
    subs = defaultdict(Counter)
    accounts = Counter()
    files = []

    if not hdir.exists():
        return {"cats": cats, "subs": subs, "accounts": accounts, "files": files}

    def consume(rows):
        """对一张候选表做表头定位并累积统计，返回记录数；不是账本返回 None。"""
        header_i, header, cat_col = None, None, None
        for i, row in enumerate(rows[:_HEADER_SCAN]):
            names = [c.strip() for c in row]
            col = _pick(names, cat_cols)
            if col:
                header_i, header, cat_col = i, names, col
                break
        if header is None:
            return None  # 不是随手记账本格式

        sub_col = _pick(header, sub_cols)
        acc_col = _pick(header, acc_cols)

        def get(row, key):
            j = header.index(key) if key in header else None
            return row[j].strip() if (j is not None and j < len(row)) else ""

        n = 0
        for row in rows[header_i + 1:]:
            if not row or not row[0]:
                continue
            cat = get(row, cat_col)
            if not cat:
                continue
            cats[cat] += 1
            if sub_col:
                sub = get(row, sub_col)
                if sub and sub not in NO_SUB:
                    subs[cat][sub] += 1
            if acc_col:
                acc = get(row, acc_col)
                if acc:
                    accounts[acc] += 1
            n += 1
        return n

    for p in sorted(hdir.iterdir()):
        if p.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        try:
            tables = _tables_from(p)
        except (ValueError, zipfile.BadZipFile) as e:
            print(f"{p.name}: {e}")
            continue

        # zip 里可能有多个文件，逐个候选表检测，取第一个账本
        n = None
        for rows in tables:
            n = consume(rows)
            if n is not None:
                break
        if n is None:
            continue
        files.append(p.name)
        print(f"账本文件 {p.name}：{n} 条记录")

    return {"cats": cats, "subs": subs, "accounts": accounts, "files": files}


def _apply_pinned(cfg, new_categories: list, new_sub_map: dict) -> list:
    """Re-add ``pinned_subcategories`` that the ledger has never used.

    Entries look like ``"居家物业/娃"``. The category is created when the ledger
    has no record of it, so hand-added subcategories survive a sync.
    Returns the entries that had to be re-added.
    """
    kept = []
    for item in cfg.get("pinned_subcategories") or []:
        text = str(item or "").strip()
        if "/" not in text:
            continue
        cat, _, sub = text.partition("/")
        cat, sub = cat.strip(), sub.strip()
        if not cat or not sub:
            continue
        if cat not in new_categories:
            new_categories.append(cat)
        subs = new_sub_map.setdefault(cat, [])
        if sub not in subs:
            subs.append(sub)
            kept.append(f"{cat}/{sub}")
    return kept


def sync_config(cfg, config_path, dry_run: bool = False) -> bool:
    """把账本里的真实分类写回 config.json。

    - categories：账本里实际用过的分类，按使用频次降序排列
    - subcategory_map：{分类: [该分类的全部子分类, ...]}，按使用频次排序，
      第一个是最常用的（确认环节的默认值）
    - pinned_subcategories：手动加的分类/子分类，账本里还没用过也不会被同步删掉
    - account_map 不自动改，只对照账本里的真实账户提示核对
    """
    data = collect_history(cfg)
    cats = data["cats"]
    if not cats:
        print("没有在账本里找到分类记录。请先把随手记导出的账本文件（Excel/CSV）放进 data/history")
        print("（需含「分类」或「一级分类」列），再运行 python run.py sync。")
        return False

    new_categories = [c for c, _ in sorted(cats.items(), key=lambda kv: (-kv[1], kv[0]))]
    old_categories = cfg.get("categories") or []
    old_sub_map = cfg.get("subcategory_map") or {}

    new_sub_map = {}
    for cat in new_categories:
        counter = data["subs"].get(cat)
        if counter:
            new_sub_map[cat] = [s for s, _ in
                                sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]
        else:
            old = old_sub_map.get(cat, "")
            new_sub_map[cat] = [old] if old else []

    pinned_kept = _apply_pinned(cfg, new_categories, new_sub_map)

    total = sum(cats.values())
    print(f"账本共 {total} 条记录，发现 {len(new_categories)} 个分类（按使用频次排序）：")
    for cat in new_categories:
        subs = new_sub_map.get(cat, [])
        suffix = f" → {'、'.join(subs)}" if subs else ""
        print(f"  {cat}（{cats.get(cat, 0)} 笔）{suffix}")
    if pinned_kept:
        print(f"手动保留（账本里还没用过）：{'、'.join(pinned_kept)}")

    added = [c for c in new_categories if c not in old_categories]
    removed = [c for c in old_categories if c not in new_categories]
    if added:
        print(f"新增分类：{'、'.join(added)}")
    if removed:
        print(f"移除分类：{'、'.join(removed)}")

    # 账户无法自动映射（账本里只有随手记账户名，没有支付方式），只提示核对
    real_accounts = set(data["accounts"])
    if real_accounts:
        print(f"账本里实际使用的账户：{'、'.join(sorted(real_accounts))}")
        bad_acc = {k: v for k, v in (cfg.get("account_map") or {}).items()
                   if v not in real_accounts}
        if bad_acc:
            print("注意：account_map 里以下目标账户在账本中不存在，建议核对：")
            for k, v in sorted(bad_acc.items()):
                print(f"  {k} → {v}")

    # 规则目标可以是分类名、子分类名，也可以是「分类/子分类」
    all_subs = {s for subs in new_sub_map.values() for s in subs}
    paths = {f"{c}/{s}" for c, subs in new_sub_map.items() for s in subs}
    valid_targets = set(new_categories) | all_subs | paths
    bad_rules = {k: v for k, v in (cfg.get("manual_rules") or {}).items()
                 if v not in valid_targets}
    if bad_rules:
        print("注意：manual_rules 里以下规则的目标既不是分类、也不是任意子分类，建议调整：")
        for k, v in sorted(bad_rules.items()):
            print(f"  {k} → {v}")

    if dry_run:
        print("（dry-run 预览模式，未修改 config.json）")
        return True

    path = Path(config_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["categories"] = new_categories
    raw["subcategory_map"] = new_sub_map
    raw.pop("subcategories", None)   # 旧版本可能残留的独立键，已合并进 subcategory_map
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    print(f"已同步到 {path}。")
    return True
