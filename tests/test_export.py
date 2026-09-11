# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile
import unittest
from pathlib import Path

from jz.models import Bill
from jz.target.xls_export import build_rows, export_by_month

TEMPLATE_HEADER = ["交易类型", "日期", "一级分类", "二级分类", "支出账户",
                   "金额", "成员", "商家", "项目", "备注"]


class _Cfg:
    def __init__(self, root, **raw):
        self.root = Path(root)
        self.raw = raw

    def get(self, key, default=None):
        return self.raw.get(key, default)

    def path(self, key):
        return self.root / "out"


def _bill(**kw):
    base = dict(tx_time="2026-06-30 13:01:37", month="2026-06", bill_type="支出",
                amount=52.1, merchant="海王星辰", description="亲情卡",
                chosen="医疗保健", chosen_sub="药品费", chosen_account="储蓄卡",
                done=True)
    base.update(kw)
    return Bill(**base)


class TestXlsExport(unittest.TestCase):
    def test_template_columns_and_values(self):
        header, rows = build_rows([_bill()], _Cfg("."))
        self.assertEqual(header, TEMPLATE_HEADER)
        self.assertEqual(rows[0], ["支出", "2026-06-30 13:01:37", "医疗保健", "药品费",
                                   "储蓄卡", 52.1, "", "海王星辰", "", "亲情卡"])

    def test_combined_category_split_and_zero_skip(self):
        b1 = _bill(tx_time="2026-06-01", chosen="食品酒水/早午晚餐", chosen_sub="")
        b2 = _bill(tx_time="2026-06-01", amount=0.0, chosen="其他杂项")
        header, rows = build_rows([b1, b2], _Cfg("."))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "食品酒水")
        self.assertEqual(rows[0][3], "早午晚餐")

    def test_unconfirmed_skipped(self):
        b = _bill(done=False)
        _, rows = build_rows([b], _Cfg("."))
        self.assertEqual(rows, [])

    def test_datetime_normalized(self):
        _, rows = build_rows([_bill(tx_time="2026-07-06 16:13")], _Cfg("."))
        self.assertEqual(rows[0][1], "2026-07-06 16:13:00")
        _, rows2 = build_rows([_bill(tx_time="2026-07-06")], _Cfg("."))
        self.assertEqual(rows2[0][1], "2026-07-06 00:00:00")

    def test_invalid_subcategory_repaired(self):
        cfg = _Cfg(".", subcategory_map={"衣服饰品": ["衣服裤子", "化妆饰品"]})
        b = _bill(chosen="衣服饰品", chosen_sub="日常用品")
        _, rows = build_rows([b], cfg)
        self.assertEqual(rows[0][2], "衣服饰品")
        self.assertEqual(rows[0][3], "衣服裤子")

    def test_export_writes_xls(self):
        try:
            import xlwt  # noqa: F401
            import xlrd
        except ImportError:
            self.skipTest("未安装 xlwt/xlrd")
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _Cfg(tmp)
            (Path(tmp) / "out").mkdir(parents=True)
            written = export_by_month(cfg, [_bill()])
            self.assertEqual(len(written), 1)
            path = written[0][0]
            self.assertEqual(path.suffix, ".xls")
            sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
            self.assertEqual(sh.name, "支出")
            self.assertEqual(sh.cell_value(0, 0), "交易类型")
            self.assertEqual(sh.cell_value(1, 2), "医疗保健")
            self.assertEqual(sh.cell_value(1, 5), 52.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
