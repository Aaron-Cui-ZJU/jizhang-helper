# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from jz.models import Bill
from jz.fetch.family_card import parse_family_card_lines, is_family_card_image
from jz.fetch.base import (_apply_family_card, _apply_refunds, _dedup_fc_records,
                           _drop_zero_amount)
from pathlib import Path


# 模拟「亲情卡消费记录」截图的 OCR 结果（含退款、同分钟多笔）
OCR_LINES = [
    {"y": 100, "x": 95, "text": "2026年06月"},
    {"y": 100, "x": 1000, "text": "支出￥123.47"},
    {"y": 300, "x": 53, "text": "海王星辰（余杭安乐路店）"},
    {"y": 300, "x": 1178, "text": "-52.10"},
    {"y": 420, "x": 51, "text": "06月30日13:01"},
    {"y": 500, "x": 51, "text": "额度模式亲情卡"},
    {"y": 700, "x": 49, "text": "超市买东西－65.72"},
    {"y": 800, "x": 1025, "text": "部分退款0.95元"},
    {"y": 820, "x": 51, "text": "06月29日18:35"},
    {"y": 900, "x": 51, "text": "额度模式亲情卡"},
    {"y": 1100, "x": 51, "text": "产后月子护膝"},
    {"y": 1100, "x": 1178, "text": "-39.65"},
    {"y": 1200, "x": 1130, "text": "已全额退款"},
    {"y": 1220, "x": 51, "text": "06月28日22:59"},
    {"y": 1300, "x": 51, "text": "额度模式亲情卡"},
    {"y": 1500, "x": 51, "text": "叮咚买菜-2606290940082967955"},
    {"y": 1500, "x": 1172, "text": "-53.48"},
    {"y": 1620, "x": 51, "text": "06月28日09:00"},
    {"y": 1700, "x": 51, "text": "额度模式亲情卡"},
]


class TestFamilyCardParse(unittest.TestCase):
    def test_is_family_card_image(self):
        self.assertTrue(is_family_card_image(Path("data/inbox/亲情付202606.jpg")))
        self.assertTrue(is_family_card_image(Path("data/inbox/26年11月-1.jpg")))
        self.assertFalse(is_family_card_image(Path("data/inbox/alipay.zip")))
        self.assertFalse(is_family_card_image(Path("data/inbox/账单.csv")))

    def test_parse_lines(self):
        recs = parse_family_card_lines(OCR_LINES)
        self.assertEqual(len(recs), 4)

        a = recs[0]
        self.assertEqual(a["amount"], 52.10)
        self.assertEqual(a["refund"], 0.0)
        self.assertEqual(a["day"], 30)
        self.assertIn("海王星辰", a["merchant"])

        b = recs[1]
        self.assertEqual(b["amount"], 65.72)
        self.assertEqual(b["refund"], 0.95)
        self.assertEqual(b["merchant"], "超市买东西")

        c = recs[2]
        self.assertTrue(c["full_refund"])
        self.assertEqual(c["refund"], 39.65)

        d = recs[3]
        self.assertEqual(d["amount"], 53.48)
        self.assertEqual(d["merchant"], "叮咚买菜-2606290940082967955")


def _qq(tx_time, amount, refund=0.0, desc="亲情卡", merchant="佳琪(刘佳琪)"):
    return Bill(source="alipay", tx_time=tx_time, month=tx_time[:7], bill_type="支出",
                amount=amount, refund=refund, merchant=merchant, description=desc)


class TestFamilyCardMerge(unittest.TestCase):
    def test_merge_enriches_and_nets_refund(self):
        bills = [
            _qq("2026-06-30 13:01:37", 52.10),
            _qq("2026-06-29 18:35:37", 65.72, refund=0.95),
            _qq("2026-06-28 22:59:35", 39.65, refund=39.65),
            _qq("2026-06-28 09:00:00", 53.48),
            _qq("2026-06-27 10:00:00", 12.34),   # 截图里没有，应保留
            Bill(source="wechat", tx_time="2026-06-30 08:00:00", month="2026-06",
                 bill_type="支出", amount=5.0, merchant="早餐", description="包子"),
        ]
        recs = parse_family_card_lines(OCR_LINES)
        out = _apply_refunds(_apply_family_card(bills, recs))

        by_time = {b.tx_time: b for b in out}
        # 匹配到商品名
        self.assertEqual(by_time["2026-06-30 13:01:37"].merchant, "海王星辰（余杭安乐路店）")
        self.assertEqual(by_time["2026-06-30 13:01:37"].amount, 52.10)
        # 部分退款 -> 净额
        self.assertEqual(by_time["2026-06-29 18:35:37"].amount, 64.77)
        self.assertEqual(by_time["2026-06-29 18:35:37"].refund, 0.95)
        # 全额退款 -> 剔除
        self.assertNotIn("2026-06-28 22:59:35", by_time)
        # 截图没有的支付宝亲情卡 -> 保留
        self.assertIn("2026-06-27 10:00:00", by_time)
        # 非亲情卡记录不受影响
        self.assertEqual(by_time["2026-06-30 08:00:00"].merchant, "早餐")

    def test_image_only_records_added(self):
        recs = parse_family_card_lines(OCR_LINES)
        out = _apply_refunds(_apply_family_card([], recs))
        # 全额退款的不加入；其余 3 笔加入
        self.assertEqual(len(out), 3)
        self.assertFalse(any(b.amount <= 0 for b in out))

    def test_partial_refund_net_amount_matches_gross_record(self):
        # Alipay exported the net amount, so the screenshot refund must not be subtracted twice.
        bills = [_qq("2026-11-05 15:50:51", 141.03)]
        recs = [{"month": "2026-11", "day": 5, "hour": 15, "minute": 50,
                 "amount": 141.10, "refund": 0.07, "full_refund": False,
                 "merchant": "盒马-福建红肉蜜柚1个装"}]
        out = _apply_refunds(_apply_family_card(bills, recs))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].merchant, "盒马-福建红肉蜜柚1个装")
        self.assertAlmostEqual(out[0].amount, 141.03)
        self.assertAlmostEqual(out[0].refund, 0.0)

    def test_same_transaction_from_two_screenshots_is_merged(self):
        recs = [
            {"month": "2026-11", "day": 4, "hour": 17, "minute": 43,
             "amount": 129.39, "refund": 129.39, "full_refund": True,
             "merchant": "加绒瑜伽裤无中缝高腰紧身裤保暖丨"},
            {"month": "2026-11", "day": 4, "hour": 17, "minute": 43,
             "amount": 129.39, "refund": 129.39, "full_refund": True,
             "merchant": "加绒瑜伽裤无中缝高腰紧身裤保暖|"},
        ]
        merged = _dedup_fc_records(recs)
        self.assertEqual(len(merged), 1)
        self.assertIn("加绒瑜伽裤", merged[0]["merchant"])


class TestDropZeroAmount(unittest.TestCase):
    def test_drop_zero(self):
        bills = [
            Bill(amount=0.0, merchant="a"),
            Bill(amount=52.1, merchant="b"),
            Bill(amount=0.004, merchant="c"),
            Bill(amount=0.01, merchant="d"),
        ]
        kept, dropped = _drop_zero_amount(bills)
        self.assertEqual(dropped, 2)
        self.assertEqual([b.merchant for b in kept], ["b", "d"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
