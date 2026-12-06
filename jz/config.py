# -*- coding: utf-8 -*-
"""读取 config.json 并解析为易用的配置对象。"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULTS = {
    "data": {
        "inbox_dir": "data/inbox",
        "history_dir": "data/history",
        "output_dir": "data/output",
    },
    "month": None,                    # 如 "2025-01"；null 表示处理收件箱里所有月份
    "keep_neutral_rows": False,
    "keep_zero_amount": False,        # 是否保留金额为 0 的记录（默认跳过）
    "archive_done": True,             # 处理后把 inbox 文件移到 inbox/done/
    "categories": [
        "餐饮", "交通", "购物", "居住", "水电煤", "通讯",
        "娱乐", "医疗", "教育", "人情往来", "转账", "收入", "其他",
    ],
    "subcategory_map": {
        "餐饮": ["早午晚餐", "零食", "外卖"], "交通": ["公共汽车", "打车"],
        "购物": ["日用品", "衣服"], "居住": ["房租"],
        "水电煤": ["水费", "电费"], "通讯": ["话费"],
        "娱乐": ["休闲玩乐"], "医疗": ["医疗"],
        "教育": ["教育"], "人情往来": ["礼金"],
        "收入": ["其他收入"], "其他": ["其他"],
    },
    "account_map": {
        "花呗": "信用卡", "余额宝": "支付宝", "支付宝余额": "支付宝",
        "零钱": "微信钱包", "零钱通": "微信钱包",
        "银行卡": "储蓄卡", "信用卡": "信用卡",
    },
    "default_account": "现金",
    "export_format": "csv",           # csv（ezBookkeeping，默认）/ xls（随手记）/ both
    "ezbookkeeping": {"currency": "CNY", "timezone": "+08:00"},
    "pinned_subcategories": [],        # 手动加的子分类（"分类/子分类"），sync 不会删
    "history_csv_mapping": {
        "随手记": {"category": "分类", "merchant": ["商家", "明细", "备注"],
                   "type": "类型", "amount": "金额", "date": "记账日期"}
    },
    "manual_rules": {
        "美团": "餐饮", "饿了么": "餐饮", "瑞幸": "餐饮",
        "滴滴": "交通", "地铁": "交通", "公交": "交通",
        "淘宝": "购物", "京东": "购物", "拼多多": "购物",
        "房租": "居住", "水费": "水电煤", "电费": "水电煤", "燃气": "水电煤",
        "工资": "收入", "转账": "转账",
    },
}


class Config:
    def __init__(self, root: Path, raw: dict):
        self.root = root
        self.raw = raw

    @classmethod
    def load(cls, path: Path | str) -> "Config":
        path = Path(path)
        raw = json.loads(path.read_text(encoding="utf-8"))
        root = path.parent
        # 合并默认值，避免缺字段
        for k, v in DEFAULTS.items():
            raw.setdefault(k, v)
        return cls(root, raw)

    def path(self, key: str) -> Path:
        """把 data 下某个相对路径转成绝对路径。"""
        rel = self.raw["data"][key]
        p = Path(rel)
        return p if p.is_absolute() else self.root / p

    def get(self, key: str, default=None):
        return self.raw.get(key, default)


def ensure_dirs(cfg: Config) -> None:
    for key in ("inbox_dir", "history_dir", "output_dir"):
        cfg.path(key).mkdir(parents=True, exist_ok=True)