"""本机朋友圈队列 Web 面板与定时执行器。运行：python -m moments_panel.server。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .formats import parse_import, normalize_post
from .store import Store

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
POST_SCRIPT = PROJECT_ROOT / ("post_moments_linux.py" if sys.platform == "linux" else "post_moments.py")


def wechat_is_running():
    if sys.platform == "linux":
        # Linux 微信的进程名是 wechat；只用标准库读 /proc，不依赖 psutil。
        for comm in Path("/proc").glob("[0-9]*/comm"):
            try:
                if comm.read_text(encoding="utf-8").strip() == "wechat":
                    return True
            except OSError:
                continue
        return False
    try:
        import psutil
        return any(p.info["name"] == "Weixin.exe" for p in psutil.process_iter(["name"]))
    except Exception:
        return False


class Panel:
    def __init__(self):
        self.store = Store(DATA / "queue.sqlite3")
        self.token = secrets.token_urlsafe(32)
        self.scheduler_enabled = False
        self.lock = threading.Lock()
        self.stop_event = threading.Event()

    def set_scheduler(self, enabled: bool):
        with self.lock:
            self.scheduler_enabled = enabled
        return enabled

    def state(self):
        posts = self.store.list_posts()
        counts = {name: sum(post["status"] == name for post in posts)
                  for name in ("immediate", "queued", "draft", "paused", "running", "posted", "needs_review")}
        wechat_running = wechat_is_running()
        with self.lock:
            enabled = self.scheduler_enabled
        return {"posts": posts, "counts": counts, "scheduler_enabled": enabled,
                "wechat_running": wechat_running, "server_time": time.time(),
                "events": self.store.events()}

    def worker(self):
        while not self.stop_event.wait(1):
            try:
                item = self.store.claim_immediate()
                if item is None:
                    with self.lock:
                        enabled = self.scheduler_enabled
                    if not enabled:
                        continue
                    item = self.store.claim_due()
                if item is None or item == "expired":
                    continue
                self.send(item)
            except Exception as exc:
                print(f"[scheduler] {type(exc).__name__}: {exc}", flush=True)

    def send(self, item):
        """子进程独占微信 UI；失败不自动重试，以免重复发表。"""
        post_id = item["id"]
        try:
            job_dir = DATA / "jobs"
            job_dir.mkdir(parents=True, exist_ok=True)
            text_file = job_dir / f"{post_id}.txt"
            text_file.write_text(item["body"], encoding="utf-8")
            command = [sys.executable, str(POST_SCRIPT), "--text-file", str(text_file),
                       "--media", *item["media"], "--visibility", item["visibility"],
                       "--require-empty-editor", "--publish"]
            for target in item["targets"]:
                command.extend(("--target", f"{target['type']}:{target['name']}"))
            child_env = os.environ.copy()
            child_env["PYTHONIOENCODING"] = "utf-8"
            completed = subprocess.run(command, cwd=PROJECT_ROOT, capture_output=True,
                                       text=True, encoding="utf-8", errors="replace", timeout=180,
                                       env=child_env)
            lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
            result = json.loads(lines[-1]) if completed.returncode == 0 and lines else {}
            success = (completed.returncode == 0 and result.get("published") is True
                       and result.get("text_matches") is True
                       and result.get("image_count_matches") is True
                       and result.get("visibility_matches") is True)
            error_lines = [line.strip() for line in completed.stderr.splitlines() if line.strip()]
            detail = (error_lines[-1] if error_lines else completed.stdout.strip()) or "未收到明确发表结果"
        except subprocess.TimeoutExpired:
            success, detail = False, "微信发布脚本超时；结果不确定，请先核对朋友圈"
        except Exception as exc:
            success, detail = False, f"发布脚本异常：{type(exc).__name__}: {exc}"
        self.store.finish(post_id, success, detail)
        print(f"[scheduler] {post_id}: {'published' if success else 'needs_review'}", flush=True)


def make_handler(panel: Panel, port: int):
    origin = f"http://127.0.0.1:{port}"
    local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {origin, f"http://localhost:{port}"}
    remote_origin = os.environ.get("MOMENTS_TAILSCALE_ORIGIN", "").rstrip("/")
    if remote_origin:
        parsed = urlsplit(remote_origin)
        if (parsed.scheme != "https" or not parsed.hostname
                or not parsed.hostname.endswith(".ts.net")
                or parsed.path or parsed.query or parsed.fragment):
            raise ValueError("MOMENTS_TAILSCALE_ORIGIN 必须是 Tailscale 的 HTTPS 设备域名")
        local_hosts.add(parsed.netloc.lower())
        allowed_origins.add(remote_origin)

    class Handler(BaseHTTPRequestHandler):
        server_version = "MomentsPanel/1.0"

        def log_message(self, fmt, *args):
            if not self.path.startswith("/api/state"):
                print("[web] " + fmt % args, flush=True)

        def _headers(self, status, content_type, size):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()

        def send_bytes(self, data: bytes, content_type: str, status=200):
            self._headers(status, content_type, len(data))
            self.wfile.write(data)

        def send_json(self, payload, status=200):
            self.send_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8", status)

        def authorized(self):
            host = self.headers.get("Host", "")
            if host.lower() not in local_hosts:
                self.send_json({"error": "仅允许本机访问"}, 403)
                return False
            request_origin = self.headers.get("Origin")
            if request_origin and request_origin not in allowed_origins:
                self.send_json({"error": "请求来源不符"}, 403)
                return False
            if self.headers.get("X-Panel-Token") != panel.token:
                self.send_json({"error": "面板令牌无效，请刷新页面"}, 403)
                return False
            return True

        def read_json(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 2_200_000:
                raise ValueError("请求内容为空或超过 2.2 MB")
            body = self.rfile.read(length)
            result = json.loads(body.decode("utf-8"))
            if not isinstance(result, dict):
                raise ValueError("请求内容必须是对象")
            return result

        def _handle(self, operation):
            try:
                operation()
            except KeyError as exc:
                self.send_json({"error": str(exc)}, 404)
            except (ValueError, json.JSONDecodeError) as exc:
                self.send_json({"error": str(exc)}, 400)
            except Exception as exc:
                print(f"[web] {type(exc).__name__}: {exc}", flush=True)
                self.send_json({"error": "服务器处理失败，请查看启动窗口日志"}, 500)

        def do_GET(self):
            if self.headers.get("Host", "").lower() not in local_hosts:
                self.send_json({"error": "仅允许本机访问"}, 403)
                return
            path = urlsplit(self.path).path
            if path == "/":
                template = (STATIC / "index.html").read_text(encoding="utf-8")
                self.send_bytes(template.replace("__PANEL_TOKEN__", panel.token).encode("utf-8"),
                                "text/html; charset=utf-8")
            elif path == "/app.css":
                self.send_bytes((STATIC / "app.css").read_bytes(), "text/css; charset=utf-8")
            elif path == "/app.js":
                self.send_bytes((STATIC / "app.js").read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/example-import.json":
                self.send_bytes((ROOT / "example-import.json").read_bytes(),
                                "application/json; charset=utf-8")
            elif path == "/api/state":
                if self.authorized():
                    self._handle(lambda: self.send_json(panel.state()))
            elif path == "/api/export":
                if self.authorized():
                    posts = panel.store.list_posts()
                    body = {"version": 1, "posts": [{"title": x["title"], "text": x["body"],
                            "media": x["media"], "scheduled_at": x["scheduled_at"],
                            "visibility": x["visibility"], "targets": x["targets"]} for x in posts]}
                    self.send_json(body)
            elif re.fullmatch(r"/api/media/[a-f0-9]{32}/[0-8]", path):
                query = parse_qs(urlsplit(self.path).query)
                if query.get("t") != [panel.token]:
                    self.send_json({"error": "图片令牌无效"}, 403)
                    return
                _, _, _, post_id, index = path.split("/")
                item = panel.store.get(post_id)
                if item is None or int(index) >= len(item["media"]):
                    self.send_json({"error": "图片不存在"}, 404)
                    return
                media = Path(item["media"][int(index)])
                if not media.is_file() or media.stat().st_size > 30_000_000:
                    self.send_json({"error": "图片不可读取或超过 30 MB"}, 404)
                    return
                self.send_bytes(media.read_bytes(), mimetypes.guess_type(media.name)[0] or "application/octet-stream")
            else:
                self.send_json({"error": "地址不存在"}, 404)

        def do_POST(self):
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            def handle():
                data = self.read_json()
                if path == "/api/preview-import":
                    posts = parse_import(str(data.get("filename") or ""), str(data.get("content") or ""))
                    self.send_json({"posts": posts})
                elif path == "/api/import":
                    filename = str(data.get("filename") or "")
                    posts = parse_import(filename, str(data.get("content") or ""))
                    self.send_json(panel.store.add_many(posts, filename))
                elif path == "/api/posts":
                    post = normalize_post(data)
                    self.send_json(panel.store.add_many([post], "手动创建"), 201)
                elif path == "/api/posts/bulk-remove":
                    self.send_json(panel.store.remove_many(data.get("ids")))
                elif path == "/api/scheduler":
                    if not isinstance(data.get("enabled"), bool):
                        raise ValueError("enabled 必须是布尔值")
                    self.send_json({"enabled": panel.set_scheduler(data["enabled"])})
                elif re.fullmatch(r"/api/posts/[a-f0-9]{32}/action", path):
                    post_id = path.split("/")[3]
                    action = str(data.get("action") or "")
                    if action == "send_now":
                        self.send_json(panel.store.request_immediate(post_id))
                    else:
                        self.send_json(panel.store.action(post_id, action))
                else:
                    self.send_json({"error": "地址不存在"}, 404)
            self._handle(handle)

        def do_PATCH(self):
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            if not re.fullmatch(r"/api/posts/[a-f0-9]{32}", path):
                self.send_json({"error": "地址不存在"}, 404)
                return
            self._handle(lambda: self.send_json(panel.store.update(path.split("/")[3], self.read_json())))

        def do_DELETE(self):
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            if not re.fullmatch(r"/api/posts/[a-f0-9]{32}", path):
                self.send_json({"error": "地址不存在"}, 404)
                return
            def handle():
                panel.store.remove(path.split("/")[3])
                self.send_json({"removed": True})
            self._handle(handle)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=17865)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    panel = Panel()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(panel, args.port))
    scheduler = threading.Thread(target=panel.worker, daemon=True, name="moments-scheduler")
    scheduler.start()
    url = f"http://127.0.0.1:{args.port}/"
    print(f"朋友圈发布台：{url}", flush=True)
    print("定时发送启动后才会执行；关闭此程序后不会运行定时任务。", flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        panel.stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
