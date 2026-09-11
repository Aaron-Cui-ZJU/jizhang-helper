# -*- coding: utf-8 -*-
"""文本与金额处理的小工具函数。"""
from __future__ import annotations

import re


def clean(*parts) -> str:
    """拼接多个字段并去掉所有空白字符。"""
    return re.sub(r"\s+", "", "".join(str(p) for p in parts if p))


def ngrams(text: str, n_min: int = 2, n_max: int = 3) -> set:
    """把文本切成字符 n-gram（2~3 字），用于中文商户名的模糊匹配。

    跳过纯数字（金额、订单号等）和纯符号，避免用无意义的数字串做匹配。
    """
    t = clean(text)
    if not t:
        return set()
    out = set()
    for n in range(n_min, n_max + 1):
        for i in range(max(0, len(t) - n + 1)):
            tok = t[i : i + n]
            if not re.search(r"[0-9A-Za-z\u4e00-\u9fff]", tok):
                continue
            if tok.isdigit():
                continue
            out.add(tok)
    return out


def to_amount(value) -> float:
    """从 '¥12.50' / '-¥12.5' / '12,345.00' 等字符串中提取金额。"""
    s = str(value).replace("¥", "").replace("￥", "").replace(",", "").replace("，", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else 0.0


def fmt_amount(value: float) -> str:
    """金额保留两位小数输出。"""
    return f"{abs(value):.2f}"


def month_of(tx_time: str) -> str:
    """从 '2025-01-05 08:12:30' 提取 '2025-01'。"""
    return tx_time[:7] if tx_time and len(tx_time) >= 7 else ""