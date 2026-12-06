# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import tempfile
import unittest
from pathlib import Path

from jz.config import Config
from jz.sync.syncer import collect_history, sync_config

SSJ_CSV = "\n".join([
    "记账日期,类型,分类,子分类,账户,金额,商家,备注",
    "2025-01-02,支出,餐饮,早午晚餐,支付宝,25.50,美团外卖,午餐",
    "2025-01-03,支出,餐饮,早午晚餐,微信钱包,18.00,肯德基,",
    "2025-01-04,支出,交通,公共汽车,支付宝,2.00,公交集团,",
    "2025-01-05,支出,交通,出租车,现金,25.00,出租车,",
    "2025-01-06,收入,其他收入,,支付宝,500.00,转账,",
])

# 另一种导出格式：一级/二级分类 + 前置说明行
SSJ2_CSV = "\n".join([
    "随手记账本导出",
    "时间范围：2025年",
    "记账日期,类型,一级分类,二级分类,账户,金额,商家",
    "2025-02-01,支出,餐饮,零食,现金,10.00,便利店",
])

CONFIRMED_CSV = "日期,类型,金额,商家,说明,chosen,来源\n" \
    "2025-01-02,支出,25.50,美团外卖,午餐,餐饮,alipay\n"


class TestSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        hdir = root / "data" / "history"
        hdir.mkdir(parents=True)
        (hdir / "ssj.csv").write_text(SSJ_CSV, encoding="utf-8")
        (hdir / "confirmed.csv").write_text(CONFIRMED_CSV, encoding="utf-8")
        self.hdir = hdir
        self.cfg_path = root / "config.json"
        self.cfg_path.write_text(json.dumps({
            "data": {
                "inbox_dir": "data/inbox",
                "history_dir": "data/history",
                "output_dir": "data/output",
            },
            "categories": ["餐饮", "购物"],
            "subcategory_map": {"餐饮": ["晚午餐"], "购物": ["日用品"]},
            "account_map": {"支付宝余额": "支付宝", "零钱": "不存在的账户"},
            "manual_rules": {"美团": "餐饮", "京东": "购物"},
        }, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _cfg(self):
        return Config.load(self.cfg_path)

    def test_collect(self):
        data = collect_history(self._cfg())
        self.assertEqual(data["cats"]["餐饮"], 2)
        self.assertEqual(data["cats"]["交通"], 2)
        self.assertEqual(data["cats"]["其他收入"], 1)
        self.assertNotIn("购物", data["cats"])          # 账本里没用过的分类不会出现
        self.assertEqual(data["subs"]["餐饮"].most_common(1)[0][0], "早午晚餐")
        self.assertEqual(data["subs"]["交通"].most_common(1)[0][0], "公共汽车")
        self.assertIn("支付宝", data["accounts"])
        self.assertIn("现金", data["accounts"])
        self.assertEqual(data["files"], ["ssj.csv"])    # confirmed.csv 被自动跳过

    def test_collect_alt_columns(self):
        (self.hdir / "ssj2.csv").write_text(SSJ2_CSV, encoding="utf-8")
        data = collect_history(self._cfg())
        self.assertEqual(data["cats"]["餐饮"], 3)       # 两个文件合并统计
        self.assertEqual(data["subs"]["餐饮"]["零食"], 1)

    def test_sync_updates_config(self):
        self.assertTrue(sync_config(self._cfg(), self.cfg_path))
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        # 按使用频次降序，同频次按名称排序
        self.assertEqual(raw["categories"], ["交通", "餐饮", "其他收入"])
        # subcategory_map 是 {分类: [全部子分类, ...]}，按使用频次排序
        self.assertEqual(raw["subcategory_map"]["餐饮"], ["早午晚餐"])
        self.assertEqual(raw["subcategory_map"]["交通"], ["公共汽车", "出租车"])
        # 已合并进 subcategory_map，不再有独立 subcategories 键
        self.assertNotIn("subcategories", raw)
        # 其余配置保持不动
        self.assertEqual(raw["account_map"]["零钱"], "不存在的账户")
        self.assertEqual(raw["manual_rules"]["京东"], "购物")

    def _set_pinned(self, items):
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        raw["pinned_subcategories"] = items
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    def test_pinned_subcategory_survives_sync(self):
        self._set_pinned(["购物/母婴用品"])          # 账本里既没用过购物，也没用过母婴用品
        self.assertTrue(sync_config(self._cfg(), self.cfg_path))
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertIn("购物", raw["categories"])
        self.assertIn("母婴用品", raw["subcategory_map"]["购物"])

    def test_pinned_existing_subcategory_not_duplicated(self):
        self._set_pinned(["餐饮/早午晚餐"])
        self.assertTrue(sync_config(self._cfg(), self.cfg_path))
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["subcategory_map"]["餐饮"].count("早午晚餐"), 1)

    def test_path_style_rule_target_not_warned(self):
        import contextlib
        import io
        raw = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        raw["manual_rules"] = {"美团": "餐饮/早午晚餐", "神秘商户": "不存在的分类"}
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sync_config(self._cfg(), self.cfg_path, dry_run=True)
        out = buf.getvalue()
        self.assertIn("神秘商户", out)
        self.assertNotIn("美团", out)

    def test_dry_run_no_write(self):
        before = self.cfg_path.read_text(encoding="utf-8")
        self.assertTrue(sync_config(self._cfg(), self.cfg_path, dry_run=True))
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), before)

    def test_no_history_returns_false(self):
        (self.hdir / "ssj.csv").unlink()
        (self.hdir / "confirmed.csv").unlink()
        before = self.cfg_path.read_text(encoding="utf-8")
        self.assertFalse(sync_config(self._cfg(), self.cfg_path))
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), before)

    def test_collect_xlsx(self):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["记账日期", "类型", "分类", "子分类", "账户", "金额", "商家"])
        for r in [
            ["2025-03-01", "支出", "餐饮", "早午晚餐", "支付宝", "30.00", "奶茶店"],
            ["2025-03-02", "收入", "工资", None, "银行卡", "8000.00", "公司"],
        ]:
            ws.append(r)
        xlsx = self.hdir / "ssj.xlsx"
        wb.save(xlsx)

        data = collect_history(self._cfg())
        self.assertEqual(data["cats"]["餐饮"], 3)   # CSV(2) + Excel(1) 合并
        self.assertEqual(data["cats"]["工资"], 1)   # Excel 里的收入分类
        self.assertNotIn("工资", data["subs"])       # 空子分类不会污染 subs
        self.assertIn(xlsx.name, data["files"])

    def test_collect_zip(self):
        import zipfile
        # zip 包里是账本 csv，且还混了一个无关文件
        zip_path = self.hdir / "ssj.zip"
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("流水.csv", SSJ_CSV)
            z.writestr("说明.txt", "随手记账本导出\n")

        data = collect_history(self._cfg())
        self.assertEqual(data["cats"]["餐饮"], 4)     # ssj.csv(2) + zip(2) 合并
        self.assertEqual(data["cats"]["其他收入"], 2)
        self.assertEqual(data["subs"]["交通"].most_common(1)[0][0], "公共汽车")
        self.assertIn(zip_path.name, data["files"])

    def test_collect_zip_takes_first_ledger(self):
        import zipfile
        # zip 里先放一个支付宝样式的文件（无「分类」列），再放账本 csv，应能自动跳过前一个
        other = ("交易时间,交易分类,交易对方,收/支,金额\n"
                 "2025-04-01 10:00:00,餐饮美食,美团,支出,20.00\n")
        ledger = ("记账日期,类型,分类,子分类,账户,金额,商家\n"
                  "2025-04-02,支出,交通,打车,支付宝,40.00,滴滴\n")
        zip_path = self.hdir / "mixed.zip"
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("alipay.csv", other)
            z.writestr("ledger.csv", ledger)

        data = collect_history(self._cfg())
        self.assertEqual(data["cats"]["交通"], 3)    # 原有2 + zip内1
        self.assertEqual(data["cats"]["餐饮"], 2)    # 支付宝文件被跳过，未计入
        self.assertIn(zip_path.name, data["files"])

    def test_collect_zip_bad_zip(self):
        (self.hdir / "broken.zip").write_bytes(b"not a zip at all")
        data = collect_history(self._cfg())
        # 坏 zip 被跳过，不影响其它文件
        self.assertEqual(data["cats"]["餐饮"], 2)
        self.assertNotIn("broken.zip", data["files"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
