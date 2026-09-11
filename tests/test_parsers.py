# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from jz.fetch.alipay import parse_alipay
from jz.fetch.wechat import parse_wechat

ALIPAY_CSV = [
    "支付宝交易记录明细查询",
    "---------------------------------支付宝交易记录明细查询---------------------------------",
    "导出时间:[2025-01-05 10:15:00]",
    "交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,商家订单号,备注",
    "2025-01-05 08:12:30,餐饮美食,美团外卖,merchant@test.com,午餐,支出,25.50,花呗,交易成功,2025010500001,,公司午餐",
    "2025-01-06 12:00:00,服饰装扮,优衣库,shop@test.com,羽绒服,支出,399.00,余额宝,交易成功,2025010600002,,",
    "2025-01-07 09:00:00,转账红包,张三,13800000000,转账,收入,100.00,支付宝余额,交易成功,2025010700003,,",
]

WECHAT_CSV = [
    "微信支付账单明细,,,,,",
    "微信昵称：[测试用户],,,,,,",
    "起始时间：[2025-01-01 00:00:00] 终止时间：[2025-01-31 23:59:59],,,,,,",
    "共3笔记录,,,,,",
    "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注,",
    "2025-01-02 18:30:00,商户消费,滴滴出行,快车,支出,¥18.60,零钱,已入账,10000001,20000001,,",
    "2025-01-03 10:00:00,商户消费,京东商城,数码产品,,-¥99.00,信用卡,已退款,10000002,20000002,,",
    "2025-01-04 20:00:00,转账,同事小张,还款,收入,¥500.00,零钱,已到账,10000003,20000003,,",
]


class TestAlipay(unittest.TestCase):
    def test_parse(self):
        bills = parse_alipay(ALIPAY_CSV)
        self.assertIsNotNone(bills)
        self.assertEqual(len(bills), 3)
        self.assertEqual(bills[0].merchant, "美团外卖")
        self.assertEqual(bills[0].amount, 25.5)
        self.assertEqual(bills[0].bill_type, "支出")
        self.assertEqual(bills[0].source, "alipay")
        self.assertEqual(bills[0].month, "2025-01")
        self.assertEqual(bills[1].amount, 399.0)
        self.assertEqual(bills[2].bill_type, "收入")

    def test_wrong_format_returns_none(self):
        self.assertIsNone(parse_alipay(["hello,world"]))
        self.assertIsNone(parse_alipay([]))


class TestWechat(unittest.TestCase):
    def test_parse(self):
        bills = parse_wechat(WECHAT_CSV)
        self.assertIsNotNone(bills)
        self.assertEqual(len(bills), 3)
        self.assertEqual(bills[0].merchant, "滴滴出行")
        self.assertEqual(bills[0].amount, 18.6)
        # 退款行金额为负 -> 收入
        self.assertEqual(bills[1].bill_type, "收入")
        self.assertEqual(bills[1].amount, 99.0)
        self.assertEqual(bills[2].bill_type, "收入")
        self.assertEqual(bills[0].month, "2025-01")


if __name__ == "__main__":
    unittest.main(verbosity=2)