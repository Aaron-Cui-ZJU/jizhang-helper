# -*- coding: utf-8 -*-
"""给账单打上建议分类：手工规则优先，其次学习模型。"""
from __future__ import annotations

from ..util.text import clean, ngrams


def predict_from_model(model: dict, text: str):
    """返回 (预测分类, 置信度, 命中关键词列表)。"""
    if not model:
        return "", 0.0, []
    cats = model.get("categories", [])
    ts = model.get("token_scores", {})
    if not cats or not ts:
        return "", 0.0, []

    scores = {c: 0.0 for c in cats}
    hit_tokens = []
    for token in ngrams(text):
        entry = ts.get(token)
        if not entry:
            continue
        hit_tokens.append(token)
        for cat, s in entry.items():
            scores[cat] += s
    if not scores or max(scores.values()) <= 0:
        return "", 0.0, []
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top, second = ranked[0], (ranked[1] if len(ranked) > 1 else ("", 0.0))
    conf = (top[1] - second[1]) / (top[1] + 1e-9) if top[1] > 0 else 0.0
    conf = min(conf, 0.999)

    scores_by_token = {t: max(entry.values()) for t in set(hit_tokens)
                       if (entry := ts.get(t))}
    kws = sorted(scores_by_token, key=scores_by_token.get, reverse=True)[:3]
    return top[0], conf, kws


def predict_sub_from_model(model: dict, text: str, category: str,
                           subcategory_map: dict = None) -> str:
    """在父分类的候选子分类里，用子分类模型挑一个最匹配的，没有则返回空串。"""
    if not model or not category:
        return ""
    sub_ts = model.get("sub_token_scores")
    if not sub_ts:
        return ""
    subs = (subcategory_map or {}).get(category)
    if not subs:
        subs = (model.get("subcategories") or {}).get(category)
    if not subs:
        return ""
    scores = {s: 0.0 for s in subs}
    for token in ngrams(text):
        entry = sub_ts.get(token)
        if not entry:
            continue
        for s, val in entry.items():
            if s in scores:
                scores[s] += val
    best = max(scores.items(), key=lambda kv: kv[1])
    return best[0] if best[1] > 0 else ""


def classify_bills(bills: list, model: dict, manual_rules: dict,
                   subcategory_map: dict = None):
    """为每笔账单填充 predict / predict_sub / confidence / reason。

    manual_rules 的目标可以是「分类名」，也可以是「子分类名」：
    - 子分类名会反查出所属父分类（predict），同时把子分类记进 predict_sub，
      确认环节默认就使用它
    - subcategory_map 需为 {分类: [子分类, ...]} 结构

    规则没给出子分类时，再用学习到的子分类模型在父分类范围内预测一个。
    """
    sub_to_cat = {}
    for cat, subs in (subcategory_map or {}).items():
        for s in subs:
            sub_to_cat.setdefault(s, cat)

    rules = manual_rules or {}
    for b in bills:
        text = clean(b.merchant, b.description)
        # 1. 手工规则优先
        pred, pred_sub, conf, kws = "", "", 0.0, []
        for kw, target in rules.items():
            if kw in text:
                pred, conf, kws = target, 0.99, [kw]
                if "/" in target:
                    cat, _, sub = target.partition("/")
                    cat, sub = cat.strip(), sub.strip()
                    if sub in (subcategory_map or {}).get(cat, []):
                        pred, pred_sub = cat, sub
                    else:
                        pred = cat
                elif target in sub_to_cat:
                    pred = sub_to_cat[target]
                    pred_sub = target
                break
        # 2. 学习模型（父分类）
        if not pred and model:
            pred, conf, kws = predict_from_model(model, text)
        # 3. 子分类预测（规则/模型还没给出子分类时）
        if pred and not pred_sub and model:
            pred_sub = predict_sub_from_model(model, text, pred, subcategory_map)
        if pred:
            b.predict = pred
            b.predict_sub = pred_sub
            b.confidence = conf
            b.reason = " ".join(kws)
        else:
            b.predict = ""
            b.predict_sub = ""
            b.confidence = 0.0
            b.reason = ""
    return bills