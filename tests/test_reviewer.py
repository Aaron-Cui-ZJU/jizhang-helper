# -*- coding: utf-8 -*-
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jz.confirm.reviewer import _choose_subcategory, review
from jz.models import Bill


class _Cfg:
    def __init__(self, subcategory_map):
        self._m = subcategory_map

    def get(self, key, default=None):
        if key == "subcategory_map":
            return self._m
        return default


class TestChooseSubcategory(unittest.TestCase):
    def test_single_candidate_returns_default_without_asking(self):
        cfg = _Cfg({"餐饮": ["早午晚餐"]})
        with patch("builtins.input", side_effect=AssertionError("不应询问")):
            self.assertEqual(_choose_subcategory(cfg, "餐饮", "早午晚餐"), "早午晚餐")

    def test_no_candidate_returns_default(self):
        cfg = _Cfg({})
        with patch("builtins.input", side_effect=AssertionError("不应询问")):
            self.assertEqual(_choose_subcategory(cfg, "交通", "公共汽车"), "公共汽车")

    def test_multiple_candidates_enter_uses_default(self):
        cfg = _Cfg({"餐饮": ["早午晚餐", "零食", "外卖"]})
        with patch("builtins.input", return_value=""):
            self.assertEqual(_choose_subcategory(cfg, "餐饮", "早午晚餐"), "早午晚餐")

    def test_multiple_candidates_typed_uses_typed(self):
        cfg = _Cfg({"餐饮": ["早午晚餐", "零食", "外卖"]})
        with patch("builtins.input", return_value="外卖"):
            self.assertEqual(_choose_subcategory(cfg, "餐饮", "早午晚餐"), "外卖")

    def test_empty_default_uses_first_candidate(self):
        cfg = _Cfg({"餐饮": ["早午晚餐", "零食"]})
        with patch("builtins.input", return_value=""):
            self.assertEqual(_choose_subcategory(cfg, "餐饮", ""), "早午晚餐")


class _PathCfg:
    def __init__(self, root):
        self.root = Path(root)

    def path(self, key):
        return self.root / "data" / "history"


class TestAppendConfirmed(unittest.TestCase):
    def test_stores_chosen_sub(self):
        from jz.confirm.reviewer import append_confirmed
        from jz.models import Bill
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _PathCfg(tmp)
            (Path(tmp) / "data" / "history").mkdir(parents=True)
            b = Bill(tx_time="2026-06-30 13:01:37", month="2026-06", bill_type="支出",
                     amount=52.10, merchant="海王星辰", description="亲情卡",
                     chosen="医疗保健", chosen_sub="药品费", source="alipay", done=True)
            append_confirmed(cfg, [b])
            text = (Path(tmp) / "data" / "history" / "confirmed.csv").read_text(encoding="utf-8-sig")
            self.assertIn("chosen_sub", text)
            self.assertIn("药品费", text)

    def test_migrates_old_format(self):
        from jz.confirm.reviewer import append_confirmed
        from jz.models import Bill
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _PathCfg(tmp)
            hdir = Path(tmp) / "data" / "history"
            hdir.mkdir(parents=True)
            (hdir / "confirmed.csv").write_text(
                "日期,类型,金额,商家,说明,chosen,来源\n"
                "2026-06-01,支出,10.00,早餐店,包子,食品酒水,alipay\n", encoding="utf-8-sig")
            b = Bill(tx_time="2026-06-30 13:01:37", month="2026-06", bill_type="支出",
                     amount=52.10, merchant="海王星辰", description="亲情卡",
                     chosen="医疗保健", chosen_sub="药品费", source="alipay", done=True)
            append_confirmed(cfg, [b])
            lines = (hdir / "confirmed.csv").read_text(encoding="utf-8-sig").splitlines()
            self.assertTrue(any("药品费" in ln for ln in lines))
            self.assertTrue(any("早餐店" in ln for ln in lines))   # 旧记录保留
            # 新表头包含 chosen_sub
            self.assertIn("chosen_sub", lines[0])


class _ReviewCfg:
    def __init__(self, root, categories, submap, account_map=None):
        self.root = Path(root)
        self._cats = categories
        self._sub = submap
        self._acc = account_map or {}

    def get(self, key, default=None):
        return {
            "categories": self._cats,
            "subcategory_map": self._sub,
            "account_map": self._acc,
            "default_account": "现金",
        }.get(key, default)

    def path(self, key):
        return self.root / "data" / "history"


def _mkbill(merchant, amount=10.0):
    return Bill(tx_time="2026-06-01 12:00:00", month="2026-06", bill_type="支出",
                amount=amount, merchant=merchant)


class TestReviewInteractive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (Path(self.tmp.name) / "data" / "history").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_invalid_category_reasks(self):
        cfg = _ReviewCfg(self.tmp.name, ["食品酒水"], {"食品酒水": ["早午晚餐"]})
        b = _mkbill("测试店")
        with patch("builtins.input", side_effect=["不存在的分类", "食品酒水"]):
            review(cfg, [b])
        self.assertEqual(b.chosen, "食品酒水")
        self.assertTrue(b.done)

    def test_invalid_subcategory_reasks(self):
        cfg = _ReviewCfg(self.tmp.name, ["食品酒水"],
                         {"食品酒水": ["早午晚餐", "买菜"]})
        b = _mkbill("测试店")
        with patch("builtins.input", side_effect=["食品酒水", "不存在的子类", "买菜"]):
            review(cfg, [b])
        self.assertEqual(b.chosen, "食品酒水")
        self.assertEqual(b.chosen_sub, "买菜")

    def test_undo_and_reenter(self):
        cfg = _ReviewCfg(self.tmp.name, ["食品酒水", "行车交通"],
                         {"食品酒水": ["早午晚餐"], "行车交通": ["打车租车"]})
        b1 = _mkbill("a", 10)
        b2 = _mkbill("b", 20)
        # 第一笔先填错，u 撤销后重填；第二笔正常
        with patch("builtins.input", side_effect=["食品酒水", "u", "行车交通", "食品酒水"]):
            review(cfg, [b1, b2])
        self.assertEqual(b1.chosen, "行车交通")
        self.assertEqual(b2.chosen, "食品酒水")

    def test_undo_at_first_does_nothing(self):
        cfg = _ReviewCfg(self.tmp.name, ["食品酒水"], {"食品酒水": ["早午晚餐"]})
        b = _mkbill("a")
        with patch("builtins.input", side_effect=["u", "食品酒水"]):
            review(cfg, [b])
        self.assertEqual(b.chosen, "食品酒水")


if __name__ == "__main__":
    unittest.main(verbosity=2)