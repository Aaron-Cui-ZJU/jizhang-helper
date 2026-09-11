# -*- coding: utf-8 -*-
"""把确认后的账单导出为随手记可导入的 Excel(.xls)，列与 template.xls 一致。"""
from __future__ import annotations

# 随手记导入模板列（对应项目根目录 template.xls）
DEFAULT_FIELDS = [
    {"col": "交易类型", "field": "type"},
    {"col": "日期", "field": "datetime"},
    {"col": "一级分类", "field": "category"},
    {"col": "二级分类", "field": "subcategory"},
    {"col": "支出账户", "field": "account"},
    {"col": "金额", "field": "amount"},
    {"col": "成员", "field": "member"},
    {"col": "商家", "field": "merchant"},
    {"col": "项目", "field": "project"},
    {"col": "备注", "field": "note"},
]

SHEET_NAME = "支出"


def _norm_datetime(tx_time: str) -> str:
    """把日期规范成随手记要求的 'YYYY-MM-DD HH:MM:SS'。

    兼容只有日期（YYYY-MM-DD）或只有到分钟（YYYY-MM-DD HH:MM）的数据。
    """
    t = (tx_time or "").strip()
    if len(t) == 10:
        return t + " 00:00:00"
    if len(t) == 16:
        return t + ":00"
    return t


def _category(b):
    """返回 (一级分类, 二级分类)，兼容把「分类/子分类」写进 chosen 的旧数据。"""
    cat, sub = b.chosen or "", b.chosen_sub or ""
    if "/" in cat and not sub:
        cat, _, sub = cat.partition("/")
    return cat.strip(), sub.strip()


def _field_value(b, field: str):
    cat, sub = _category(b)
    f = {
        "datetime": lambda: _norm_datetime(b.tx_time),
        "date": lambda: b.tx_time[:10],
        "time": lambda: (b.tx_time[11:16] if len(b.tx_time) >= 16 else ""),
        "type": lambda: b.bill_type,
        "category": lambda: cat,
        "subcategory": lambda: sub,
        "account": lambda: b.chosen_account,
        "amount": lambda: round(abs(b.amount), 2),
        "member": lambda: "",
        "merchant": lambda: b.merchant,
        "project": lambda: "",
        "note": lambda: b.description,
    }
    return f[field]()


def build_rows(bills, cfg) -> tuple:
    """返回 (表头列表, 数据行列表)。跳过未确认、跳过、金额为 0 的记录。

    若某笔的子分类不属于其一级分类（如历史误填），自动改为该分类的默认子分类，
    避免整个文件因一行非法而导入失败。"""
    fields = (cfg.get("export_fields") or cfg.get("csv_export_fields")
              or DEFAULT_FIELDS)
    header = [f["col"] for f in fields]
    smap = cfg.get("subcategory_map") or {}
    rows = []
    for b in bills:
        if not b.done or b.skipped or not b.chosen:
            continue
        if round(abs(b.amount), 2) == 0:
            continue
        cat, sub = _category(b)
        subs = smap.get(cat)
        if subs and sub and sub not in subs:
            print(f"提示：{b.merchant[:20]} 的子分类「{sub}」不属于「{cat}」，"
                  f"已改为「{subs[0]}」")
            b.chosen_sub = subs[0]
        rows.append([_field_value(b, f["field"]) for f in fields])
    return header, rows


def write_xls(cfg, bills, out_path) -> int:
    header, rows = build_rows(bills, cfg)
    if not rows:
        return 0
    try:
        import xlwt
    except ImportError:
        raise RuntimeError("导出 .xls 需要先安装 xlwt：pip install xlwt")
    wb = xlwt.Workbook(encoding="utf-8")
    ws = wb.add_sheet(SHEET_NAME)
    for c, col in enumerate(header):
        ws.write(0, c, col)
    for r, row in enumerate(rows, 1):
        for c, val in enumerate(row):
            ws.write(r, c, val)
    wb.save(str(out_path))
    return len(rows)


def export_by_month(cfg, bills) -> list:
    from collections import defaultdict
    groups = defaultdict(list)
    for b in bills:
        if b.done and not b.skipped and b.chosen:
            groups[b.month or b.tx_time[:7]].append(b)
    out_dir = cfg.path("output_dir")
    written = []
    for month in sorted(groups):
        path = out_dir / f"suishouji_{month.replace('-', '')}.xls"
        n = write_xls(cfg, groups[month], path)
        if n:
            written.append((path, n))
    return written
