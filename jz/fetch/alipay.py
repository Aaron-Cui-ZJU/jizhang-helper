# -*- coding: utf-8 -*-
"""解析支付宝导出的账单 CSV。"""
from __future__ import annotations

import csv
import re

from ..models import Bill
from ..util.text import to_amount, month_of

_TIME_COLS = ("交易时间", "付款时间", "交易创建时间", "创建时间")
_MERCHANT_COLS = ("交易对方", "交易对手")
_DESC_COLS = ("商品名称", "商品说明", "商品")
_AMOUNT_COLS = ("金额（元）", "金额(元)", "金额")
_REFUND_COLS = ("成功退款（元）", "成功退款(元)", "成功退款")
_STATUS_COLS = ("交易状态",)
_ZF_COLS = ("收/支",)
_PLATFORM_COLS = ("交易分类", "类型")
_PAY_COLS = ("收/付款方式", "付款方式", "支付方式")
_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _find(idx: dict, candidates, contains: str = ""):
    """按候选列名精确匹配，找不到再按关键字包含匹配。"""
    for name in candidates:
        if name in idx:
            return name
    if contains:
        for name in idx:
            if contains in name:
                return name
    return None


def parse_alipay(lines, keep_neutral: bool = False):
    """返回 Bill 列表；如果格式不匹配返回 None。"""
    rows = list(csv.reader(lines))

    header_i = None
    for i, row in enumerate(rows):
        names = [c.strip() for c in row]
        # 含「金额」列即视为候选表头；微信账单含「当前状态」，排除
        if any("金额" in n for n in names) and "当前状态" not in names:
            header_i = i
            break
    if header_i is None:
        return None

    names = [c.strip() for c in rows[header_i]]
    idx = {name: pos for pos, name in enumerate(names)}

    amount_key = _find(idx, _AMOUNT_COLS, contains="金额")
    if not amount_key:
        return None
    time_key = _find(idx, _TIME_COLS, contains="交易时间")
    merchant_key = _find(idx, _MERCHANT_COLS)
    desc_key = _find(idx, _DESC_COLS)
    refund_key = _find(idx, _REFUND_COLS, contains="退款")
    status_key = _find(idx, _STATUS_COLS)
    zf_key = _find(idx, _ZF_COLS, contains="收/支")
    platform_key = _find(idx, _PLATFORM_COLS)
    pay_key = _find(idx, _PAY_COLS)

    def cell(row, key):
        if not key:
            return ""
        j = idx.get(key)
        if j is None or j >= len(row):
            return ""
        return row[j].strip()

    bills = []
    for row in rows[header_i + 1:]:
        if not row or not row[0].strip():
            continue

        tx_time = cell(row, time_key)
        if not tx_time:
            # 老格式时间列名不同，退回到前几个字段里找日期
            for c in row[2:4]:
                if _TIME_RE.search(c):
                    tx_time = c.strip()
                    break
        if not tx_time:
            continue

        month = month_of(tx_time)
        if not month:
            continue

        amount_str = cell(row, amount_key)
        amount = to_amount(amount_str) if amount_str else 0.0
        refund = to_amount(cell(row, refund_key)) if refund_key else 0.0

        status = cell(row, status_key)
        # 只记录交易成功的流水（跳过「交易关闭」等未完成/失败的）
        if status and "成功" not in status:
            continue

        zf = cell(row, zf_key)
        if zf not in ("支出", "收入"):
            if not keep_neutral:
                continue
            zf = "支出" if amount > 0 else "收入"

        bills.append(Bill(
            source="alipay",
            tx_time=tx_time,
            month=month,
            bill_type=zf,
            amount=abs(amount),
            refund=abs(refund),
            merchant=cell(row, merchant_key),
            description=cell(row, desc_key),
            pay_method=cell(row, pay_key) or "支付宝",
            status=status,
            platform_category=cell(row, platform_key),
        ))

    return bills
