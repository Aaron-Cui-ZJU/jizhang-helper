# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile
import unittest
from pathlib import Path

from jz.config import Config
from jz.fetch.base import fetch_all

ALIPAY_CSV = "\n".join([
    "支付宝交易记录明细查询",
    "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态",
    "2025-01-05 08:12:30,餐饮美食,美团外卖,午餐,支出,25.50,花呗,交易成功",
    "2025-01-06 12:00:00,服饰装扮,优衣库,羽绒服,支出,399.00,余额宝,交易成功",
])

MULTI_MONTH_CSV = "\n".join([
    "支付宝交易记录明细查询",
    "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态",
    "2025-01-05 08:12:30,餐饮美食,美团外卖,午餐,支出,25.50,花呗,交易成功",
    "2025-02-06 12:00:00,服饰装扮,优衣库,羽绒服,支出,399.00,余额宝,交易成功",
    "2025-03-07 09:00:00,交通出行,滴滴出行,快车,支出,18.00,余额宝,交易成功",
])


def _cfg(root, **extra):
    raw = {
        "data": {
            "inbox_dir": "data/inbox",
            "history_dir": "data/history",
            "output_dir": "data/output",
        },
        "month": None,
    }
    raw.update(extra)
    return Config(root, raw)


class TestDuplicateSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.inbox = self.root / "data" / "inbox"
        self.inbox.mkdir(parents=True)
        (self.root / "data" / "output").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_source_files_keep_one_named_family_card_bill(self):
        from unittest.mock import patch

        csv_text = "\n".join([
            "支付宝交易记录明细查询",
            "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态",
            "2025-01-05 08:12:30,母婴,佳琪,亲情卡,支出,25.50,支付宝,交易成功",
        ])
        (self.inbox / "alipay_202501.csv").write_text(csv_text, encoding="utf-8")
        (self.inbox / "alipay_202501_1.csv").write_text(csv_text, encoding="utf-8")
        (self.inbox / "shot.jpg").write_bytes(b"not a real image")

        recs = [{"month": "2025-01", "day": 5, "hour": 8, "minute": 12,
                 "amount": 25.50, "refund": 0.0, "full_refund": False,
                 "merchant": "宝宝纸尿裤"}]
        with patch("jz.fetch.base.parse_family_card_image", return_value=recs):
            bills = fetch_all(_cfg(self.root))
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills[0].merchant, "宝宝纸尿裤")


class TestArchiveDone(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.inbox = self.root / "data" / "inbox"
        self.inbox.mkdir(parents=True)
        (self.root / "data" / "output").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_archives_processed_files(self):
        (self.inbox / "alipay_202501.csv").write_text(ALIPAY_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root))
        self.assertEqual(len(bills), 2)
        self.assertFalse((self.inbox / "alipay_202501.csv").exists())
        self.assertTrue((self.inbox / "done" / "alipay_202501.csv").exists())

    def test_filtered_month_not_archived(self):
        (self.inbox / "alipay_202501.csv").write_text(ALIPAY_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root, month="2025-02"))
        self.assertEqual(bills, [])
        self.assertTrue((self.inbox / "alipay_202501.csv").exists())
        self.assertFalse((self.inbox / "done").exists())

    def test_archive_disabled(self):
        (self.inbox / "alipay_202501.csv").write_text(ALIPAY_CSV, encoding="utf-8")
        fetch_all(_cfg(self.root, archive_done=False))
        self.assertTrue((self.inbox / "alipay_202501.csv").exists())

    def test_unrecognized_file_kept(self):
        (self.inbox / "alipay_202501.csv").write_text(ALIPAY_CSV, encoding="utf-8")
        (self.inbox / "notes.txt").write_text("hello world", encoding="utf-8")
        fetch_all(_cfg(self.root))
        self.assertTrue((self.inbox / "notes.txt").exists())

    def test_multiple_months_list(self):
        (self.inbox / "alipay.csv").write_text(MULTI_MONTH_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root, month=["2025-01", "2025-03"]))
        self.assertEqual(sorted(b.month for b in bills), ["2025-01", "2025-03"])

    def test_multiple_months_comma_string(self):
        (self.inbox / "alipay.csv").write_text(MULTI_MONTH_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root, month="2025-01,2025-02"))
        self.assertEqual(sorted(b.month for b in bills), ["2025-01", "2025-02"])

    def test_multimonth_file_partial_not_archived(self):
        # 一个文件含 1/2/3 月，只处理 1 月时不能归档（否则 2、3 月会丢）
        (self.inbox / "alipay.csv").write_text(MULTI_MONTH_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root, month="2025-01"))
        self.assertEqual([b.month for b in bills], ["2025-01"])
        self.assertTrue((self.inbox / "alipay.csv").exists())
        self.assertFalse((self.inbox / "done").exists())

    def test_multimonth_file_all_months_archived(self):
        (self.inbox / "alipay.csv").write_text(MULTI_MONTH_CSV, encoding="utf-8")
        bills = fetch_all(_cfg(self.root, month="2025-01,2025-02,2025-03"))
        self.assertEqual(len(bills), 3)
        self.assertTrue((self.inbox / "done" / "alipay.csv").exists())

    def test_want_months_helper(self):
        from jz.fetch.base import _want_months
        self.assertIsNone(_want_months(_cfg(self.root)))
        self.assertEqual(_want_months(_cfg(self.root, month="2025-01")), {"2025-01"})
        self.assertEqual(_want_months(_cfg(self.root, month="2025-01,2025-02")),
                         {"2025-01", "2025-02"})
        self.assertEqual(_want_months(_cfg(self.root, month=["2025-01", "2025-03"])),
                         {"2025-01", "2025-03"})
        # 命令行 --month 是 append，会把逗号串放进列表里
        self.assertEqual(_want_months(_cfg(self.root, month=["2025-01,2025-02"])),
                         {"2025-01", "2025-02"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
