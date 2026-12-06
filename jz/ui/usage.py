# -*- coding: utf-8 -*-
"""最近使用的分类/子分类排行，供确认页面的快捷选择使用。"""
from __future__ import annotations

import csv
from collections import defaultdict

_CONFIRMED_NAME = "confirmed.csv"
_PINNED_SLOTS = 7   # frequent items keep most slots; the rest rotate by recency


def _decode(raw: bytes):
    """Try the encodings seen in this project; return None when all fail."""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    return None


def _read_confirmed(path):
    """Read confirmed.csv into a list of dicts keyed by header name.

    Returns None when the file cannot be read, so callers can fall back to
    in-memory bills. Older files without a ``chosen_sub`` column are tolerated.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    lines = _decode(raw)
    if lines is None:
        return None
    rows = list(csv.reader(lines))
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    out = []
    for row in rows[1:]:
        if not row:
            continue
        out.append({name: (row[i] if i < len(row) else "")
                    for i, name in enumerate(header)})
    return out


def _split_pair(category: str, sub: str) -> tuple:
    """Split legacy rows that stored ``分类/子分类`` in the chosen column."""
    category = (category or "").strip()
    sub = (sub or "").strip()
    if "/" in category and not sub:
        category, _, sub = category.partition("/")
        category, sub = category.strip(), sub.strip()
    return category, sub


def _iter_pairs(cfg, bills):
    """Yield ``(category, subcategory, date)`` from confirmed.csv or bills."""
    path = cfg.path("history_dir") / _CONFIRMED_NAME
    rows = _read_confirmed(path) if path.exists() else None
    if rows is not None:
        for rec in rows:
            category, sub = _split_pair(rec.get("chosen"), rec.get("chosen_sub"))
            if not category:
                continue
            date = (rec.get("日期") or "").strip()[:10]
            yield category, sub, date
        return
    for bill in bills or []:
        if not (bill.done and not bill.skipped and bill.chosen):
            continue
        category, sub = _split_pair(bill.chosen, bill.chosen_sub)
        yield category, sub, (bill.tx_time or "")[:10]


def _validation(cfg):
    """Build (categories, subcategory_map, sub -> parent) from the current config.

    Returns ``(None, {}, {})`` when the config exposes no category information,
    which disables normalisation.
    """
    try:
        raw_categories = cfg.get("categories")
        sub_map = cfg.get("subcategory_map") or {}
    except AttributeError:
        return None, {}, {}
    if not raw_categories and not sub_map:
        return None, {}, {}
    categories = set(raw_categories or [])
    sub_to_cat = {}
    for cat, subs in sub_map.items():
        for sub in subs or []:
            sub_to_cat.setdefault(sub, cat)
    return categories, sub_map, sub_to_cat


def _normalize(category: str, sub: str, categories, sub_map, sub_to_cat):
    """Repair legacy rows whose subcategory now belongs to another category."""
    if categories is None and not sub_map:
        return category, sub
    if sub and sub not in (sub_map.get(category) or []):
        parent = sub_to_cat.get(sub)
        if parent:
            category = parent
        else:
            sub = ""
    if categories and category not in categories:
        return None
    return category, sub


def recent_usage(cfg, bills=None, limit=10, pin_threshold=5,
                 pinned_slots=_PINNED_SLOTS) -> list:
    """Rank recently used (category, subcategory) pairs.

    The source of truth is ``history_dir/confirmed.csv``. In-memory ``bills``
    are only used when that file is missing or unreadable, because the server
    appends to confirmed.csv on every confirm (using both would double count).
    """
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 10
    if limit <= 0:
        return []

    counts = defaultdict(int)
    last_used = {}
    categories, sub_map, sub_to_cat = _validation(cfg)
    for category, sub, date in _iter_pairs(cfg, bills):
        pair = _normalize(category, sub, categories, sub_map, sub_to_cat)
        if not pair:
            continue
        category, sub = pair
        key = (category, sub)
        counts[key] += 1
        if date and date > last_used.get(key, ""):
            last_used[key] = date

    items = []
    for (category, sub), count in counts.items():
        label = f"{category} / {sub}" if sub else category
        items.append({
            "category": category,
            "subcategory": sub,
            "label": label,
            "count": count,
            "pinned": count > pin_threshold,
            "last_used": last_used.get((category, sub), ""),
        })

    pinned = [it for it in items if it["pinned"]]
    unpinned = [it for it in items if not it["pinned"]]
    pinned.sort(key=lambda it: (it["count"], it["last_used"]), reverse=True)
    unpinned.sort(key=lambda it: (it["last_used"], it["count"]), reverse=True)
    try:
        slots = max(0, min(int(pinned_slots), limit))
    except (TypeError, ValueError):
        slots = min(_PINNED_SLOTS, limit)
    return (pinned[:slots] + unpinned)[:limit]
