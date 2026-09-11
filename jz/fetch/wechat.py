# -*- coding: utf-8 -*-
"""解析微信支付导出的账单 CSV。"""
from __future__ import annotations

import csv

from ..models import Bill
from ..util.text import to_amount, month_of

_AMOUNT_NAMES = ("金额(元)", "金额", "金额")


def parse_wechat(lines, keep_neutral: bool = False):
    """返回 Bill 列表；如果格式不匹配返回 None。"""
    rows = list(csv.reader(lines))
    
    # 查找数据行开始位置
    header_i = None
    for i, row in enumerate(rows):
        names = [c.strip() for c in row]
        # 支持多种微信账单格式
        if (names and names[0] == "交易时间"
                and "交易类型" in names and "交易单号" in names):
            header_i = i
            break
        elif (names and names[0] == "交易时间"
              and "交易对方" in names and "商品" in names):
            header_i = i
            break
        elif (names and names[0] == "交易时间"
              and "交易对方" in names):
            header_i = i
            break
        # 支持实际文件格式
        elif (names and names[0] == "交易时间"
              and "交易对方" in names and "金额(元)" in names):
            header_i = i
            break
    
    if header_i is None:
        return None

    names = [c.strip() for c in rows[header_i]]
    idx = {name: pos for pos, name in enumerate(names)}

    # 尝试不同的金额列名
    amount_key = next((k for k in _AMOUNT_NAMES if k in idx), None)
    if not amount_key:
        # 如果没有找到标准列名，尝试找到包含"金额"的列
        for name in names:
            if "金额" in name:
                amount_key = name
                break
        if not amount_key:
            return None  # 没有找到金额列

    def cell(row, key):
        j = idx.get(key)
        if j is None or j >= len(row):
            return ""
        return row[j].strip()

    bills = []
    for row in rows[header_i + 1:]:
        if not row or not row[0].strip():
            continue
        
        # 尝试获取交易时间
        tx_time = cell(row, "交易时间")
        
        # 尝试获取金额
        amount_str = cell(row, amount_key)
        amount = to_amount(amount_str) if amount_str else 0
        
        # 尝试获取收/支
        zf = cell(row, "收/支")
        status = cell(row, "当前状态")
        
        # 如果没有明确标识，根据金额正负判断
        if not zf or zf not in ("支出", "收入"):
            # 退款行：金额为负，收/支为空
            if "退款" in status and amount < 0:
                zf = "收入"
            elif not keep_neutral:
                continue
            else:
                zf = "收入" if amount > 0 else "支出"
        
        # 尝试获取交易对方
        merchant = cell(row, "交易对方")
        
        # 尝试获取商品
        description = cell(row, "商品")
        if not description:
            description = cell(row, "商品名称")
        
        # 尝试获取支付方式
        pay_method = cell(row, "支付方式")
        if not pay_method:
            pay_method = "微信支付"  # 默认值
        
        # 尝试获取交易类型
        platform_category = cell(row, "交易类型")
        if not platform_category:
            platform_category = cell(row, "交易类型")
        
        month = month_of(tx_time)
        if not month:
            continue
        
        bills.append(Bill(
            source="wechat",
            tx_time=tx_time,
            month=month,
            bill_type=zf,
            amount=abs(amount),
            merchant=merchant,
            description=description,
            pay_method=pay_method,
            status=status,
            platform_category=platform_category,
        ))
    return bills