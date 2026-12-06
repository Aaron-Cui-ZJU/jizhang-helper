# -*- coding: utf-8 -*-
"""把已确认账单导出成 ezBookkeeping 可直接导入的 CSV。

ezBookkeeping 的 CSV 是它自己导出的 14 列格式，导入时不需要再配列映射。
它按逗号直接切分字段，不处理引号，所以导出的值里不能带逗号或换行。
"""
from __future__ import annotations

from collections import defaultdict

HEADER = [
    "Time", "Timezone", "Type", "Category", "Sub Category", "Account",
    "Account Currency", "Amount", "Account2", "Account2 Currency",
    "Account2 Amount", "Geographic Location", "Tags", "Description",
]

_TYPE_MAP = {"支出": "Expense", "收入": "Income"}


def _norm_datetime(tx_time: str) -> str:
    t = (tx_time or "").strip()
    if len(t) == 10:
        return t + " 00:00:00"
    if len(t) == 16:
        return t + ":00"
    return t


def _clean(value) -> str:
    """Replace characters that would break ezBookkeeping's comma split."""
    text = str(value if value is not None else "")
    text = text.replace("\r", " ").replace("\n", " ")
    text = text.replace(",", "，").replace("\t", " ")
    return " ".join(text.split())


def _category(bill) -> tuple:
    cat, sub = bill.chosen or "", bill.chosen_sub or ""
    if "/" in cat and not sub:
        cat, _, sub = cat.partition("/")
    return cat.strip(), sub.strip()


def _settings(cfg) -> tuple:
    eb = cfg.get("ezbookkeeping") or {}
    return (eb.get("currency") or "CNY", eb.get("timezone") or "+08:00")


def _description(bill) -> str:
    merchant = _clean(bill.merchant)
    note = _clean(bill.description)
    if not note or note == merchant or note == "亲情卡":
        return merchant
    return f"{merchant} · {note}" if merchant else note


def build_rows(bills, cfg) -> list:
    """Return data rows (header excluded) in ezBookkeeping's column order."""
    currency, timezone = _settings(cfg)
    smap = cfg.get("subcategory_map") or {}
    rows = []
    for bill in bills:
        if not bill.done or bill.skipped or not bill.chosen:
            continue
        amount = round(abs(bill.amount), 2)
        if amount == 0:
            continue
        cat, sub = _category(bill)
        subs = smap.get(cat)
        if subs and sub and sub not in subs:
            sub = subs[0]
        rows.append([
            _norm_datetime(bill.tx_time),
            timezone,
            _TYPE_MAP.get(bill.bill_type, "Expense"),
            _clean(cat),
            _clean(sub),
            _clean(bill.chosen_account),
            currency,
            f"{amount:.2f}",
            "", "", "",
            "", "",
            _description(bill),
        ])
    return rows


def write_csv(cfg, bills, out_path) -> int:
    rows = build_rows(bills, cfg)
    if not rows:
        return 0
    lines = [",".join(HEADER)]
    lines.extend(",".join(row) for row in rows)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return len(rows)


def export_by_month(cfg, bills) -> list:
    groups = defaultdict(list)
    for bill in bills:
        if bill.done and not bill.skipped and bill.chosen:
            groups[bill.month or bill.tx_time[:7]].append(bill)
    out_dir = cfg.path("output_dir")
    written = []
    for month in sorted(groups):
        path = out_dir / f"ezbookkeeping_{month.replace('-', '')}.csv"
        n = write_csv(cfg, groups[month], path)
        if n:
            written.append((path, n))
    return written
