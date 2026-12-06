# -*- coding: utf-8 -*-
"""按 config.export_format 选择导出格式（随手记 .xls / ezBookkeeping .csv）。"""
from __future__ import annotations

from . import ezbookkeeping_export, xls_export


def export_by_month(cfg, bills) -> list:
    """Write the configured formats; returns [(path, row_count), ...]."""
    fmt = str(cfg.get("export_format") or "csv").lower()
    written = []
    if fmt in ("both", "xls", "suishouji"):
        written.extend(xls_export.export_by_month(cfg, bills))
    if fmt in ("both", "csv", "ezbookkeeping"):
        written.extend(ezbookkeeping_export.export_by_month(cfg, bills))
    return written
