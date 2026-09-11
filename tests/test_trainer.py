# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest

from jz.learn.trainer import build_model, evaluate
from jz.classify.labeler import predict_from_model, classify_bills
from jz.models import Bill

SAMPLES = [
    ("美团外卖 午餐", "餐饮"),
    ("饿了么 外卖", "餐饮"),
    ("瑞幸咖啡", "餐饮"),
    ("滴滴出行 快车", "交通"),
    ("地铁通", "交通"),
    ("中国石油 加油", "交通"),
    ("淘宝 衣服", "购物"),
    ("京东 家电", "购物"),
    ("拼多多 日用品", "购物"),
    ("国家电网 电费", "水电煤"),
    ("水费缴费", "水电煤"),
]


class TestTrainer(unittest.TestCase):
    def test_build_and_predict(self):
        model = build_model(SAMPLES)
        self.assertEqual(sorted(model["categories"]), ["交通", "水电煤", "购物", "餐饮"])
        cat, conf, kws = predict_from_model(model, "美团外卖 晚饭")
        self.assertEqual(cat, "餐饮")
        self.assertGreater(conf, 0.5)
        cat, _, _ = predict_from_model(model, "滴滴 打车")
        self.assertEqual(cat, "交通")

    def test_evaluate(self):
        model = build_model(SAMPLES)
        report = evaluate(model, SAMPLES)
        self.assertGreaterEqual(report["accuracy"], 0.5)
        self.assertEqual(report["total"], len(SAMPLES))


class TestClassifier(unittest.TestCase):
    def test_manual_rules_priority(self):
        b = Bill(merchant="美团外卖", description="晚餐")
        classify_bills([b], {}, {"美团": "餐饮"})
        self.assertEqual(b.predict, "餐饮")
        self.assertEqual(b.confidence, 0.99)

    def test_manual_rule_targets_subcategory(self):
        # manual_rules 的目标可以直接是子分类名，反查出父分类
        b = Bill(merchant="瑞幸咖啡", description="")
        smap = {"食品酒水": ["早午晚餐", "水果零食"],
                "行车交通": ["私家车费用", "打车租车"]}
        classify_bills([b], {}, {"瑞幸": "早午晚餐"}, smap)
        self.assertEqual(b.predict, "食品酒水")
        self.assertEqual(b.predict_sub, "早午晚餐")

    def test_model_prediction_has_no_predict_sub(self):
        b = Bill(merchant="中国石油 加油", description="")
        model = build_model(SAMPLES)
        classify_bills([b], model, {})
        self.assertEqual(b.predict, "交通")
        self.assertEqual(b.predict_sub, "")


class TestHistoryXlsx(unittest.TestCase):
    def test_read_suishouji_xlsx(self):
        import tempfile
        from pathlib import Path
        from jz.config import Config
        from jz.learn.trainer import iter_history_samples
        try:
            import openpyxl
        except ImportError:
            self.skipTest("未安装 openpyxl")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdir = root / "data" / "history"
            hdir.mkdir(parents=True)
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["交易类型", "日期", "一级分类", "二级分类", "支出账户",
                       "账户币种", "金额", "成员", "商家", "备注"])
            ws.append(["支出", "2025-12-31 12:08:50", "行车交通", "私家车费用",
                       "银行卡", "CNY", "1860.0", "Aaron", "", "byd"])
            ws.append(["支出", "2025-12-31 11:40:27", "食品酒水", "早午晚餐",
                       "银行卡", "CNY", "57.24", "Aaron", "美团外卖", ""])
            ws.append(["支出", "2025-12-31 11:40:27", "人情往来", "送礼请客",
                       "银行卡", "CNY", "1000.0", "Aaron", "", "王奇结婚"])
            wb.save(hdir / "账本.xlsx")

            cfg = Config(root, {"data": {"history_dir": "data/history"}})
            samples = list(iter_history_samples(cfg))
            self.assertEqual(len(samples), 3)
            # 样本为 (文本, 一级分类, 二级分类)
            self.assertIn(("byd", "行车交通", "私家车费用"), samples)
            self.assertIn(("美团外卖", "食品酒水", "早午晚餐"), samples)
            self.assertIn(("王奇结婚", "人情往来", "送礼请客"), samples)


class TestSubcategoryPrediction(unittest.TestCase):
    SAMPLES = [
        ("美团外卖 午餐", "食品酒水", "早午晚餐"),
        ("饿了么 外卖", "食品酒水", "早午晚餐"),
        ("盒马 买菜", "食品酒水", "买菜"),
        ("叮咚买菜", "食品酒水", "买菜"),
        ("滴滴出行", "行车交通", "打车租车"),
        ("地铁", "行车交通", "公共交通"),
    ]
    SMAP = {"食品酒水": ["早午晚餐", "买菜"],
            "行车交通": ["打车租车", "公共交通"]}

    def test_predict_sub_within_parent(self):
        from jz.classify.labeler import predict_sub_from_model
        model = build_model(self.SAMPLES)
        self.assertEqual(
            predict_sub_from_model(model, "盒马", "食品酒水", self.SMAP), "买菜")
        self.assertEqual(
            predict_sub_from_model(model, "美团外卖", "食品酒水", self.SMAP), "早午晚餐")
        self.assertEqual(
            predict_sub_from_model(model, "地铁", "行车交通", self.SMAP), "公共交通")
        # 父分类的候选里没有匹配 -> 空
        self.assertEqual(
            predict_sub_from_model(model, "美团外卖", "行车交通", self.SMAP), "")

    def test_classify_fills_predict_sub(self):
        model = build_model(self.SAMPLES)
        b = Bill(merchant="盒马", description="")
        classify_bills([b], model, {}, self.SMAP)
        self.assertEqual(b.predict, "食品酒水")
        self.assertEqual(b.predict_sub, "买菜")


if __name__ == "__main__":
    unittest.main(verbosity=2)