# -*- coding: utf-8 -*-
import tempfile
import unittest
from pathlib import Path

from jz.models import Bill
from jz.target.ezbookkeeping_export import HEADER, build_rows, export_by_month


class _Cfg:
    def __init__(self, root, sub_map=None, export_format="both"):
        self.root = Path(root)
        self._sub = sub_map or {"居家物业": ["日常用品", "娃"], "食品酒水": ["早午晚餐"]}
        self._fmt = export_format

    def path(self, key):
        return self.root / "data" / "output"

    def get(self, key, default=None):
        return {
            "subcategory_map": self._sub,
            "export_format": self._fmt,
            "ezbookkeeping": {"currency": "CNY", "timezone": "+08:00"},
        }.get(key, default)


def _bill(**kw):
    base = dict(tx_time="2026-11-05 15:50:51", month="2026-11", bill_type="支出",
                amount=141.03, merchant="盒马", description="红肉蜜柚",
                chosen="居家物业", chosen_sub="日常用品",
                chosen_account="花呗", done=True)
    base.update(kw)
    return Bill(**base)


class TestEzBookkeepingRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = _Cfg(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_expense_row_matches_column_order(self):
        rows = build_rows([_bill()], self.cfg)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(len(row), len(HEADER))
        self.assertEqual(row[0], "2026-11-05 15:50:51")
        self.assertEqual(row[1], "+08:00")
        self.assertEqual(row[2], "Expense")
        self.assertEqual(row[3], "居家物业")
        self.assertEqual(row[4], "日常用品")
        self.assertEqual(row[5], "花呗")
        self.assertEqual(row[6], "CNY")
        self.assertEqual(row[7], "141.03")
        self.assertEqual(row[8:13], ["", "", "", "", ""])
        self.assertIn("盒马", row[13])

    def test_income_and_zero_skip(self):
        bills = [_bill(bill_type="收入", amount=100.0),
                 _bill(amount=0.0)]
        rows = build_rows(bills, self.cfg)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "Income")
        self.assertEqual(rows[0][7], "100.00")

    def test_unconfirmed_and_skipped_are_skipped(self):
        bills = [_bill(done=False), _bill(skipped=True), _bill()]
        rows = build_rows(bills, self.cfg)
        self.assertEqual(len(rows), 1)

    def test_minute_only_time_gets_seconds(self):
        rows = build_rows([_bill(tx_time="2026-11-05 15:50")], self.cfg)
        self.assertEqual(rows[0][0], "2026-11-05 15:50:00")

    def test_commas_and_newlines_are_neutralised(self):
        rows = build_rows([_bill(merchant="盒马,鲜生\n旗舰店", description="a,b\nc")], self.cfg)
        for value in rows[0]:
            self.assertNotIn(",", value)
            self.assertNotIn("\n", value)

    def test_unknown_subcategory_uses_category_default(self):
        rows = build_rows([_bill(chosen_sub="不存在的子类")], self.cfg)
        self.assertEqual(rows[0][4], "日常用品")

    def test_empty_subcategory_is_allowed(self):
        rows = build_rows([_bill(chosen="食品酒水", chosen_sub="")], self.cfg)
        self.assertEqual(rows[0][3], "食品酒水")
        self.assertEqual(rows[0][4], "")


class TestEzBookkeepingFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = _Cfg(self.tmp.name)
        self.out = Path(self.tmp.name) / "data" / "output"
        self.out.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_by_month_writes_one_file_per_month(self):
        bills = [_bill(), _bill(month="2026-10", tx_time="2026-10-01 09:00:00")]
        written = export_by_month(self.cfg, bills)
        names = sorted(p.name for p, _ in written)
        self.assertEqual(names, ["ezbookkeeping_202610.csv", "ezbookkeeping_202611.csv"])

        text = (self.out / "ezbookkeeping_202611.csv").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(",".join(HEADER) + "\n"))
        self.assertFalse(text.startswith("\ufeff"))
        self.assertEqual(len(text.strip().split("\n")), 2)

    def test_file_uses_lf_and_no_bom(self):
        export_by_month(self.cfg, [_bill()])
        raw = (self.out / "ezbookkeeping_202611.csv").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", raw)

    def test_default_format_is_csv_only(self):
        from jz.target.exporter import export_by_month as export_all

        class _DefaultCfg(_Cfg):
            def get(self, key, default=None):
                if key == "export_format":
                    return None
                return super().get(key, default)

        written = export_all(_DefaultCfg(self.tmp.name), [_bill()])
        self.assertEqual([p.suffix for p, _ in written], [".csv"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
