# -*- coding: utf-8 -*-
"""解析支付宝「亲情卡消费记录」长截图，提取具体消费明细。

支付宝账单里的亲情卡记录看不到具体消费内容（只有金额），
把亲情卡消费记录页的截图放进 data/inbox 即可（文件名随意，图片都按亲情卡截图处理），
这里用离线 OCR 识别出商品名、金额、时间以及退款信息。

依赖（可选）：rapidocr-onnxruntime、pillow。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_DATE_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(\d{1,2})\s*[:：]\s*(\d{2})")
_YEAR_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月")
_AMOUNT_RE = re.compile(r"[-－−]\s*\d+\.\d{2}")
_REFUND_PART_RE = re.compile(r"退款\s*([\d.]+)\s*元")

# 页面头部/尾部等无关文字
_HEADER_SKIP = ("累计消费", "亲情历程", "支出￥", "支出¥", "消费记录", "近一年")
# 每笔下方的卡类型说明
_CARDTYPE = ("额度模式亲情卡", "额度模式辛情", "额度模式")
_IMAGE_SUFFIX = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def is_family_card_image(path) -> bool:
    """Any supported image in the inbox is a 亲情卡消费记录 screenshot.

    The inbox only accepts images for this purpose, so the file name is not
    checked: phone screenshots often come out as ``26年11月-1.jpg``.
    """
    return path.suffix.lower() in _IMAGE_SUFFIX


def _clean_merchant(text: str) -> str:
    """去掉金额、退款、首尾标点，得到商品/商户名。"""
    text = _AMOUNT_RE.sub("", text)
    text = _REFUND_PART_RE.sub("", text)
    text = text.replace("全额退款", "")
    text = text.strip()
    text = re.sub(r"[．。.·:：,，、\-\s]+$", "", text)
    text = re.sub(r"^[．。.·:：,，、\-\s]+", "", text)
    return text.strip()


def _is_noise(text: str) -> bool:
    """页面头部（状态栏/汇总）等与单笔明细无关的文字。"""
    if any(k in text for k in _HEADER_SKIP):
        return True
    if any(k in text for k in _CARDTYPE):
        return True
    if _YEAR_RE.search(text) or _DATE_RE.search(text):
        return True
    if "￥" in text or "¥" in text:
        return True
    if re.fullmatch(r"[\d.:：]+", text.strip()):   # 纯数字/时间（状态栏）
        return True
    if text.strip() in ("VPN", "KB/s", "KB/S", "4G", "5G", "WiFi"):
        return True
    return False


# OCR 性能参数：手机截图通常 1440 宽，缩到 ~960 宽已足够识别，
# 可显著降低检测/识别耗时与 CPU。切片尽量大以减少「每片一次检测」的固定开销。
_MAX_WIDTH = 960
_SLICE_HEIGHT = 3200
_SLICE_OVERLAP = 100


def _ocr_lines(image_path):
    """把超长截图缩放后纵向切片 OCR，返回 [{'y','x','text'}]（坐标为原图尺度）。"""
    from rapidocr_onnxruntime import RapidOCR
    from PIL import Image
    import numpy as np

    img = Image.open(image_path).convert("RGB")
    orig_w, orig_h = img.size
    scale = min(1.0, _MAX_WIDTH / orig_w)
    if scale < 1.0:
        img = img.resize((_MAX_WIDTH, max(1, int(orig_h * scale))), Image.LANCZOS)
    width, height = img.size
    # 截图是正向的，关闭方向分类（use_cls）可明显提速；限制线程数避免占满 CPU
    ocr = RapidOCR(use_cls=False, intra_op_num_threads=4, inter_op_num_threads=1)

    items = []
    y = 0
    while y < height:
        y2 = min(height, y + _SLICE_HEIGHT)
        arr = np.array(img.crop((0, y, width, y2)))
        result, _ = ocr(arr)
        if result:
            for box, text, _score in result:
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                # 坐标还原到原图尺度，保证 parse 里的 x>900、y 间隔判断仍然有效
                items.append({"y": int(min(ys) / scale) + int(y / scale),
                              "x": int(min(xs) / scale), "text": text})
        y += _SLICE_HEIGHT - _SLICE_OVERLAP

    # 切片重叠会重复识别同一行，按位置+文本去重
    seen = set()
    out = []
    for it in sorted(items, key=lambda d: (d["y"], d["x"])):
        key = (it["y"] // 20, it["x"] // 20, it["text"])
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _cache_file(cache_dir, path: Path) -> Path:
    """按文件名+大小+修改时间生成缓存文件名；图片一变缓存自动失效。

    只用文件名（不含目录），这样文件在 inbox 与 inbox/done 之间移动时缓存仍有效。
    """
    st = path.stat()
    raw = f"{path.name}|{st.st_size}|{st.st_mtime_ns}"
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]
    return Path(cache_dir) / f"ocr_{path.stem}_{digest}.json"


def parse_family_card_lines(items: list) -> list:
    """从 OCR 行解析亲情卡明细。

    items: [{'y': int, 'x': int, 'text': str}]
    返回 [{'month','day','hour','minute','amount','refund','full_refund','merchant'}]
    """
    items = sorted(items, key=lambda d: (d["y"], d["x"]))

    year = None
    for it in items:
        m = _YEAR_RE.search(it["text"])
        if m:
            year = int(m.group(1))
            break
    if year is None:
        import datetime
        year = datetime.date.today().year

    # 以「MM月DD日HH:MM」为每笔的锚点；同一行被 OCR 识别两次时只保留一个。
    # 注意：同一时刻可能有多笔真实交易，因此只合并纵向相邻的重复锚点。
    anchors = []
    last = None
    for it in items:
        m = _DATE_RE.search(it["text"])
        if not m:
            continue
        key = tuple(int(g) for g in m.groups())
        if last and key == last[0] and it["y"] - last[1] < 30:
            continue
        anchors.append((it, *key))
        last = (key, it["y"])

    records = []
    prev_y = -1
    for it, mo, day, hh, mi in anchors:
        date_y = it["y"]
        # 本笔内容位于上一笔时间锚点与当前时间锚点之间
        region = [x for x in items if prev_y <= x["y"] < date_y]
        prev_y = date_y

        amounts = []
        for x in region:
            for am in _AMOUNT_RE.findall(x["text"]):
                amounts.append((x["x"], am))
        if not amounts:
            continue
        # 金额右对齐，优先取靠右的识别结果
        right = [a for a in amounts if a[0] > 900]
        chosen = (right or amounts)[0][1]
        amount = abs(float(chosen.replace("－", "-").replace("−", "-").replace(" ", "")))

        joined = " ".join(x["text"] for x in region)
        full_refund = "全额退款" in joined
        if full_refund:
            refund = amount
        else:
            rm = _REFUND_PART_RE.search(joined)
            refund = float(rm.group(1)) if rm else 0.0

        parts = []
        for x in region:
            t = x["text"]
            if _is_noise(t):
                continue
            if "退款" in t:
                continue
            c = _clean_merchant(t)
            if c:
                parts.append((x["y"], x["x"], c))

        # 去掉 OCR 重复行（两行互为子串时保留更长的）
        uniq = []
        for y, x, c in parts:
            replaced = False
            for j, u in enumerate(uniq):
                if c in u[2]:
                    replaced = True
                    break
                if u[2] in c:
                    uniq[j] = (y, x, c)
                    replaced = True
                    break
            if not replaced:
                uniq.append((y, x, c))
        merchant = " ".join(u[2] for u in uniq)

        records.append({
            "month": f"{year:04d}-{mo:02d}",
            "day": day,
            "hour": hh,
            "minute": mi,
            "amount": round(amount, 2),
            "refund": round(refund, 2),
            "full_refund": full_refund,
            "merchant": merchant,
        })
    return records


def parse_family_card_image(path, cache_dir=None) -> list:
    """识别亲情卡截图并返回明细；缺少 OCR 依赖时返回空列表。

    结果会按图片内容缓存到 cache_dir，图片不变时后续运行直接读缓存（秒级）。
    """
    path = Path(path)
    cache_file = None
    if cache_dir:
        try:
            cache_file = _cache_file(cache_dir, path)
        except OSError:
            cache_file = None
        if cache_file and cache_file.exists():
            try:
                return parse_family_card_lines(json.loads(cache_file.read_text(encoding="utf-8")))
            except Exception:
                pass
    try:
        items = _ocr_lines(path)
    except ImportError:
        print("未安装图片识别依赖（rapidocr-onnxruntime / pillow），无法解析亲情卡截图。"
              "运行 pip install -r requirements.txt 安装。")
        return []
    except Exception as e:  # noqa: BLE001 - 图片损坏等
        print(f"亲情卡截图识别失败：{e}")
        return []
    if cache_file:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return parse_family_card_lines(items)
