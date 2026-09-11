# -*- coding: utf-8 -*-
"""人工确认环节：逐笔核对建议分类，把确认结果累计为新训练样本。"""
from __future__ import annotations

import csv

from ..util.text import clean, fmt_amount, month_of


def _subcategory(cfg, category: str) -> str:
    """该分类的默认子分类（subcategory_map 里列表的第一个）。"""
    m = cfg.get("subcategory_map", {}) or {}
    subs = m.get(category) or []
    return subs[0] if subs else ""


def _choose_subcategory(cfg, category: str, default: str) -> str:
    """返回该分类实际使用的子分类。候选多于一小时询问用户，回车用默认值。

    输入不在候选里会要求重新输入。"""
    candidates = (cfg.get("subcategory_map", {}) or {}).get(category) or []
    if len(candidates) <= 1:
        return default
    prompt = (f"  子分类：回车={default or candidates[0]}，或输入之一（"
              f"{'、'.join(candidates)}）\n> ")
    while True:
        try:
            ans = input(prompt).strip()
        except EOFError:
            return default or candidates[0]
        if not ans:
            return default or candidates[0]
        if ans in candidates:
            return ans
        print(f"「{ans}」不是「{category}」的子分类，请重新输入（可选：{'、'.join(candidates)}）。")


def _parse_category_input(cfg, text: str) -> tuple:
    """解析用户输入，支持「分类」、「分类/子分类」或「子分类」格式。
    返回 (category, subcategory) 元组，若格式不合法返回 (None, None)。
    - 直接输入分类名：如「食品酒水」
    - 输入分类/子分类：如「食品酒水/早午晚餐」
    - 直接输入子分类名：如「早午晚餐」，自动识别父分类"""
    categories = cfg.get("categories", []) or []
    subcategory_map = cfg.get("subcategory_map", {}) or {}
    
    # 处理空输入
    if not text:
        return None, None
    
    # 检查是否包含「/」分隔符
    if "/" in text:
        parts = text.split("/", 1)
        category = parts[0].strip()
        subcategory = parts[1].strip()
        
        # 验证分类是否存在
        if category not in categories:
            return None, None
        
        # 验证子分类是否属于该分类
        valid_subs = subcategory_map.get(category, [])
        if subcategory not in valid_subs:
            print(f"警告：子分类「{subcategory}」不属于分类「{category}」，"
                  f"可用子分类：{'、'.join(valid_subs)}")
            return None, None
        
        return category, subcategory
    else:
        # 没有「/」，可能是分类名或子分类名
        text = text.strip()
        
        # 先检查是否是有效分类
        if text in categories:
            return text, None
        
        # 检查是否是有效子分类（直接输入子分类名，自动找父分类）
        for category, subs in subcategory_map.items():
            if text in subs:
                return category, text
        
        # 既不是分类也不是子分类
        return None, None


def _account(cfg, bill) -> str:
    m = cfg.get("account_map", {}) or {}
    return m.get(bill.pay_method, cfg.get("default_account", "现金"))


def append_confirmed(cfg, bills: list):
    """把确认结果追加到 data/history/confirmed.csv 作为日后训练样本。

    记录父分类（chosen）和子分类（chosen_sub），供模型同时学习两者。
    """
    path = cfg.path("history_dir") / "confirmed.csv"
    header = ["日期", "类型", "金额", "商家", "说明", "chosen", "chosen_sub", "来源"]

    # 读取已有内容，按列名统一到新表头（兼容旧文件缺少 chosen_sub 列）
    old = list(csv.reader(_read_lines(path))) if path.exists() else []
    old_header = old[0] if old else None
    data = []
    if old_header:
        for r in old[1:]:
            if not r:
                continue
            rec = dict(zip(old_header, r))
            data.append([rec.get(h, "") for h in header])

    existing = {tuple(r) for r in data}
    new = []
    for b in bills:
        if b.skipped or not b.chosen:
            continue
        rec = [
            b.tx_time[:10], b.bill_type, fmt_amount(b.amount),
            b.merchant, b.description, b.chosen, b.chosen_sub, b.source,
        ]
        if tuple(rec) in existing:
            continue
        new.append(rec)
    if not new:
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(data)
        writer.writerows(new)
    print(f"已把 {len(new)} 笔确认结果累计进 {path.name}")


def _read_lines(p):
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    return []


def _bill_prompt(b, i: int, total: int) -> str:
    t = b.tx_time[5:10] if len(b.tx_time) >= 10 else b.tx_time
    shown = clean(b.merchant, b.description)
    prompt = (f"[{i}/{total}] {t} {b.bill_type} ¥{fmt_amount(b.amount)} "
              f"{shown}  [{b.pay_method}] ")
    if b.predict:
        prompt += f"→ {b.predict} ({b.confidence:.0%})"
        if b.reason:
            prompt += f" [{b.reason}]"
    else:
        prompt += "→ (未匹配，请手动指定)"
    return prompt + "\n> "


def _accept_suggestion(cfg, b) -> bool:
    """接受建议分类；没有建议返回 False。"""
    b.chosen = b.predict
    if not b.chosen:
        return False
    default_sub = b.predict_sub or _subcategory(cfg, b.chosen)
    b.chosen_sub = _choose_subcategory(cfg, b.chosen, default_sub)
    b.chosen_account = _account(cfg, b)
    b.done = True
    return True


def review(cfg, bills: list) -> list:
    """交互式逐笔确认分类。返回更新后的账单列表。"""
    categories = cfg.get("categories", []) or []
    pending = [b for b in bills if not b.done]

    if not pending:
        print("没有需要确认的账单。")
        return bills

    print("=" * 70)
    print("逐笔确认分类。操作：")
    print("  [回车]       接受建议分类")
    print(f"  [分类名]     手动指定分类（可选之一: {'、'.join(categories)}）")
    print("  [分类/子分类] 直接指定分类和子分类（如「食品酒水/早午晚餐」）")
    print("  [子分类名]   直接输入子分类名（如「早午晚餐」）")
    print("  [u]          撤销上一笔，重新填写")
    print("  [a]          接受剩余所有建议分类（子分类自动取默认）")
    print("  [s]          跳过这笔")
    print("  [q]          退出（已确认的部分会保存）")
    print("  输入的分类/子分类必须是已知的，否则会要求重新输入")
    print("=" * 70)

    accept_rest = False
    i = 0
    while i < len(pending):
        b = pending[i]

        if accept_rest:
            _accept_suggestion(cfg, b)   # 没有建议的保持未确认，下次再问
            i += 1
            continue

        try:
            ans = input(_bill_prompt(b, i + 1, len(pending))).strip()
        except EOFError:
            print("收到文件结束信号，保存已确认部分后退出。")
            break

        if ans == "q":
            break
        if ans == "s":
            b.skipped = True
            b.done = True
            i += 1
            continue
        if ans == "a":
            accept_rest = True
            continue
        if ans == "u":
            if i == 0:
                print("已经是第一笔，无法撤销。")
                continue
            i -= 1
            prev = pending[i]
            prev.chosen = ""
            prev.chosen_sub = ""
            prev.chosen_account = ""
            prev.done = False
            prev.skipped = False
            print("已撤销上一笔，请重新填写。")
            continue

        if not ans:
            if _accept_suggestion(cfg, b):
                i += 1
            else:
                print("这笔没有建议分类，请输入分类名或「分类/子分类」。")
            continue

        category, subcategory = _parse_category_input(cfg, ans)
        if not category:
            print(f"「{ans}」不是已知的分类/子分类，请重新输入。"
                  f"可用分类：{'、'.join(categories)}")
            continue
        b.chosen = category
        if subcategory:
            b.chosen_sub = subcategory
        else:
            default_sub = b.predict_sub or _subcategory(cfg, b.chosen)
            b.chosen_sub = _choose_subcategory(cfg, b.chosen, default_sub)
        b.chosen_account = _account(cfg, b)
        b.done = True
        i += 1

    append_confirmed(cfg, bills)

    done = [b for b in bills if b.done and not b.skipped]
    print("-" * 70)
    print(f"本轮确认 {len(done)} 笔。")
    from collections import Counter
    dist = Counter(b.chosen for b in done)
    for cat, n in sorted(dist.items()):
        print(f"  {cat}: {n}")
    return bills