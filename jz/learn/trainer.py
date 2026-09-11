# -*- coding: utf-8 -*-
"""从历史账单中学习“商户/说明 -> 分类”的习惯模型。"""
from __future__ import annotations

import csv
import json
import math
import random
from collections import Counter, defaultdict

from ..util.text import ngrams


# ---------- 历史数据加载 ----------

def _read_lines(p):
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法读取 {p.name} 的编码")


def _read_rows(p):
    """读取账本为「单元格列表」，兼容 CSV/TXT 与 Excel(.xlsx)。"""
    if p.suffix.lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise ValueError(f"读取 {p.name} 需要先安装 openpyxl：pip install openpyxl")
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # 忽略「no default style」等提示
            wb = openpyxl.load_workbook(p, read_only=True)
        try:
            sheet = wb.active
            return [[str(c) if c is not None else "" for c in row]
                    if row else [] for row in sheet.iter_rows(values_only=True)]
        finally:
            wb.close()
    return [list(r) for r in csv.reader(_read_lines(p))]


def iter_history_samples(cfg):
    """遍历历史目录里所有带分类标签的账本，产出 (文本, 分类, 子分类) 样本。

    支持 CSV / TXT / Excel(.xlsx)。识别三类文件：
    - 本程序确认结果（含 chosen 列，子分类取 chosen_sub）
    - 支付宝历史账单（含 交易分类 + 交易对方，无子分类）
    - 随手记导出账本（含 分类/一级分类 + 二级分类 + 商家/明细/备注）
    子分类可能为空字符串。
    """
    hdir = cfg.path("history_dir")
    for p in sorted(hdir.iterdir()):
        if p.suffix.lower() not in (".csv", ".txt", ".xlsx"):
            continue
        try:
            rows = _read_rows(p)
        except ValueError as e:
            print(f"{p.name}: {e}")
            continue
        if not rows:
            continue
        names = [c.strip() for c in rows[0]]
        def get(row, key):
            j = names.index(key) if key in names else None
            return row[j].strip() if (j is not None and j < len(row)) else ""

        kind = None
        cat_key = None
        sub_key = None
        text_keys = []
        if "chosen" in names:                                # 本程序的确认结果
            kind = "confirmed"; cat_key = "chosen"
            sub_key = "chosen_sub" if "chosen_sub" in names else None
            text_keys = [k for k in ("商家", "说明", "商户", "商品") if k in names]
        elif "交易分类" in names and "交易对方" in names:      # 支付宝旧账单
            kind = "alipay"; cat_key = "交易分类"
            text_keys = ["交易对方", "商品说明"]
        else:
            # 随手记导出：分类列可能是「分类」，也可能是「一级分类」
            cat_key = next((k for k in ("分类", "一级分类", "类别") if k in names), None)
            if cat_key and any(k in names for k in ("商家", "明细", "备注", "商品")):
                kind = "suishouji"
                sub_key = next((k for k in ("子分类", "二级分类") if k in names), None)
                text_keys = [k for k in ("商家", "明细", "备注", "商品") if k in names]

        if kind is None:
            print(f"跳过历史文件 {p.name}：列 {names} 无法识别")
            continue

        count = 0
        for row in rows[1:]:
            if not row or not row[0].strip():
                continue
            cat = get(row, cat_key)
            if not cat:
                continue
            sub = get(row, sub_key) if sub_key else ""
            text = " ".join(get(row, k) for k in text_keys if get(row, k))
            if text:
                count += 1
                yield text, cat, sub
        print(f"历史文件 {p.name}（{kind}）：{count} 条样本")


# ---------- 模型构建 ----------

def _norm_samples(samples):
    """兼容 (文本, 分类) 与 (文本, 分类, 子分类) 两种样本。"""
    for s in samples:
        text, cat = s[0], s[1]
        sub = s[2] if len(s) > 2 else ""
        yield text, cat, sub


def _token_scores(tf: dict, doc_sets: dict) -> dict:
    """由「标签 -> 词频」计算每个 n-gram 在各标签下的区分度分数。"""
    n_label = len(tf)
    token_scores = {}
    for label, counter in tf.items():
        for token, cnt in counter.items():
            others = sum(c.get(token, 0) for lab2, c in tf.items() if lab2 != label)
            gain = cnt - others
            if gain > 0:
                spread = n_label - len(doc_sets[token]) + 1
                token_scores.setdefault(token, {})[label] = (cnt + 1) * math.log1p(gain) * spread
    return token_scores


def build_model(samples: list) -> dict:
    """样本格式：[(文本, 分类[, 子分类]), ...]，同时学习父分类与子分类。"""
    samples = list(_norm_samples(samples))
    if not samples:
        return {}

    tf = defaultdict(Counter)          # tf[分类][n-gram]
    cat_docs = defaultdict(set)        # n-gram -> 分类集合
    sub_tf = defaultdict(Counter)      # sub_tf[子分类][n-gram]
    sub_docs = defaultdict(set)        # n-gram -> 子分类集合
    subcategories = defaultdict(set)   # 分类 -> 子分类集合
    for text, cat, sub in samples:
        for t in ngrams(text):
            tf[cat][t] += 1
            cat_docs[t].add(cat)
        if sub:
            subcategories[cat].add(sub)
            for t in ngrams(text):
                sub_tf[sub][t] += 1
                sub_docs[t].add(sub)

    model = {
        "token_scores": _token_scores(tf, cat_docs),
        "categories": sorted(set(cat for _, cat, _ in samples)),
        "n_samples": len(samples),
    }
    if sub_tf:
        model["sub_token_scores"] = _token_scores(sub_tf, sub_docs)
        model["subcategories"] = {c: sorted(s) for c, s in subcategories.items()}
    return model


def evaluate(model: dict, samples: list) -> dict:
    from ..classify.labeler import predict_from_model
    samples = list(_norm_samples(samples))
    total = len(samples)
    if total == 0:
        return {"total": 0, "correct": 0, "accuracy": 0.0, "by_category": {}}
    correct = 0
    by_cat = defaultdict(lambda: [0, 0])  # 分类 -> [正确, 总数]
    for text, true_cat, _sub in samples:
        pred, _, _ = predict_from_model(model, text)
        by_cat[true_cat][1] += 1
        if pred == true_cat:
            correct += 1
            by_cat[true_cat][0] += 1
    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total,
        "by_category": {k: {"correct": v[0], "total": v[1]} for k, v in sorted(by_cat.items())},
    }


def top_keywords(model: dict, top: int = 8) -> dict:
    """每个分类下最有区分度的关键词，供用户检查学习结果。"""
    ts = model.get("token_scores", {})
    by_cat = defaultdict(list)
    for token, cats in ts.items():
        for cat, score in cats.items():
            by_cat[cat].append((token, score))
    out = {}
    for cat, items in by_cat.items():
        out[cat] = [t for t, _ in sorted(items, key=lambda kv: -kv[1])[:top]]
    return out


def train(cfg, model_path, seed: int = 42) -> dict:
    samples = list(iter_history_samples(cfg))
    if not samples:
        print("没有可用的历史样本。可以先手工分类几笔，之后再次运行 learn。")
        return {}

    rng = random.Random(seed)
    rng.shuffle(samples)

    n_test = max(1, len(samples) // 5)
    test, train_s = samples[:n_test], samples[n_test:]
    model = build_model(train_s)
    if not model:
        print("训练样本不足，无法建立模型。")
        return {}

    report = evaluate(model, test)
    model["report"] = report
    main_keywords = top_keywords(model)
    model["keywords"] = main_keywords
    with open(model_path.with_name("keywords.json"), "w", encoding="utf-8") as f:
        json.dump(main_keywords, f, ensure_ascii=False, indent=2)

    model_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"训练完成：样本 {len(samples)} 条，验证准确率 {report['accuracy']:.0%} "
          f"({report['correct']}/{report['total']})")
    print("各分类验证：")
    for cat, info in report["by_category"].items():
        print(f"  {cat}: {info['correct']}/{info['total']}")
    print("学习到的关键词（可到 data/output/keywords.json 查看完整版）：")
    for cat, kws in model["keywords"].items():
        print(f"  {cat}: {' '.join(kws)}")
    return model