# -*- coding: utf-8 -*-
"""账单数据模型。"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field, asdict


@dataclass
class Bill:
    # 原始信息（解析阶段填充）
    source: str = ""            # 'alipay' / 'wechat'
    tx_time: str = ""           # '2025-01-05 08:12:30'
    month: str = ""             # '2025-01'
    bill_type: str = ""         # '支出' / '收入'
    amount: float = 0.0
    refund: float = 0.0         # 成功退款金额（净额 = amount - refund）
    merchant: str = ""          # 交易对方
    description: str = ""       # 商品说明 / 备注
    pay_method: str = ""        # 收/付款方式 -> 账户
    status: str = ""            # 交易状态
    platform_category: str = ""  # 支付宝的交易分类 / 微信的交易类型（仅参考）

    # 分类阶段填充
    predict: str = ""           # 模型建议的分类（父分类）
    confidence: float = 0.0
    reason: str = ""            # 命中关键词
    predict_sub: str = ""       # 建议的子分类（手工规则可能直接指定子分类）

    # 确认阶段填充
    chosen: str = ""            # 最终确认分类
    chosen_sub: str = ""        # 子分类
    chosen_account: str = ""    # 随手记账户
    skipped: bool = False
    done: bool = False

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Bill":
        keys = {f.name for f in dataclasses.fields(Bill)}
        return Bill(**{k: v for k, v in d.items() if k in keys})