"""Shared paths, identity handling and bounded local I/O for VideoAtlas."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit, parse_qs

APP = Path(__file__).resolve().parent
ROOT = APP.parent
STORE = APP / "_local"
# This optional file is local to the installation and never read from imported data.
_SETTINGS = APP / "local.settings.json"
SETTINGS = json.loads(_SETTINGS.read_text(encoding="utf-8-sig")) if _SETTINGS.is_file() else {}


def configured_path(name, fallback):
    value = SETTINGS.get(name)
    return (APP / os.path.expandvars(value)).resolve() if value else fallback


# No sibling projects are searched by default.
DY = configured_path("dy", STORE / "imports" / "douyin")
BRIDGE = configured_path("bridge", STORE / "imports" / "jobs")
ART = configured_path("guides", STORE / "imports" / "guides")
RUNTIME = configured_path("runtime", ROOT / ".runtime")
RESTRICTED = frozenset(SETTINGS.get("restricted", []))
SKIP_TRANSCRIPTS = frozenset(SETTINGS.get("skip_transcripts", []))

INBOX = APP / "待看"
NOTES = APP / "笔记"
INDEX = STORE / "catalog.json"
BV = re.compile(r"BV[0-9A-Za-z]{10}")
DY_ID = re.compile(r"[0-9]{16,20}")
ID = re.compile(r"(?:BV[0-9A-Za-z]{10}(?:-p[1-9][0-9]{0,4})?|[0-9]{16,20}|local-[0-9a-f]{24})")
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
MEDIA = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".m4a", ".mp3", ".wav", ".flac"}
LIMIT = 1_500_000_000
MAX_FILE = 8 * 1024 * 1024
CREATE_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class WatchError(Exception):
    """A recoverable request or local material problem."""


def number(x, fallback=None):
    try:
        v = float(x)
        if math.isfinite(v) and 0 <= v < 10**8:
            return v
    except (TypeError, ValueError, OverflowError):
        pass
    return fallback


def timestamp(seconds):
    if seconds is None:
        return "无时间"
    value = max(0, round(seconds * 1000))
    minutes, ms = divmod(value, 60000)
    return f"{minutes:02d}:{ms // 1000:02d}.{ms % 1000:03d}".rstrip("0").rstrip(".")


def parse_time(s):
    values = str(s).strip().split(":")
    if not 1 <= len(values) <= 3 or any(number(v) is None for v in values):
        raise WatchError("时间请用秒数或 分:秒。")
    if any(float(v) >= 60 for v in values[1:]):
        raise WatchError("分秒字段不能超过 59.999。")
    return sum(float(v) * 60**i for i, v in enumerate(reversed(values)))


def public_url(key, kind="video", t=None):
    if key.startswith("BV"):
        base, _, page = key.partition("-p")
        out = f"https://www.bilibili.com/video/{base}/?p={page or '1'}"
        return out + (f"&t={int(t)}" if t is not None else "")
    if DY_ID.fullmatch(key):
        return f"https://www.douyin.com/{'note' if kind == 'note' else 'video'}/{key}"
    return ""


def identity(value):
    """Accept IDs or canonical links, never request a URL or treat text as a path."""
    value = value.strip()
    if ID.fullmatch(value):
        return value.removesuffix("-p1")
    match = re.search(r"https?://[^\s，。！？<>]+", value)
    if match:
        try:
            url = urlsplit(match[0])
            host = url.hostname or ""
        except ValueError:
            return None
        if host in ("www.bilibili.com", "bilibili.com", "m.bilibili.com"):
            m = re.match(r"/video/(BV[0-9A-Za-z]{10})(?:[/?]|$)", url.path)
            if m:
                pages = parse_qs(url.query, keep_blank_values=True).get("p", ["1"])
                if len(pages) != 1 or not re.fullmatch(r"[1-9][0-9]{0,4}", pages[0]):
                    return None
                return m[1] if pages[0] == "1" else f"{m[1]}-p{pages[0]}"
        if host in ("www.douyin.com", "douyin.com", "m.douyin.com", "www.iesdouyin.com"):
            m = re.match(r"/(?:share/)?(?:video|note)/([0-9]{16,20})(?:/|$)", url.path)
            if m:
                return m[1]
            modal = parse_qs(url.query).get("modal_id", [""])[0]
            if DY_ID.fullmatch(modal):
                return modal
        return None
    m = re.fullmatch(r"(BV[0-9A-Za-z]{10})\s*(?:[pP]|第)([1-9][0-9]{0,4})[pP]?", value)
    if m:
        return m[1] if m[2] == "1" else f"{m[1]}-p{m[2]}"
    return None


def confined(path, *roots):
    """Reject UNC, links and junctions escaping allowed directories."""
    p = Path(path)
    if str(p).startswith(("\\\\", "//")) or ".." in p.parts:
        return False
    try:
        real = p.resolve()
        return any(real.is_relative_to(root.resolve()) for root in roots)
    except (OSError, RuntimeError, ValueError):
        return False


def existing(path):
    try:
        return bool(path and confined(path, ROOT, DY / "cache", DY / "reports",
                                      DY / "codex-lab" / "library", DY / "manifest", BRIDGE, ART)
                    and path.is_file() and path.stat().st_size > 0)
    except OSError:
        return False


def read(path, limit=MAX_FILE):
    try:
        if existing(path) and path.stat().st_size <= limit:
            return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        pass
    return ""


def load(path, fallback=None, limit=MAX_FILE):
    try:
        parsed = json.loads(read(path, limit))
        if isinstance(fallback, (dict, list)) and not isinstance(parsed, type(fallback)):
            return fallback
        return parsed
    except (OSError, ValueError, RecursionError):
        return fallback


def digest(path):
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def guard(reserve=0):
    if not confined(STORE, APP) or not confined(NOTES, APP):
        raise WatchError("数据目录不能链接到工作区之外。")
    used = sum(p.stat().st_size for root in (STORE, NOTES) if root.is_dir()
               for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    if used + reserve > LIMIT or shutil.disk_usage(APP).free < 10 * 1024**3 + reserve:
        raise WatchError("已停止新增缓存。请检查 1.5 GB 缓存预算与 10 GiB 磁盘余量。")
    return used


def atomic(path, data):
    if not confined(path, STORE, NOTES):
        raise WatchError("写入仅允许在新增笔记与本地索引目录内。")
    binary = data if isinstance(data, bytes) else data.encode("utf-8")
    guard(len(binary))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(binary)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def dump(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))


def signature(path):
    s = path.stat()
    return [s.st_size, s.st_mtime_ns]


def local_file(path):
    """Only a path selected on this machine, no alternate streams or UNC."""
    p = Path(path)
    try:
        return (p.is_absolute() and not str(p).startswith(("\\\\", "//"))
                and ":" not in str(p)[len(p.drive):] and ".." not in p.parts
                and not str(p.resolve()).startswith(("\\\\", "//")) and p.is_file()
                and p.stat().st_size > 0)
    except (OSError, RuntimeError, ValueError):
        return False


def ff_input(path):
    # Never let a media playlist or a network protocol expand a selected input.
    return ["-protocol_whitelist", "file", "-format_whitelist",
            "mov,matroska,webm,mp3,wav,flac,aac,ogg", "-i", str(path)]


def probe(path):
    try:
        run = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                              "format=duration:stream=codec_type,duration,codec_name:stream_disposition=attached_pic", "-of", "json",
                              *ff_input(path)], capture_output=True, timeout=18,
                             creationflags=CREATE_FLAGS, check=True)
        data = json.loads(run.stdout)
        streams = {s["codec_type"]: s for s in data.get("streams", [])
                   if not s.get("disposition", {}).get("attached_pic")}
        return {"duration": number(data.get("format", {}).get("duration")),
                "video": streams.get("video", {}).get("codec_name"),
                "audio": streams.get("audio", {}).get("codec_name"),
                "audio_duration": number(streams.get("audio", {}).get("duration")),
                "video_duration": number(streams.get("video", {}).get("duration"))}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return {}
