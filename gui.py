# -*- coding: utf-8 -*-
"""本地 Web GUI 启动器：python gui.py [--port 8765] [--no-browser] [--config config.json]"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
import webbrowser
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from jz.config import Config, ensure_dirs
from jz.ui.server import create_server


def _ensure_config(path: str) -> None:
    """config.json 不存在时从 config.example.json 复制一份，方便首次运行。"""
    p = Path(path)
    if p.exists():
        return
    example = p.with_name("config.example.json")
    if example.exists():
        shutil.copyfile(example, p)
        print(f"已从 {example.name} 生成 {p.name}（可自行修改，不会被提交）。")


def _already_running(url: str) -> bool:
    """True when a GUI server of this project already answers on the port."""
    try:
        with urllib.request.urlopen(url + "/api/state", timeout=0.8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return False
    return bool(data.get("ok"))


def main() -> None:
    parser = argparse.ArgumentParser(description="记账助手本地 Web 界面")
    parser.add_argument("--port", type=int, default=8765, help="监听端口")
    parser.add_argument("--no-browser", action="store_true",
                        help="启动后不自动打开浏览器")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    args = parser.parse_args()

    _ensure_config(args.config)
    cfg = Config.load(args.config)
    ensure_dirs(cfg)

    url = f"http://127.0.0.1:{args.port}"
    if _already_running(url):
        print(f"服务已经在运行：{url}，不会重复启动。")
        if not args.no_browser:
            webbrowser.open(url)
        return

    try:
        server = create_server(cfg, port=args.port, host="127.0.0.1",
                               config_path=args.config)
    except OSError as exc:
        print(f"无法监听端口 {args.port}：{exc}")
        print(f"请先关闭占用该端口的程序，或换一个端口：python gui.py --port {args.port + 1}")
        sys.exit(1)

    print(f"已启动： {url}")
    print("退出：点页面右上角的「退出服务」，或在这个窗口按 Ctrl+C。")
    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务…")
    finally:
        server.server_close()
    print("服务已退出。")


if __name__ == "__main__":
    main()
