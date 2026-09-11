# -*- coding: utf-8 -*-
"""记账项目入口：python run.py [fetch|learn|classify|review|all] [--month 2025-01]"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from jz.config import Config, ensure_dirs
from jz.fetch.base import fetch_all
from jz.learn.trainer import train
from jz.classify.labeler import classify_bills
from jz.confirm.reviewer import review
from jz.target.xls_export import export_by_month
from jz.sync.syncer import sync_config


def _pipe_path(cfg):
    return cfg.path("output_dir") / "pipeline.json"


def _model_path(cfg):
    return cfg.path("output_dir") / "model.json"


def _save_pipeline(cfg, bills):
    _pipe_path(cfg).write_text(
        json.dumps([b.to_dict() for b in bills], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _load_pipeline(cfg):
    p = _pipe_path(cfg)
    if not p.exists():
        print("还没有处理结果。请先运行 python run.py fetch")
        return []
    from jz.models import Bill
    data = json.loads(p.read_text(encoding="utf-8"))
    return [Bill.from_dict(d) for d in data]


def _load_model(cfg):
    p = _model_path(cfg)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def cmd_fetch(cfg, args):
    if args.month:
        cfg.raw["month"] = args.month
    bills = fetch_all(cfg)
    if bills:
        _save_pipeline(cfg, bills)
    return bills


def cmd_learn(cfg, args):
    train(cfg, _model_path(cfg))


def cmd_classify(cfg, args):
    bills = _load_pipeline(cfg)
    if not bills:
        return
    model = _load_model(cfg)
    rules = cfg.get("manual_rules") or {}
    classify_bills(bills, model, rules, cfg.get("subcategory_map"))
    _save_pipeline(cfg, bills)
    n = sum(1 for b in bills if b.predict)
    print(f"已对 {len(bills)} 笔生成建议，其中 {n} 笔有分类建议。")


def cmd_review(cfg, args):
    bills = _load_pipeline(cfg)
    if not bills:
        return
    bills = review(cfg, bills)
    _save_pipeline(cfg, bills)
    written = export_by_month(cfg, bills)
    for path, n in written:
        print(f"导出 {path.name}：{n} 笔")
    if not written:
        print("还没有确认任何账单，未生成导出文件。")


def cmd_all(cfg, args):
    if args.month:
        cfg.raw["month"] = args.month
    bills = fetch_all(cfg)
    if not bills:
        return
    _save_pipeline(cfg, bills)
    cmd_learn(cfg, args)
    cmd_classify(cfg, args)
    cmd_review(cfg, args)


def cmd_sync(cfg, args):
    sync_config(cfg, args.config, dry_run=args.dry_run)


def _ensure_config(path: str) -> None:
    """config.json 不存在时从 config.example.json 复制一份，方便首次运行。"""
    p = Path(path)
    if p.exists():
        return
    example = p.with_name("config.example.json")
    if example.exists():
        shutil.copyfile(example, p)
        print(f"已从 {example.name} 生成 {p.name}（可自行修改，不会被提交）。")


def main():
    parser = argparse.ArgumentParser(description="支付宝/微信账单自动解析并记账到随手记")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("fetch", "learn", "classify", "review"):
        sp = sub.add_parser(name)
        sp.add_argument("--month", action="append",
                        help="只处理指定月份，可重复或用逗号分隔："
                             "--month 2025-01 --month 2025-02 或 --month 2025-01,2025-02")
    sp = sub.add_parser("all")
    sp.add_argument("--month", action="append",
                    help="只处理指定月份，可重复或用逗号分隔："
                         "--month 2025-01 --month 2025-02 或 --month 2025-01,2025-02")
    sp = sub.add_parser("sync", help="从随手记导出的账本同步真实分类到 config.json")
    sp.add_argument("--dry-run", action="store_true", help="只预览变更，不写回 config.json")

    args = parser.parse_args()
    _ensure_config(args.config)
    cfg = Config.load(args.config)
    ensure_dirs(cfg)

    if args.command == "fetch":
        cmd_fetch(cfg, args)
    elif args.command == "learn":
        cmd_learn(cfg, args)
    elif args.command == "classify":
        cmd_classify(cfg, args)
    elif args.command == "review":
        cmd_review(cfg, args)
    elif args.command == "all":
        cmd_all(cfg, args)
    elif args.command == "sync":
        cmd_sync(cfg, args)


if __name__ == "__main__":
    main()