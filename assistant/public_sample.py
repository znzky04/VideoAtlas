"""Short public tutorial excerpt. Keep evidence separate from full local imports."""
from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path
import tempfile

import common as c
from common import WatchError
from catalog import clean, snapshot
from actions import writer
from search import get_row
from online import read_public


def check_range(raw):
    start, end, duration = (c.number(raw.get(k)) for k in ("start", "end", "duration"))
    if (None in (start, end, duration) or not 0 <= start < end <= min(26.2, duration)
            or end-start < 2 or start > 3):
        raise WatchError("未得到稳定的公开播放区间，未保存片段。")
    return start, end, duration


def decode(value, maximum):
    if not isinstance(value, str) or len(value) > maximum*1.4:
        raise WatchError("公开片段数据过大。")
    try:
        binary = base64.b64decode(value, validate=True)
    except ValueError:
        raise WatchError("公开片段格式异常。") from None
    if not 1 <= len(binary) <= maximum:
        raise WatchError("公开片段数据长度无效。")
    return binary


def save_sample(key, raw, transcribed, when, notice=""):
    if not c.BV.fullmatch(key) or key != raw.get("id"):
        raise WatchError("作品和当前页面不一致，未保存。")
    start, end, duration = check_range(raw)
    location = c.STORE / "public_samples" / key
    if not c.confined(location, c.STORE):
        raise WatchError("片段目录无效。")
    index = location / "sample.json"
    if index.exists():
        raise WatchError("已有公开片段，请刷新本地索引。")
    frames, captions = [], []
    for segment in transcribed.get("segments", []):
        first, last = c.number(segment.get("start")), c.number(segment.get("end"))
        text = clean(segment.get("text"), 350)
        if (text and first is not None and last is not None
                and 0 <= first < last <= end-start+.001):
            captions.append(dict(start=round(first+start, 3), end=round(last+start, 3), text=text))
    for shot in raw.get("shots", [])[:3]:
        t = c.number(shot.get("time"))
        if t is None or not start <= t <= end:
            continue
        image = decode(shot.get("data"), 800_000)
        if not image.startswith(b"\xff\xd8\xff") or not image.endswith(b"\xff\xd9"):
            raise WatchError("截图格式异常。")
        frames.append((t, image))
    if not frames and not captions:
        raise WatchError("没有取得可核对的公开画面或语音。请提供你有权使用的文件或字幕。")
    info = dict(id=key, start=round(start, 3), end=round(end, 3), duration=duration, checked=when,
                title=clean(raw.get("title"), 200), author=clean(raw.get("owner"), 55),
                frames=[t for t, _ in frames], segments=captions, notice=notice)
    desc = clean(raw.get("text"), 720)
    c.guard(5_000_000)
    for i, (_, image) in enumerate(frames):
        c.atomic(location / f"shot{i}.jpg", image)
    if desc:
        c.atomic(location / "description.txt", "作者简介，非视频转写\n" + desc + "\n")
    c.dump(index, info)
    return info


def eligible(row):
    return bool(c.BV.fullmatch(row["id"]) and not row["restricted"] and not row["usable"]
                and (row.get("public_order") or row.get("queued")))


def sample(key, notify=lambda s: None):
    from prepare import speech
    row = get_row(snapshot(), key)
    key = row["id"]
    if row.get("sample"):
        return dict(id=key, reused=True, **row["sample"])
    if not eligible(row):
        raise WatchError("选择公开夹或待看中的单条 B 站讲解视频。有本地素材时请优先使用原资料。")
    notify("正在检查公开播放条件，最多看开头 26 秒…")
    raw = read_public(dict(op="sample", id=key, site="bili"))
    start, end, _ = check_range(raw)
    if raw.get("id") != key:
        raise WatchError("打开的页面与所选作品不一致。")
    transcribed, notice = {}, ""
    if raw.get("speech"):
        notify("正在本机转写开头语音…")
        audio = decode(raw.pop("speech"), 450_000)
        if not audio.startswith(b"\x1aE\xdf\xa3"):
            raise WatchError("音频容器无效，未处理。")
        try:
            with tempfile.TemporaryDirectory(prefix="speech-", dir=c.STORE / "tmp") as td:
                temporary = Path(td) / "sample.webm"
                c.atomic(temporary, audio)
                transcribed = speech(temporary, 0, end-start)
        except WatchError:
            notice = "开头转写不可用。"
    if not transcribed.get("segments"):
        notice = notice or "未取得可靠语音或时间，只有抽样画面。"
    with writer():
        if not eligible(get_row(snapshot(), key)):
            raise WatchError("这条资料刚发生变化，请刷新后查看。")
        info = save_sample(key, raw, transcribed, datetime.now().isoformat(timespec="seconds"), notice)
        snapshot(True)
    return dict(id=key, reused=False, start=info["start"], end=info["end"], frames=len(info["frames"]),
                segments=len(info["segments"]), duration=info["duration"], notice=notice)
