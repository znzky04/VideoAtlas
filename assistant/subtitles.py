"""Read local SRT/WebVTT as timestamped text. Do not load embedded links or tags."""
from __future__ import annotations

from html import unescape
from pathlib import Path
import re

from common import MEDIA, WatchError, local_file, parse_time

EXTENSIONS = {".srt", ".vtt"}
CLOCK = r"(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?"
CUE = re.compile(rf"^\s*({CLOCK})\s*-->\s*({CLOCK})(?:\s+.*)?$")
TAGS = re.compile(r"<[^>]*>")


def parse(text):
    result = []
    for block in re.split(r"\n[ \t]*\n+", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip().splitlines()
        if not lines or lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue
        for i, line in enumerate(lines[:2]):
            m = CUE.fullmatch(line)
            if not m:
                continue
            try:
                start, end = [parse_time(t.replace(",", ".")) for t in m.groups()]
            except WatchError:
                break
            content = unescape(TAGS.sub("", " ".join(lines[i+1:]))).strip()
            if content and start < end:
                result.append(dict(start=start, end=end, text=content[:2000]))
            break
    if not result:
        raise WatchError("没能读到字幕时间，请检查 SRT 或 WebVTT 的格式。")
    return result


def read_cues(path):
    if not local_file(path) or path.suffix.lower() not in EXTENSIONS or path.stat().st_size > 4_000_000:
        raise WatchError("请选择不超过 4 MB 的本地 SRT 或 VTT 字幕。")
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "gb18030"):
        try:
            return parse(data.decode(encoding))
        except UnicodeError:
            pass
    raise WatchError("字幕文字编码无法识别，请另存为 UTF-8。")


def paired_inputs(items):
    """Pair a chosen media file and a same-stem subtitle, without scanning other files."""
    paths = [Path(s) if "://" not in str(s) else None for s in items]
    subs = {}
    for path in paths:
        if path and path.suffix.lower() in EXTENSIONS:
            subs.setdefault(path.with_suffix(""), []).append(path)
    used = set()
    matches = {}
    for p in paths:
        if p and p.suffix.lower() in MEDIA:
            options = subs.get(p.with_suffix(""), [])
            if len(options) > 1:
                raise WatchError("同一文件选了多份字幕，请保留需要使用的那一份。")
            if options:
                matches[p] = options[0]
                used.add(options[0])
    return [(s, matches.get(p)) for s, p in zip(items, paths) if p not in used]
