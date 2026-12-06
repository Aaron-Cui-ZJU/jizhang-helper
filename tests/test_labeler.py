# -*- coding: utf-8 -*-
import unittest

from jz.classify.labeler import classify_bills
from jz.models import Bill

SUB_MAP = {
    "食品酒水": ["早午晚餐", "买菜"],
    "居家物业": ["日常用品", "娃"],
}


def _bill(merchant="", description=""):
    return Bill(tx_time="2026-06-01 12:00:00", month="2026-06", bill_type="支出",
                amount=10.0, merchant=merchant, description=description)


class TestClassifyBills(unittest.TestCase):
    def test_rule_with_category_slash_subcategory_splits(self):
        bill = _bill("浙江乡村基")
        classify_bills([bill], {}, {"浙江乡村基": "食品酒水/早午晚餐"}, SUB_MAP)
        self.assertEqual(bill.predict, "食品酒水")
        self.assertEqual(bill.predict_sub, "早午晚餐")
        self.assertEqual(bill.confidence, 0.99)

    def test_rule_with_unknown_subcategory_keeps_category_only(self):
        bill = _bill("某某店")
        classify_bills([bill], {}, {"某某店": "食品酒水/不存在的子类"}, SUB_MAP)
        self.assertEqual(bill.predict, "食品酒水")
        self.assertEqual(bill.predict_sub, "")

    def test_rule_with_bare_subcategory_resolves_parent(self):
        bill = _bill("盒马")
        classify_bills([bill], {}, {"盒马": "买菜"}, SUB_MAP)
        self.assertEqual(bill.predict, "食品酒水")
        self.assertEqual(bill.predict_sub, "买菜")

    def test_rule_with_bare_category(self):
        bill = _bill("淘宝")
        classify_bills([bill], {}, {"淘宝": "居家物业"}, SUB_MAP)
        self.assertEqual(bill.predict, "居家物业")
        self.assertEqual(bill.predict_sub, "")

    def test_no_rule_and_no_model_leaves_bill_unpredicted(self):
        bill = _bill("奇怪商户")
        classify_bills([bill], {}, {}, SUB_MAP)
        self.assertEqual(bill.predict, "")
        self.assertEqual(bill.reason, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
