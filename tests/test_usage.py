# -*- coding: utf-8 -*-
import csv
import tempfile
import unittest
from pathlib import Path

from jz.models import Bill
from jz.ui.usage import recent_usage

HEADER = ["日期", "类型", "金额", "商家", "说明", "chosen", "chosen_sub", "来源"]
OLD_HEADER = ["日期", "类型", "金额", "商家", "说明", "chosen", "来源"]


class _Cfg:
    """Minimal cfg exposing only what recent_usage needs."""

    def __init__(self, root, categories=None, sub_map=None):
        self.root = Path(root)
        self._categories = categories
        self._sub_map = sub_map

    def path(self, key):
        return self.root

    def get(self, key, default=None):
        if key == "categories":
            return self._categories if self._categories is not None else default
        if key == "subcategory_map":
            return self._sub_map if self._sub_map is not None else default
        return default


def _row(date, category, sub="", amount="10.00", merchant="店"):
    return [date, "支出", amount, merchant, "说明", category, sub, "alipay"]


def _write(path, rows, header=HEADER):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


class TestRecentUsage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = _Cfg(self.tmp.name)
        self.path = Path(self.tmp.name) / "confirmed.csv"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_returns_empty(self):
        self.assertEqual(recent_usage(self.cfg), [])

    def test_twelve_combos_returns_ten(self):
        rows = [_row(f"2026-01-{i + 1:02d}", f"分类{i}") for i in range(12)]
        _write(self.path, rows)
        self.assertEqual(len(recent_usage(self.cfg)), 10)

    def test_pinned_count_above_threshold_comes_first_even_when_older(self):
        rows = [_row(f"2026-01-0{i + 1}", "旧常用") for i in range(6)]
        rows.append(_row("2026-09-06", "新一次"))
        _write(self.path, rows)
        items = recent_usage(self.cfg)
        self.assertEqual(items[0]["category"], "旧常用")
        self.assertTrue(items[0]["pinned"])
        other = next(it for it in items if it["category"] == "新一次")
        self.assertFalse(other["pinned"])

    def test_pinned_ordered_by_count_desc(self):
        rows = [_row(f"2026-01-0{i + 1}", "甲") for i in range(7)]
        rows += [_row(f"2026-02-0{i + 1}", "乙") for i in range(6)]
        _write(self.path, rows)
        items = recent_usage(self.cfg)
        self.assertEqual([it["category"] for it in items[:2]], ["甲", "乙"])
        self.assertTrue(items[0]["pinned"])
        self.assertTrue(items[1]["pinned"])

    def test_unpinned_ordered_by_last_used_desc(self):
        rows = [_row(f"2026-05-0{i + 1}", "早") for i in range(3)]
        rows.append(_row("2026-09-06", "晚"))
        _write(self.path, rows)
        items = recent_usage(self.cfg)
        self.assertEqual([it["category"] for it in items], ["晚", "早"])

    def test_limit_respected(self):
        rows = [_row(f"2026-01-{i + 1:02d}", f"分类{i}") for i in range(8)]
        _write(self.path, rows)
        self.assertEqual(len(recent_usage(self.cfg, limit=3)), 3)

    def test_missing_chosen_sub_column_tolerated(self):
        _write(self.path, [
            ["2026-06-01", "支出", "10.00", "店", "说明", "食品酒水", "alipay"],
        ], header=OLD_HEADER)
        items = recent_usage(self.cfg)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["subcategory"], "")
        self.assertEqual(items[0]["label"], "食品酒水")

    def test_blank_chosen_rows_ignored(self):
        _write(self.path, [
            _row("2026-06-01", ""),
            _row("2026-06-02", "   "),
            _row("2026-06-03", "食品酒水", "早午晚餐"),
        ])
        items = recent_usage(self.cfg)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["label"], "食品酒水 / 早午晚餐")
        self.assertEqual(items[0]["count"], 1)

    def test_bills_used_as_fallback_when_file_missing(self):
        bills = [Bill(tx_time="2026-06-01 12:00:00", chosen="餐饮",
                      chosen_sub="外卖", done=True),
                 Bill(tx_time="2026-06-02 12:00:00", chosen="餐饮",
                      chosen_sub="外卖", done=True),
                 Bill(tx_time="2026-06-03 12:00:00", chosen="餐饮", done=False)]
        items = recent_usage(self.cfg, bills)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["count"], 2)
        self.assertEqual(items[0]["last_used"], "2026-06-02")

    def test_bills_ignored_when_confirmed_file_exists(self):
        _write(self.path, [_row("2026-06-01", "来自文件")])
        bills = [Bill(tx_time="2026-06-02 12:00:00", chosen="来自内存", done=True)]
        items = recent_usage(self.cfg, bills)
        self.assertEqual([it["category"] for it in items], ["来自文件"])

    def test_legacy_combined_chosen_is_split(self):
        _write(self.path, [
            _row("2026-06-01", "食品酒水/早午晚餐"),
            _row("2026-06-02", "食品酒水/早午晚餐"),
        ])
        items = recent_usage(self.cfg)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["category"], "食品酒水")
        self.assertEqual(items[0]["subcategory"], "早午晚餐")
        self.assertEqual(items[0]["label"], "食品酒水 / 早午晚餐")
        self.assertEqual(items[0]["count"], 2)

    def test_legacy_combined_chosen_split_for_bills(self):
        bills = [Bill(tx_time="2026-06-01 12:00:00", chosen="居家物业/娃", done=True)]
        items = recent_usage(self.cfg, bills)
        self.assertEqual(items[0]["category"], "居家物业")
        self.assertEqual(items[0]["subcategory"], "娃")

    def test_many_pinned_still_leave_recent_slots(self):
        rows = []
        for i in range(10):
            rows += [_row(f"2026-07-{j + 1:02d}", f"常驻{i}") for j in range(6)]
        rows += [_row("2026-09-04", "最近甲"), _row("2026-09-05", "最近乙"),
                 _row("2026-09-06", "刚用过")]
        _write(self.path, rows)
        items = recent_usage(self.cfg)
        self.assertEqual(len(items), 10)
        self.assertEqual(sum(1 for it in items if it["pinned"]), 7)
        self.assertEqual(items[7]["category"], "刚用过")

    def test_pinned_slots_configurable(self):
        rows = []
        for i in range(10):
            rows += [_row(f"2026-07-{j + 1:02d}", f"常驻{i}") for j in range(6)]
        rows += [_row("2026-09-04", "最近甲"), _row("2026-09-05", "最近乙"),
                 _row("2026-09-06", "刚用过")]
        _write(self.path, rows)
        items = recent_usage(self.cfg, pinned_slots=5)
        self.assertEqual(sum(1 for it in items if it["pinned"]), 5)
        self.assertEqual(items[5]["category"], "刚用过")


class TestUsageValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "confirmed.csv"
        self.cfg = _Cfg(self.tmp.name,
                        categories=["食品酒水", "休闲娱乐", "学习进修"],
                        sub_map={"食品酒水": ["早午晚餐", "外卖"],
                                 "休闲娱乐": ["会员充值"],
                                 "学习进修": ["书报杂志"]})

    def tearDown(self):
        self.tmp.cleanup()

    def test_subcategory_from_another_category_is_remapped(self):
        _write(self.path, [
            _row("2026-10-01", "学习进修", "会员充值"),
            _row("2026-10-02", "休闲娱乐", "会员充值"),
        ])
        items = recent_usage(self.cfg)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["category"], "休闲娱乐")
        self.assertEqual(items[0]["subcategory"], "会员充值")
        self.assertEqual(items[0]["count"], 2)

    def test_unknown_subcategory_falls_back_to_category(self):
        _write(self.path, [_row("2026-10-01", "食品酒水", "从未用过的子类")])
        items = recent_usage(self.cfg)
        self.assertEqual(items[0]["category"], "食品酒水")
        self.assertEqual(items[0]["subcategory"], "")

    def test_unknown_category_is_dropped(self):
        _write(self.path, [_row("2026-10-01", "不存在的分类")])
        self.assertEqual(recent_usage(self.cfg), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
