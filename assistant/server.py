"""Loopback-only viewer. Account access requires a dedicated manual action."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
import re
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser

import online
import douyin

from actions import change_queue, detail, save_note, task, text_doc, writer
from catalog import snapshot
from common import (APP, INDEX, INBOX, MEDIA, STORE, WatchError, confined, existing,
                    load, local_file, parse_time, signature)
from prepare import inbox_files
from search import Library, get_row
from watch import process

HOST = "127.0.0.1"
PORT = 18562
# Only reuse a viewer serving this installation, even when multiple copies are open.
INSTANCE = {"app": "VideoAtlas", "version": 4, "library": hashlib.sha256(os.fsencode(APP)).hexdigest()[:20]}
DEMO_FILES = (APP.parent / "examples" / "示例 · 比较模型.srt", APP.parent / "examples" / "示例 · 玻璃布光.vtt")


def has_demo():
    return all(confined(p, APP.parent) and local_file(p) for p in DEMO_FILES)


STATIC = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/mark.svg": "mark.svg"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
CSP = ("default-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@lru_cache(maxsize=72)
def thumb(filename, version):
    from PIL import Image
    with Image.open(filename) as im:
        if im.width * im.height > 45_000_000:
            raise WatchError("图片较大，请打开原图。")
        im.draft("RGB", (480, 320))
        im.thumbnail((480, 320))
        out = io.BytesIO()
        im.convert("RGB").save(out, "JPEG", quality=83)
        return out.getvalue()


class Viewer:
    def __init__(self):
        self.lock = threading.RLock()
        self.public_lock = threading.Lock()
        self.stamp = None
        self.job = {"running": False, "message": "", "serial": 0}
        self.library()

    def library(self):
        with self.lock:
            if self.stamp is None or not INDEX.is_file() or signature(INDEX) != self.stamp:
                before = signature(INDEX) if INDEX.exists() else None
                self.lib = Library(snapshot())
                self.stamp = before or signature(INDEX)
                self.probes = load(STORE / "probe.json", {})
            return self.lib

    def reload_job(self, action, payload):
        with self.lock:
            if self.job["running"]:
                raise WatchError("已有任务在处理，请稍后再试。")
            if action == "demo":
                if not has_demo():
                    raise WatchError("找不到随附的两份示例字幕。")
                items = list(DEMO_FILES)
            elif action == "inbox":
                items = inbox_files()
                if not items:
                    raise WatchError("待看文件夹还没有音视频、图片或字幕。")
            elif action in ("frame", "prepare", "sample"):
                items = [get_row(self.library().data, payload["id"])["id"]]
            else:
                items = []
            at = parse_time(payload["at"]) if action == "frame" else None
            record = {"running": True, "message": "正在准备…", "serial": self.job["serial"]+1}
            self.job = record

        def progress(s):
            record["message"] = s

        def perform():
            try:
                if action == "refresh":
                    with writer():
                        snapshot(True)
                    message = "已重读本机目录与笔记"
                elif action == "sample":
                    from public_sample import sample
                    result = sample(items[0], progress)
                    record["ids"] = [result["id"]]
                    message = f"已准备公开片段 · {result['start']:g}–{result['end']:g} 秒"
                else:
                    results = process(items, progress, at=at)
                    errors = [f"第 {r['position']} 项 · {r['error']}" for r in results if "error" in r]
                    record["ids"] = [r["id"] for r in results if "id" in r]
                    record["errors"] = errors
                    if action == "frame" and not errors:
                        message = "画面已就绪"
                    elif errors:
                        message = f"完成 {len(results)-len(errors)} 项，{len(errors)} 项需检查"
                    else:
                        message = f"已准备 {len(results)} 项，含复用 {sum(bool(r['reused']) for r in results)} 项"
                self.library()
                progress(message)
            except WatchError as exc:
                record["errors"] = [str(exc)]
                progress(str(exc))
            except Exception:
                record["errors"] = ["处理未完成。请检查文件和磁盘，再刷新本机目录。"]
                progress(record["errors"][0])
            finally:
                record["running"] = False

        threading.Thread(target=perform, daemon=True).start()
        return dict(record)

    def post(self, action, obj):
        if action in ("refresh", "demo", "inbox", "prepare", "frame", "sample"):
            if action == "sample" and self.public_lock.locked():
                raise WatchError("正在检查公开页，请稍后再试。")
            return self.reload_job(action, obj)
        if action == "feed-request":
            return {"text": online.feed_request(obj.get("source", "bili"))}
        if action in ("online", "sync", "sync-dy", "sync-dy-account", "logout-dy"):
            if self.job["running"] or not self.public_lock.acquire(blocking=False):
                raise WatchError("另一个任务正在处理，请稍后再试。")
            try:
                if action == "online":
                    return online.discover(obj.get("q", ""), obj.get("site", "all"), 8)
                # A stale page may still send scheduled requests. Require a fresh manual click.
                if obj.get("manual") is not True or "due" in obj or "auto" in obj:
                    raise WatchError("请刷新本机页面后手动检查更新。")
                if action == "logout-dy":
                    if set(obj) != {"manual", "confirmLogout"} or obj["confirmLogout"] is not True:
                        raise WatchError("请先确认是否退出本机抖音授权。")
                    import dy_client
                    with writer(timeout=1):
                        return dy_client.logout()
                if action == "sync-dy-account":
                    if set(obj) != {"manual", "confirmed"} or type(obj["confirmed"]) is not bool:
                        raise WatchError("请手动检查抖音收藏。")
                    result = douyin.sync_account(confirm=obj["confirmed"])
                    if result.get("status") == "pending" and "image" in result:
                        import base64
                        from dy_client import qr_bytes
                        image = qr_bytes(Path(result.pop("image")))
                        result["qr"] = base64.b64encode(image).decode("ascii")
                elif action == "sync-dy":
                    resolve = obj.get("resolveShares", False)
                    if ("text" not in obj or set(obj) - {"manual", "text", "resolveShares"}
                            or not isinstance(resolve, bool)):
                        raise WatchError("请手动提交抖音清单内容。")
                    result = douyin.sync(obj["text"], resolve_shares=resolve)
                else:
                    if obj.get("source", "bili") != "bili" or "text" in obj:
                        raise WatchError("请在抖音页导入本机清单。")
                    result = online.sync(obj.get("link", ""), full=obj.get("full") is True)
                if result.get("changed"):
                    self.library()
                return result
            finally:
                self.public_lock.release()
        if action == "task":
            data = self.library().data
            if not isinstance(obj["ids"], list) or not 1 <= len(obj["ids"]) <= 20:
                raise WatchError("请选 1 到 20 条作品。")
            keys = [get_row(data, k)["id"] for k in obj["ids"]]
            at = parse_time(obj["at"]) if obj.get("at") is not None else None
            return {"text": task(keys, obj["mode"], obj.get("goal", ""), at=at,
                                 excerpts=data if obj.get("excerpts") is True else None)}
        if action == "folder":
            if not confined(INBOX, APP):
                raise WatchError("本机待看目录无效。")
            INBOX.mkdir(parents=True, exist_ok=True)
            os.startfile(str(INBOX))
            return {"ok": True}
        if action == "quit":
            if self.job["running"] or self.public_lock.locked():
                raise WatchError("还有任务在处理。请等任务结束再关闭。")
            return {"ok": True}
        if action in ("queue", "done", "note"):
            with writer(timeout=1):
                if action == "note":
                    at = parse_time(obj["at"]) if obj.get("at") else None
                    save_note(obj["id"], obj["text"], at)
                    result = {"ok": True}
                else:
                    if not isinstance(obj["ids"], list):
                        raise WatchError("请提供条目列表。")
                    result = {"ids": change_queue(obj["ids"], action == "done",
                                                   title=obj.get("title", ""), author=obj.get("author", ""))}
            self.library()
            return result
        raise WatchError("未知操作。")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # Never echo request URLs, private search text, or local paths.
        print("本次本机请求未完成，可刷新页面重试。", flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "VideoAtlas/1"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, *args):
        pass

    def headers_for(self, code, mime, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def reply(self, obj, code=200, mime="application/json; charset=utf-8"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        self.headers_for(code, mime, len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def file_response(self, path, mime):
        size = path.stat().st_size
        limits = self.headers.get("Range")
        headers = {"Accept-Ranges": "bytes"}
        start, end = 0, size-1
        if limits:
            m = re.fullmatch(r"bytes=(\d{1,15})-(\d{0,15})", limits)
            if m:
                start = int(m[1])
                end = min(size-1, int(m[2])) if m[2] else size-1
            if not m or start>end:
                self.headers_for(416, mime, 0, {"Content-Range": f"bytes */{size}"})
                return
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        left = end-start+1
        self.headers_for(206 if limits else 200, mime, left, headers)
        if self.command == "HEAD":
            return
        with path.open("rb") as f:
            f.seek(start)
            while left:
                block = f.read(min(262144, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def asset(self, lib, req, params):
        m = re.fullmatch(r"/asset/(frame|sheet|video|audio)/([A-Za-z0-9-]+)/(\d{1,6})", req)
        if not m:
            raise WatchError("无效素材。")
        kind, key, ix = m[1], m[2], int(m[3])
        row = get_row(lib.data, key)
        if row["restricted"]:
            raise WatchError("此条目没有可读素材。")
        if kind in ("frame", "sheet"):
            path = Path(row["frames"][ix][1] if kind == "frame" else row["sheets"][ix])
            if path.suffix.lower() != ".jpg" or not existing(path):
                raise WatchError("原图已移动，请刷新。")
            if params.get("small") == "1":
                try:
                    self.reply(thumb(str(path), tuple(signature(path))), mime="image/jpeg")
                    return
                except (ImportError, OSError):
                    pass
            self.file_response(path, "image/jpeg")
        else:
            path = Path(row[kind])
            checked = self.server.viewer.probes.get(str(path), {})
            if (ix or path.suffix.lower() not in MEDIA or not local_file(path)
                    or signature(path) != checked.get("sig") or not checked.get("media", {}).get(kind)):
                raise WatchError("媒体缺失或已更改，请刷新。")
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix.lower() in {".m4a", ".mp4", ".m4v"}:
                mime = f"{kind}/mp4"
            self.file_response(path, mime)

    def handle_local(self):
        host = f"{HOST}:{self.server.server_port}"
        origin = self.headers.get("Origin")
        if (self.client_address[0] != HOST or self.headers.get("Host") != host or
                origin and origin != "http://"+host or
                self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            self.reply({"error": "仅本机页面可用。"}, 403)
            return
        url = urlsplit(self.path)
        req = url.path
        if self.command == "POST":
            size = int(self.headers.get("Content-Length", "0"))
            limit = 18 * 1024 * 1024 if req == "/api/sync-dy" else 100000
            if (not req.startswith("/api/") or origin != "http://"+host
                    or self.headers.get("X-VideoAtlas") != "1"
                    or self.headers.get_content_type() != "application/json"
                    or not 0 < size <= limit):
                self.reply({"error": "请通过本机页面提交。"}, 403)
                return
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise WatchError("请求格式无效。")
            result = self.server.viewer.post(req[5:], data)
            self.reply(result)
            if req == "/api/quit":
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if req in STATIC:
            p = APP / "web" / STATIC[req]
            self.reply(p.read_bytes(), mime=TYPES[p.suffix])
            return
        if req == "/api/ping":
            self.reply(INSTANCE)
            return
        viewer = self.server.viewer
        params = {k: v[0] for k, v in parse_qs(url.query, max_num_fields=9).items()}
        lib = viewer.library()
        if req == "/api/info":
            try:
                feed = online.summary(online.state())
            except WatchError as exc:
                feed = {"configured": False, "error": str(exc)}
            try:
                dy = douyin.summary(douyin.state())
            except WatchError as exc:
                dy = {"configured": False, "error": str(exc)}
            import dy_client
            dy["clientConfigured"] = dy_client.configured()
            self.reply(dict(lib.data["info"], inbox=len(inbox_files()), feed=feed, douyin=dy, demo=has_demo()))
        elif req == "/api/search":
            self.reply(lib.search(params.get("q", ""), params.get("source", "all"),
                                  params.get("scope", "all"), int(params.get("offset", 0)),
                                  int(params.get("limit", 24))))
        elif req == "/api/detail":
            self.reply(detail(get_row(lib.data, params["id"])))
        elif req == "/api/doc":
            self.reply(text_doc(get_row(lib.data, params["id"]), int(params["index"])))
        elif req == "/api/job":
            self.reply(dict(viewer.job))
        elif req.startswith("/asset/"):
            self.asset(lib, req, params)
        else:
            self.reply({"error": "未找到该页面。"}, 404)

    def respond(self):
        try:
            self.handle_local()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            return
        except WatchError as e:
            self.reply({"error": str(e)}, 400)
        except (TypeError, ValueError, IndexError, KeyError, AttributeError, RecursionError):
            self.reply({"error": "所选条目或请求无效，请刷新重试。"}, 400)
        except OSError:
            self.reply({"error": "本地资料暂不可读，请检查文件或刷新。"}, 404)

    do_GET = respond
    do_HEAD = respond
    do_POST = respond


def running(port):
    try:
        conn = http.client.HTTPConnection(HOST, port, timeout=.45)
        conn.request("GET", "/api/ping")
        response = conn.getresponse()
        return (response.status == 200 and
                json.loads(response.read(200)) == INSTANCE)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def start(no_open=False, port=0, focus=""):
    if port and not 1024 <= port <= 65535:
        raise WatchError("请输入有效端口。")
    for selected in ([port] if port else range(PORT, PORT+8)):
        address = f"http://{HOST}:{selected}/" + ("?item="+focus if focus else "")
        try:
            server = Server((HOST, selected), Handler)
        except OSError:
            if running(selected):
                print("已打开的本机服务 " + address)
                if not no_open:
                    webbrowser.open(address)
                return 0
            continue
        break
    else:
        raise WatchError("本机端口正在使用，请稍后再试。")
    with server:
        server.viewer = Viewer()
        print(f"VideoAtlas  本机收藏库  {address}\n使用时保留此窗口。退出请按 Ctrl+C 或点网页右上角电源键。", flush=True)
        if not no_open:
            webbrowser.open(address)
        try:
            server.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:
            pass
    return 0
