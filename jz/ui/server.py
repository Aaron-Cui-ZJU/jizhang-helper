# -*- coding: utf-8 -*-
"""本地 Web GUI 的 HTTP JSON API 服务（仅依赖标准库）。

启动方式见项目根目录 gui.py。服务只监听 127.0.0.1，不打印访问日志。
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..classify.labeler import classify_bills
from ..config import Config, ensure_dirs
from ..confirm.reviewer import _account, _subcategory, append_confirmed
from ..fetch.base import fetch_all
from ..learn.trainer import train
from ..models import Bill
from ..sync.syncer import sync_config
from ..target.exporter import export_by_month
from .usage import recent_usage

MAX_BODY = 64 * 1024 * 1024
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_ILLEGAL_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _safe_filename(name) -> str:
    """Keep only the basename and strip characters illegal on Windows."""
    base = str(name or "").replace("\\", "/").split("/")[-1]
    base = _ILLEGAL_NAME_CHARS.sub("", base).strip().strip(".")
    return base


def _unique_path(directory: Path, name: str) -> Path:
    """Return a non-colliding path inside ``directory``."""
    target = directory / name
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    i = 1
    while True:
        candidate = directory / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1


def _fmt_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return ""


def _open_folder(path: Path) -> None:
    """Open a directory in the system file manager (local desktop only)."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True)
    else:
        subprocess.run(["xdg-open", str(path)], check=True)


def _load_model(app: "_App") -> dict:
    path = app.model_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _next_pending(bills: list, index: int):
    """Next not-done bill after ``index``; else the first pending before it."""
    for i in range(index + 1, len(bills)):
        if not bills[i].done:
            return i
    for i in range(0, index):
        if not bills[i].done:
            return i
    return None


def _normalize_pair(category: str, subcategory: str) -> tuple:
    """Split legacy ``分类/子分类`` values so older pipeline.json still works."""
    category = (category or "").strip()
    subcategory = (subcategory or "").strip()
    if "/" in category and not subcategory:
        category, _, subcategory = category.partition("/")
        return category.strip(), subcategory.strip()
    return category, subcategory


def _bill_dict(bill: Bill, index: int) -> dict:
    return {
        "index": index,
        "tx_time": bill.tx_time,
        "month": bill.month,
        "bill_type": bill.bill_type,
        "amount": bill.amount,
        "merchant": bill.merchant,
        "description": bill.description,
        "pay_method": bill.pay_method,
        "source": bill.source,
        "predict": bill.predict,
        "predict_sub": bill.predict_sub,
        "confidence": bill.confidence,
        "reason": bill.reason,
        "chosen": bill.chosen,
        "chosen_sub": bill.chosen_sub,
        "chosen_account": bill.chosen_account,
        "done": bill.done,
        "skipped": bill.skipped,
    }


# ---------------------------------------------------------------------------
# application state
# ---------------------------------------------------------------------------

class _App:
    def __init__(self, cfg: Config, config_path):
        self.cfg = cfg
        self.config_path = str(Path(config_path).resolve())
        self.lock = threading.RLock()
        self.bills: list[Bill] = []
        self.pipeline_exists = False
        self._load_pipeline()

    def pipeline_path(self) -> Path:
        return self.cfg.path("output_dir") / "pipeline.json"

    def model_path(self) -> Path:
        return self.cfg.path("output_dir") / "model.json"

    def _load_pipeline(self) -> None:
        path = self.pipeline_path()
        self.pipeline_exists = path.exists()
        if not self.pipeline_exists:
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.bills = [Bill.from_dict(d) for d in data]
        except (OSError, ValueError, TypeError):
            self.bills = []

    def save_pipeline(self) -> None:
        path = self.pipeline_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps([b.to_dict() for b in self.bills],
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.pipeline_exists = True

    def backup_pipeline(self):
        """Copy pipeline.json aside before a destructive reset; returns the new path."""
        path = self.pipeline_path()
        if not path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = path.with_name(f"pipeline_backup_{stamp}.json")
        try:
            shutil.copyfile(path, target)
        except OSError:
            return None
        return target

    def drop_pipeline(self) -> None:
        try:
            self.pipeline_path().unlink()
        except OSError:
            pass
        self.pipeline_exists = False

    def state_dict(self) -> dict:
        with self.lock:
            bills = list(self.bills)
            pipeline_exists = self.pipeline_exists
        cfg = self.cfg
        months = sorted({b.month for b in bills if b.month})

        inbox_files = 0
        try:
            inbox_files = sum(1 for p in cfg.path("inbox_dir").iterdir()
                              if p.is_file())
        except OSError:
            pass

        out_dir = cfg.path("output_dir")
        exports = []
        try:
            files = sorted(out_dir.glob("suishouji_*.xls")) + sorted(out_dir.glob("ezbookkeeping_*.csv"))
            for path in files:
                m = re.match(r"(?:suishouji|ezbookkeeping)_(\d{4})(\d{2})", path.stem)
                exports.append({
                    "name": path.name,
                    "month": f"{m.group(1)}-{m.group(2)}" if m else "",
                    "mtime": _fmt_mtime(path),
                })
        except OSError:
            exports = []

        return {
            "pipeline_exists": pipeline_exists,
            "total": len(bills),
            "pending": sum(1 for b in bills if not b.done),
            "done": sum(1 for b in bills if b.done and not b.skipped),
            "skipped": sum(1 for b in bills if b.skipped),
            "months": months,
            "inbox_files": inbox_files,
            "exports": exports,
            "categories": list(cfg.get("categories") or []),
            "subcategory_map": cfg.get("subcategory_map") or {},
            "account_map": cfg.get("account_map") or {},
            "default_account": cfg.get("default_account", ""),
            "config_path": self.config_path,
            "output_dir": str(out_dir),
        }


# ---------------------------------------------------------------------------
# request handler
# ---------------------------------------------------------------------------

class _Handler(BaseHTTPRequestHandler):
    server_version = "jz-gui/1.0"
    protocol_version = "HTTP/1.1"

    # -- infrastructure ---------------------------------------------------
    @property
    def app(self) -> _App:
        return self.server.app

    def log_message(self, fmt, *args):  # noqa: D401 - keep the console silent
        pass

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            self.close_connection = True
            return None, "请求体过大（上限 64 MB）"
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw:
            return {}, None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            return None, f"请求体不是合法 JSON：{exc}"
        if not isinstance(data, dict):
            return None, "请求体必须是 JSON 对象"
        return data, None

    # -- GET --------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/state":
                self._send_json({"ok": True, "state": self.app.state_dict()})
            elif path == "/api/bills":
                self._api_bills(parse_qs(parsed.query))
            elif path == "/api/usage":
                with self.app.lock:
                    usage = recent_usage(self.app.cfg, self.app.bills)
                self._send_json({"ok": True, "items": usage})
            else:
                self._serve_static(path)
        except Exception as exc:  # never crash the handler
            self._send_json({"ok": False, "error": str(exc)})

    def _api_bills(self, query):
        status = (query.get("status") or ["pending"])[0]
        with self.app.lock:
            bills = list(self.app.bills)
        if status != "all":
            visible = [(i, b) for i, b in enumerate(bills) if not b.done]
        else:
            visible = list(enumerate(bills))
        self._send_json({
            "ok": True,
            "bills": [_bill_dict(b, i) for i, b in visible],
            "total": len(bills),
            "pending": sum(1 for b in bills if not b.done),
            "months": sorted({b.month for b in bills if b.month}),
        })

    def _serve_static(self, path: str):
        rel = path.lstrip("/")
        if not rel or rel.endswith("/"):
            rel = (rel + "index.html").lstrip("/")
        target = (_STATIC_DIR / rel).resolve()
        try:
            target.relative_to(_STATIC_DIR)
        except ValueError:
            self._send_bytes(b"404 Not Found", "text/plain; charset=utf-8", 404)
            return
        if not target.is_file():
            self._send_bytes(b"404 Not Found", "text/plain; charset=utf-8", 404)
            return
        content_type = _MIME_TYPES.get(target.suffix.lower(),
                                       "application/octet-stream")
        self._send_bytes(target.read_bytes(), content_type)

    # -- POST -------------------------------------------------------------
    def do_POST(self):
        path = urlparse(self.path).path
        data, error = self._read_json()
        if error:
            self._send_json({"ok": False, "error": error})
            return
        try:
            if path == "/api/import":
                self._api_import(data)
            elif path == "/api/run":
                self._api_run(data)
            elif path == "/api/confirm":
                self._api_confirm(data)
            elif path == "/api/skip":
                self._api_skip(data)
            elif path == "/api/undo":
                self._api_undo(data)
            elif path == "/api/accept_rest":
                self._api_accept_rest(data)
            elif path == "/api/open_output":
                self._api_open_output()
            elif path == "/api/clear_pending":
                self._api_clear_pending()
            elif path == "/api/shutdown":
                self._api_shutdown()
            else:
                self._send_json({"ok": False, "error": "未知接口"}, 404)
        except Exception as exc:  # never crash the handler
            self._send_json({"ok": False, "error": str(exc),
                             "state": self.app.state_dict()})

    def _api_import(self, data: dict):
        app = self.app
        files = data.get("files") or []
        if not isinstance(files, list):
            self._send_json({"ok": False, "error": "files 必须是列表"})
            return
        inbox = app.cfg.path("inbox_dir")
        inbox.mkdir(parents=True, exist_ok=True)
        saved = []
        with app.lock:
            for item in files:
                if not isinstance(item, dict):
                    self._send_json({"ok": False, "error": "文件项格式错误"})
                    return
                name = _safe_filename(item.get("name"))
                if not name:
                    self._send_json({"ok": False, "error": "文件名不能为空"})
                    return
                try:
                    raw = base64.b64decode(item.get("data_base64") or "")
                except Exception:
                    self._send_json({"ok": False,
                                     "error": f"{name}: base64 解码失败"})
                    return
                target = _unique_path(inbox, name)
                target.write_bytes(raw)
                saved.append(target.name)
        log = f"已保存 {len(saved)} 个文件到收件箱。"
        self._send_json({"ok": True, "saved": saved, "log": log,
                         "state": app.state_dict()})

    def _classify(self, app: _App) -> None:
        if not app.bills:
            print("还没有处理结果。请先运行 fetch。")
            return
        classify_bills(app.bills, _load_model(app),
                       app.cfg.get("manual_rules") or {},
                       app.cfg.get("subcategory_map"))
        n = sum(1 for b in app.bills if b.predict)
        print(f"已对 {len(app.bills)} 笔生成建议，其中 {n} 笔有分类建议。")

    def _api_run(self, data: dict):
        app = self.app
        command = str(data.get("command") or "")
        allowed = {"fetch", "learn", "classify", "export", "sync",
                   "sync_dry", "all"}
        if command not in allowed:
            self._send_json({"ok": False, "error": f"不支持的命令：{command}"})
            return
        raw_months = data.get("months")
        months = []
        if isinstance(raw_months, list):
            months = [str(m).strip() for m in raw_months if str(m).strip()]

        with app.lock:
            buf = io.StringIO()
            exports = []
            try:
                with contextlib.redirect_stdout(buf):
                    if command in ("fetch", "all"):
                        app.cfg.raw["month"] = months or None
                    if command in ("fetch", "all"):
                        fetched = fetch_all(app.cfg)
                        if fetched:
                            app.bills = fetched
                            app.save_pipeline()
                    if command in ("learn", "all"):
                        train(app.cfg, app.model_path())
                    if command in ("classify", "all"):
                        self._classify(app)
                    if command == "export":
                        target = app.bills
                        if months:
                            target = [b for b in target if b.month in months]
                        written = export_by_month(app.cfg, target)
                        exports = [{"name": p.name, "path": str(p), "count": n}
                                   for p, n in written]
                    if command in ("sync", "sync_dry"):
                        sync_config(app.cfg, app.config_path,
                                    dry_run=(command == "sync_dry"))
                        if command == "sync":
                            app.cfg = Config.load(app.config_path)
                            ensure_dirs(app.cfg)
                    app.save_pipeline()
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc),
                                 "log": buf.getvalue(),
                                 "state": app.state_dict()})
                return
            payload = {"ok": True, "log": buf.getvalue(),
                       "state": app.state_dict(), "exports": exports}
        self._send_json(payload)

    def _api_confirm(self, data: dict):
        app = self.app
        try:
            index = int(data.get("index"))
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "index 无效"})
            return
        category = str(data.get("category") or "").strip()
        subcategory = str(data.get("subcategory") or "").strip()
        category, subcategory = _normalize_pair(category, subcategory)
        account = data.get("account")

        with app.lock:
            bills = app.bills
            if not (0 <= index < len(bills)):
                self._send_json({"ok": False, "error": "index 超出范围"})
                return
            categories = app.cfg.get("categories") or []
            if category not in categories:
                self._send_json({"ok": False, "error": f"未知分类：{category}"})
                return
            sub_map = app.cfg.get("subcategory_map") or {}
            if subcategory and subcategory not in (sub_map.get(category) or []):
                self._send_json({
                    "ok": False,
                    "error": f"「{subcategory}」不是「{category}」的子分类",
                })
                return
            bill = bills[index]
            bill.chosen = category
            bill.chosen_sub = subcategory or _subcategory(app.cfg, category)
            bill.chosen_account = (str(account) if account
                                   else _account(app.cfg, bill))
            bill.done = True
            bill.skipped = False
            with contextlib.redirect_stdout(io.StringIO()):
                append_confirmed(app.cfg, [bill])
            app.save_pipeline()
            payload = {
                "ok": True,
                "state": app.state_dict(),
                "next_index": _next_pending(bills, index),
                "usage": recent_usage(app.cfg, bills),
            }
        self._send_json(payload)

    def _api_skip(self, data: dict):
        app = self.app
        try:
            index = int(data.get("index"))
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "index 无效"})
            return
        with app.lock:
            bills = app.bills
            if not (0 <= index < len(bills)):
                self._send_json({"ok": False, "error": "index 超出范围"})
                return
            bills[index].skipped = True
            bills[index].done = True
            app.save_pipeline()
            payload = {
                "ok": True,
                "state": app.state_dict(),
                "next_index": _next_pending(bills, index),
                "usage": recent_usage(app.cfg, bills),
            }
        self._send_json(payload)

    def _api_undo(self, data: dict):
        app = self.app
        try:
            index = int(data.get("index"))
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "index 无效"})
            return
        with app.lock:
            bills = app.bills
            target = None
            start = min(index, len(bills)) - 1
            for i in range(start, -1, -1):
                if bills[i].done or bills[i].skipped:
                    target = i
                    break
            if target is None:
                self._send_json({"ok": False, "error": "已经是第一笔"})
                return
            bill = bills[target]
            bill.chosen = ""
            bill.chosen_sub = ""
            bill.chosen_account = ""
            bill.done = False
            bill.skipped = False
            app.save_pipeline()
            payload = {
                "ok": True,
                "state": app.state_dict(),
                "index": target,
                "usage": recent_usage(app.cfg, bills),
            }
        self._send_json(payload)

    def _api_accept_rest(self, data: dict):
        app = self.app
        with app.lock:
            accepted = []
            categories = app.cfg.get("categories") or []
            for bill in app.bills:
                if bill.done or not bill.predict:
                    continue
                category, subcategory = _normalize_pair(bill.predict, bill.predict_sub)
                if category not in categories:
                    continue
                subs = (app.cfg.get("subcategory_map") or {}).get(category) or []
                bill.chosen = category
                bill.chosen_sub = (subcategory if subcategory in subs
                                   else _subcategory(app.cfg, category))
                bill.chosen_account = _account(app.cfg, bill)
                bill.done = True
                accepted.append(bill)
            buf = io.StringIO()
            if accepted:
                with contextlib.redirect_stdout(buf):
                    append_confirmed(app.cfg, accepted)
                app.save_pipeline()
            log = buf.getvalue() + f"已接受 {len(accepted)} 笔建议分类。"
            payload = {
                "ok": True,
                "log": log,
                "state": app.state_dict(),
                "usage": recent_usage(app.cfg, app.bills),
            }
        self._send_json(payload)

    def _api_open_output(self):
        app = self.app
        out_dir = app.cfg.path("output_dir")
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            _open_folder(out_dir)
        except OSError as exc:
            self._send_json({"ok": False, "error": f"无法打开文件夹：{exc}"})
            return
        self._send_json({"ok": True, "path": str(out_dir),
                         "log": f"已打开文件夹：{out_dir}"})

    def _api_clear_pending(self):
        app = self.app
        with app.lock:
            removed = [b for b in app.bills if not b.done]
            if not removed:
                self._send_json({"ok": True, "log": "没有待确认的账单。",
                                 "state": app.state_dict()})
                return
            backup = app.backup_pipeline()
            app.bills = [b for b in app.bills if b.done]
            if app.bills:
                app.save_pipeline()
            else:
                app.drop_pipeline()
            log = f"已清空 {len(removed)} 笔待确认，保留已确认 {len(app.bills)} 笔。"
            if backup:
                log += f"原记录已备份为 {backup.name}。"
            payload = {"ok": True, "log": log, "state": app.state_dict()}
        self._send_json(payload)

    def _api_shutdown(self):
        self._send_json({"ok": True, "log": "服务已退出，可以关闭页面。"})
        threading.Thread(target=self.server.shutdown, daemon=True).start()


# ---------------------------------------------------------------------------
# factory
# ---------------------------------------------------------------------------

class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(cfg: Config, port: int = 8765, host: str = "127.0.0.1",
                  config_path="config.json") -> ThreadingHTTPServer:
    """Create (but do not start) the local API server."""
    app = _App(cfg, config_path)
    server = _Server((host, port), _Handler)
    server.app = app
    return server
