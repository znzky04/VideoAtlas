"""Build a local index from optional archives, notes, and imported materials."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from common import (APP, ART, BRIDGE, BV, DY, DY_ID, ID, INDEX, NOTES, ROOT, STORE,
                    MEDIA, RESTRICTED, SETTINGS, SKIP_TRANSCRIPTS, WatchError,
                    digest, dump, existing, load, local_file,
                    number, probe, read, signature, timestamp)

VERSION = 12
TAGS = {"bili": "B 站", "dy": "抖音", "local": "本地", "guide": "手册"}
MAX_TEXT = 2500
IMAGE_TIME = re.compile(r"f_(\d+)_\d+_[a-fA-F0-9]+\.jpg")
NOTE_FRAME = re.compile(r"\[([^\[\]\n]{1,100})\]\(\.\./\.\./_local/prepared/([A-Za-z0-9-]+)/at_(\d{1,14})\.jpg\)")
# Only visible prose is indexed. Never cache signed media URLs or browser data.
URL = re.compile(r"https?://\S+|(?:[a-zA-Z]:[\\/])[^ \t|<>\n]*")
SECRET = re.compile(r"(?i)(?:sessdata|bearer\s+|access[_-]?token|api[_-]?key|authorization:|cookie:|sk-[a-z0-9]{18,})")


def clean(text, n=MAX_TEXT):
    text = str(text or "")
    text = URL.sub(" ", text)
    if SECRET.search(text):
        return ""
    return " ".join(text.split())[:n]


def record(key, title, source, group, order=0, duration=None, kind="video"):
    return dict(id=key, title=clean(title, 200) or key, source=source, group=group,
                order=order, kind=kind, author="", stated=number(duration),
                duration=None, audio_duration=None, parts=1, cid=None, status="",
                video="", audio="", transcript="", segments=[], dropped=[], docs=[],
                frames=[], sheets=[], facts=[], warnings=[], excerpts=[], restricted=False)


def warn(row, text):
    if text not in row["warnings"]:
        row["warnings"].append(text)


def document(row, kind, path):
    if existing(path) and [kind, str(path)] not in row["docs"]:
        row["docs"].append([kind, str(path)])


def media(row, name, path):
    if not row[name] and existing(path):
        row[name] = str(path)


def add_times(row, samples):
    for cell in samples:
        name = cell.get("file", "")
        mt = IMAGE_TIME.fullmatch(name)
        if mt:
            t = number(cell.get("t"))
            expected = int(mt[1]) / 1000
            if t is not None and abs(t - expected) > .002:
                warn(row, "拼图标时与文件名冲突，已保留原清单。请按原视频核对。")


def add_frames(row, folder):
    if not folder.is_dir():
        return
    for p in sorted(folder.glob("f_*.jpg")):
        m = IMAGE_TIME.fullmatch(p.name)
        if m and existing(p):
            row["frames"].append([int(m[1]) / 1000, str(p)])
    row["frames"].sort()


def link_job(row, job):
    key = row["id"].split("-p")[0]
    coverage = load(job / "coverage.json", {}) or {}
    access = load(job / "access-check.json", {}) or {}
    expected_page = int(row["id"].partition("-p")[2] or "1")
    if (access.get("bvid", key) != key or coverage.get("bvid", key) != key
            or any(number(meta.get("page", expected_page)) != expected_page for meta in (access, coverage))
            or access.get("cid") and coverage.get("cid") and str(access["cid"]) != str(coverage["cid"])):
        warn(row, "任务与视频身份不一致，未关联证据。")
        return
    document(row, "旧报告", job / "report.md")
    document(row, "旧审核", job / "review.md")
    document(row, "覆盖记录", job / "coverage.json")
    if key in RESTRICTED or any(access.get(k) for k in ("ugc_pay", "is_upower_exclusive", "is_upower_preview")):
        row["restricted"] = True
        warn(row, "历史记录标记访问受限，只保留条目信息，不推测视频内容。")
        return
    row["parts"] = number(access.get("videos"), 1)
    row["page"] = expected_page
    row["cid"] = coverage.get("cid") or access.get("cid")
    if row["parts"] > 1:
        warn(row, f"共 {int(row['parts'])} 个分 P，此记录仅覆盖 P{expected_page}。")
    evid = job / "evidence"
    for f in sorted(evid.glob("asr_*.json")):
        media(row, "transcript", f)
    media(row, "transcript", job / "asr-compact.txt")
    media(row, "audio", evid / "audio.m4a")
    for f in sorted(evid.glob("video*.mp4")):
        media(row, "video", f)
    add_frames(row, evid / "frames")
    for mf in sorted(job.glob("grids-*-manifest.json"), reverse=True):
        document(row, "拼图索引", mf)
        manifest = load(mf, {}) or {}
        for g in manifest.get("grids", []):
            add_times(row, g.get("cells", []))
            name = g.get("grid", "")
            if re.fullmatch(r"[A-Za-z0-9_-]+\.jpg", name):
                f = job / mf.name.removesuffix("-manifest.json") / name
                if existing(f):
                    row["sheets"].append(str(f))
    if row["id"] != key:
        return
    # Some first-batch jobs only contain a copy of the report.
    bridge = BRIDGE / key
    if (bridge / "meta.json").is_file() and load(bridge / "meta.json", {}).get("bvid") == key:
        media(row, "transcript", bridge / "asr.medium.json")
        media(row, "video", bridge / "media" / "video.mp4")
        media(row, "audio", bridge / "media" / "audio.m4a")
        if not row["frames"]:
            add_frames(row, bridge / "frames")
        document(row, "Bridge 覆盖记录", bridge / "coverage.json")
        row["cid"] = row["cid"] or load(bridge / "meta.json", {}).get("cid")
    if not row["audio"] or not row["video"]:
        for base in (job.parents[1] / "cache", ROOT / "cache"):
            cache = base / "bili-vision" / "v2" / key / "p1"
            candidates = [p for p in cache.glob("*") if p.name.isdecimal() and p.is_dir()
                          and (not row["cid"] or str(row["cid"]) == p.name)]
            if len(candidates) != 1:
                continue
            sub = candidates[0]
            row["cid"] = sub.name
            media(row, "audio", sub / "audio.m4a")
            for f in sorted(sub.glob("video*.mp4")):
                media(row, "video", f)
            if not row["transcript"]:
                for f in sorted(sub.glob("asr_*.json")):
                    media(row, "transcript", f)
            if not row["frames"]:
                add_frames(row, sub / "frames")
    old = ROOT / "frames" / key
    if old.is_dir():
        document(row, "画面笔记", old / "visual-notes.md")
        row["sheets"].extend(str(f) for f in sorted((old / "grid").glob("*.jpg")) if existing(f))


def bili_catalog(rows, info):
    dates = []
    for path in sorted((ROOT / "manifest").glob("bilibili_*.json")):
        data = load(path, {})
        if data.get("fetched_at"):
            dates.append(str(data["fetched_at"])[:10])
        for i, entry in enumerate(data.get("items") or [], 1):
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("bvid", ""))
            if not BV.fullmatch(key):
                continue
            row = record(key, entry.get("title"), "bili", "收藏", i, entry.get("duration"))
            row["author"] = clean(entry.get("up"), 55)
            rows[key] = row
    info["bili_date"] = max(dates, default="")
    for batch in sorted((ROOT / "dsh-handoff").glob("*/*")):
        if not batch.is_dir() or not batch.name.isdigit():
            continue
        if (batch / "jobs").is_dir():
            state = load(batch / "state.json", {})
            positions = {x.get("bvid"): x for x in state.get("positions", [])}
            for job in sorted((batch / "jobs").glob("BV*")):
                if not BV.fullmatch(job.name) or not job.is_dir():
                    continue
                pos = positions.get(job.name, {})
                page = number(pos.get("page"), 1)
                if (not page or int(page) != page or page > 99999):
                    continue
                key = job.name if page == 1 else f"{job.name}-p{int(page)}"
                row = rows.setdefault(key, record(key, pos.get("title"), "bili", "历史"))
                if any(kind == "旧报告" for kind, _ in row["docs"]):
                    document(row, "其他版本", job / "report.md")
                    warn(row, "有多个分析任务，旧版单独保存，未混合转写。")
                    continue
                row["batch"] = batch.name
                row["status"] = pos.get("status", "")
                link_job(row, job)
        else:
            path = batch / "index.md"
            for n, line in enumerate(read(path).splitlines(), 1):
                ids = list(dict.fromkeys(BV.findall(line)))
                for key in ids:
                    name = next((m[1] for m in re.finditer(r"\[([^\]]+)\]\([^)]*?(BV\w{10})", line)
                                 if m[2] == key and m[1] != key), None)
                    title = re.search(r"《([^》]+)》", line)
                    hint = title[1] if title and len(ids) == 1 else "批次线索 · " + key
                    row = rows.setdefault(key, record(key, name or hint, "bili", "历史"))
                    if row["title"].startswith("批次线索") and name:
                        row["title"] = clean(name, 120)
                    text = clean(line, 340) if len(ids) == 1 else "同一行列出了多条视频，仅作批次线索。"
                    if text:
                        row["excerpts"].append([n, text, str(path)])
                    document(row, "批次摘录", path)


def dy_catalog(rows, info):
    snapshots = sorted((DY / "manifest").glob("fav_api_*.json"), reverse=True)
    latest = next(((f, a) for f in snapshots if (a := load(f, {})).get("items")), (None, {}))
    info["dy_date"] = latest[0].stem[8:18] if latest[0] else ""
    for group, data in (("历史", load(DY / "manifest" / "collection.json", {})), ("收藏", latest[1])):
        for i, item in enumerate(data.get("items") or [], 1):
            if not isinstance(item, dict):
                continue
            key = str(item.get("id"))
            if not DY_ID.fullmatch(key):
                continue
            duration = number(item.get("durationMs", item.get("duration")), 0) / 1000
            row = record(key, item.get("desc"), "dy", group, i, duration or None,
                         "note" if item.get("type") == "note" else "video")
            row["author"] = clean(item.get("author"), 50)
            rows[key] = row
    for folder in sorted((DY / "cache").glob("*")):
        key = folder.name
        if not DY_ID.fullmatch(key) or not folder.is_dir():
            continue
        if key not in rows:
            meta = load(folder / "meta.json", {})
            if str(meta.get("id")) != key:
                continue
            rows[key] = record(key, meta.get("desc"), "dy", "缓存", duration=meta.get("durationSec"))
            rows[key]["author"] = clean(meta.get("author"), 50)
        row = rows[key]
        media(row, "video", folder / "video.mp4")
        if (folder / "video.mp4").is_file() and not row["video"]:
            warn(row, "原有视频文件为空或不可用，不能按视频解读。")
        media(row, "transcript", folder / "transcript.json")
        media(row, "transcript", folder / "transcript.txt")
        if not row["video"]:
            media(row, "audio", folder / "audio.wav")
        sheet = folder / "sheet.jpg"
        if existing(sheet):
            row["sheets"].append(str(sheet))
        for pic in sorted(folder.glob("img_*.jpg"), key=lambda p: len(p.name) * 1000 + int(p.stem[4:]) if p.stem[4:].isdecimal() else 0):
            if pic.stem[4:].isdecimal() and existing(pic):
                row["frames"].append([None, str(pic)])
        document(row, "图文", folder / "article.md")
    for folder in (DY / "codex-lab" / "library" / "笔记", DY / "reports" / "notes"):
        for path in folder.glob("*.md"):
            key = path.stem.split("-")[0]
            if key in rows and DY_ID.fullmatch(key):
                document(rows[key], "旧笔记", path)
                title = re.search(r"^(?:# |title: )(.+)", read(path), re.M)
                if title:
                    rows[key]["title"] = clean(title[1], 130)


def add_guides(rows):
    folders = (ROOT / "kb", ART, DY / "reports")
    for folder in folders:
        for path in sorted(folder.glob("*.md")):
            if path.stem in ("README", "comments-digest") or "提示词" in path.stem and "对接" in path.stem:
                continue
            key = "guide-" + hashlib.sha256(str(path).encode()).hexdigest()[:16]
            row = record(key, path.stem, "guide", "手册", kind="guide")
            document(row, "手册", path)
            if not row["docs"]:
                continue
            row["author"] = "跨平台" if folder == ART else ("B 站" if folder == ROOT / "kb" else "抖音")
            warn(row, "旧知识笔记可帮助找线索，具体操作仍需核对原片和本机条件。")
            for term, correction in SETTINGS.get("guide_corrections", {}).items():
                if term.casefold() in read(path).casefold():
                    warn(row, correction)
            rows[key] = row


def public_revision(feed):
    """Only the fields used to build the local rows, independent of check time."""
    fields = [feed["current"], feed.get("updates", []), feed["entries"]]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def attach_public(rows):
    """Keep the old snapshot, previously seen entries and latest readable order distinct."""
    path = STORE / "public.json"
    if not path.exists():
        return
    feed = load(path, {})
    if not isinstance(feed.get("entries"), dict) or not isinstance(feed.get("current"), list):
        raise WatchError("公开夹记录暂不可读，原索引已保留。")
    positions = {k: i for i, k in enumerate(feed["current"], 1)}
    latest = {k: i for i, k in enumerate(feed.get("updates", []), 1)}
    for key, item in feed["entries"].items():
        if not BV.fullmatch(key) or not isinstance(item, dict):
            continue
        row = rows.setdefault(key, record(key, item.get("title"), "bili", "公开夹"))
        row["public_order"] = positions.get(key)
        row["new_order"] = latest.get(key)
        title = clean(item.get("title"), 200)
        if title and title != key and not row["restricted"]:
            row["title"] = title
        if not row["public_order"]:
            warn(row, "此前在公开夹见过，本次未读取到。保留历史资料。")
    return public_revision(feed)


def attach_local(rows):
    for key, item in load(STORE / "queue.json", {}).items():
        if not ID.fullmatch(key) or not isinstance(item, dict):
            continue
        platform = "bili" if key.startswith("BV") else ("dy" if DY_ID.fullmatch(key) else "local")
        row = rows.setdefault(key, record(key, item.get("title"), platform, "新增",
                                         kind="note" if item.get("note") else "video"))
        if not row["author"] and item.get("author"):
            row["author"] = clean(item.get("author"), 55)
        row["queued"] = item.get("date", "")
    for manifest in (STORE / "prepared").glob("*/source.json"):
        key = manifest.parent.name
        if not ID.fullmatch(key):
            continue
        data = load(manifest, {})
        if data.get("id") != key:
            continue
        platform = "bili" if key.startswith("BV") else ("dy" if DY_ID.fullmatch(key) else "local")
        row = rows.setdefault(key, record(key, data.get("title"), platform, "新增"))
        if row["restricted"]:
            continue
        if data.get("title") and row["title"] == key:
            row["title"] = clean(data["title"], 140)
        if data.get("images"):
            row["kind"] = "note"
            for item in data["images"]:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("file", ""))
                if not re.fullmatch(r"img_[0-9]+\.jpg", name):
                    continue
                pic = manifest.parent / name
                if existing(pic):
                    row["frames"].append([None, str(pic)])
            continue
        path = Path(data.get("media", ""))
        if data.get("media"):
            try:
                if (path.suffix.lower() not in MEDIA or not local_file(path)
                        or signature(path) != data.get("signature")):
                    warn(row, "本地素材位置或版本已改变，请重新准备，旧时间点暂不使用。")
                    continue
            except OSError:
                warn(row, "无法读取关联的本地素材。")
                continue
            if (row["video"] and path != Path(row["video"])
                    or not row["video"] and row["audio"] and path != Path(row["audio"])):
                warn(row, "发现另一版媒体，未合并不同版本的转写和截图。")
                continue
            if not row["video"] and not row["audio"]:
                row["video" if data.get("has_video") else "audio"] = str(path)
        if data.get("state") != "ready":
            warn(row, "准备工作未完成，可重新准备并复用已完成的片段。")
        if data.get("message"):
            warn(row, clean(data["message"], 160))
        trans = manifest.parent / "transcript.json"
        if existing(trans) and (not row["transcript"] or data.get("replace_empty")):
            row["transcript"] = str(trans)
        for frame in load(manifest.parent / "frames.json", []):
            if not isinstance(frame, dict) or not re.fullmatch(r"at_[0-9]+\.jpg", str(frame.get("file", ""))):
                continue
            img = manifest.parent / frame["file"]
            t = number(frame.get("pts"))
            if t is not None and existing(img):
                row["frames"].append([t, str(img)])
        row["frames"].sort(key=lambda f: f[0] or 0)
    for path in (STORE / "prepared").glob("*/subtitles.json"):
        key = path.parent.name
        if not ID.fullmatch(key):
            continue
        data = load(path, {})
        if data.get("id") != key:
            continue
        platform = "bili" if key.startswith("BV") else ("dy" if DY_ID.fullmatch(key) else "local")
        row = rows.setdefault(key, record(key, data.get("title"), platform, "新增"))
        if not row["restricted"] and not row["transcript"]:
            row["transcript"] = str(path)
            row["subtitles"] = True
            if row["title"] == key and data.get("title"):
                row["title"] = clean(data["title"], 140)
            warn(row, "时间轴来自导入的字幕。请结合片长、分 P 和画面核对。")


def attach_notes(rows):
    for path in sorted(NOTES.glob("*/*.md"), reverse=True):
        key = path.parent.name
        if key in rows:
            document(rows[key], "使用笔记", path)


def attach_samples(rows):
    for path in (STORE / "public_samples").glob("BV*/sample.json"):
        key = path.parent.name
        if not BV.fullmatch(key):
            continue
        sample = load(path, {})
        if sample.get("id") != key:
            continue
        start, end, limit = (number(sample.get(k)) for k in ("start", "end", "duration"))
        if None in (start, end, limit) or not 0 <= start < end <= min(26.2, limit):
            continue
        row = rows.setdefault(key, record(key, sample.get("title"), "bili", "公开片段"))
        if row["restricted"]:
            continue
        document(row, "作者简介", path.parent / "description.txt")
        if any(row[k] for k in ("video", "audio", "transcript", "frames", "sheets")):
            continue
        if row["title"] == key and sample.get("title"):
            row["title"] = clean(sample["title"], 200)
        if not row["author"]:
            row["author"] = clean(sample.get("author"), 55)
        row["stated"] = limit
        row["sample"] = dict(start=start, end=end, duration=limit)
        warn(row, f"只检查了公开开头 {start:g}–{end:g} 秒，全片 {limit:g} 秒。时间为播放器近似值，不能据此概括全片。")
        if sample.get("notice"):
            warn(row, clean(sample["notice"], 120))
        if sample.get("segments"):
            row["transcript"] = str(path)
        for i, t in enumerate(sample.get("frames", [])[:3]):
            frame = path.parent / f"shot{i}.jpg"
            second = number(t)
            if second is not None and start <= second <= end and existing(frame):
                row["frames"].append([second, str(frame)])


def parse_segments(path, row):
    if path.suffix == ".json":
        raw = load(path)
        if isinstance(raw, dict):
            if raw.get("id") and str(raw["id"]) != row["id"]:
                warn(row, "转写身份不一致，已跳过。")
                return []
            raw = raw.get("segments", [])
        if isinstance(raw, list):
            return raw
    lines = []
    for line in read(path).splitlines():
        m = re.match(r"\[ *([\d.]+) *- *([\d.]+) *\]\s*(.*)", line)
        point = re.match(r"(\d+):(\d{2})\s+(.*)", line)
        if m:
            lines.append(dict(start=m[1], end=m[2], text=m[3]))
        elif point:
            lines.append(dict(start=int(point[1])*60+int(point[2]), end=None, text=point[3]))
    return lines


def validate(row, raw):
    limit = row["audio_duration"] or row["duration"] or row["stated"]
    if limit is None and raw:
        warn(row, "缺少媒体时长，转写时间未验证。")
    elif not (row["duration"] or row["audio_duration"] or row.get("sample")) and raw:
        warn(row, "时间仅按清单检查，未核对本机媒体。")
    dropped, segments = row["dropped"], row["segments"]
    previous, repeats = "", 0
    for i, s in enumerate(raw, 1):
        if not isinstance(s, dict):
            dropped.append([i, "格式错误"])
            continue
        start, end = number(s.get("start")), number(s.get("end"))
        text = clean(s.get("text"))
        if not text or start is None or s.get("end") is not None and (end is None or end <= start):
            dropped.append([i, "时间或文字无效"])
        elif row.get("sample") and (start < row["sample"]["start"] or (end or start) > row["sample"]["end"]):
            dropped.append([i, "超出公开片段"])
        elif row["id"] in SKIP_TRANSCRIPTS:
            dropped.append([i, "历史已判为背景音乐误识别"])
        elif limit and (start >= limit or end is not None and end > limit):
            dropped.append([i, "完全片外" if start >= limit else "结尾越界"])
        else:
            repeat = previous == text
            repeats += int(repeat)
            segments.append([start, end, text, repeat])
            previous = text
    if repeats:
        warn(row, f"有 {repeats} 处相邻重复，保留时间，不重复计为佐证。")
    for reason, count in Counter(d[1] for d in dropped).items():
        warn(row, f"已隔离 {count} 段转写（{reason}）。")
    if raw and not segments:
        warn(row, "无可直接引用的转写。")
    if row["transcript"] and not raw:
        warn(row, "未读到有效转写，需查看原始材料。")


def collect_probes(rows, previous):
    cache = {}
    def inspect(file):
        try:
            path = Path(file)
            sig = signature(path)
            saved = previous.get(file)
            if saved and saved.get("sig") == sig and saved.get("media"):
                return file, saved
            return file, dict(sig=sig, media=probe(path))
        except OSError:
            return file, {"media": {}}

    paths = {r[k] for r in rows.values() for k in ("video", "audio") if r[k]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        cache.update(pool.map(inspect, sorted(paths)))
    for row in rows.values():
        vid, aud = (cache.get(row[k], {}).get("media", {}) for k in ("video", "audio"))
        if row["video"] and not vid.get("video"):
            if vid.get("audio") and not row["audio"]:
                row["audio"], aud = row["video"], vid
                warn(row, "本地文件只有音轨，未取得画面。")
            else:
                warn(row, "视频探测失败，画面不可用。")
            row["video"] = ""
        if row["audio"] and not aud.get("audio"):
            warn(row, "音轨探测失败。")
            row["audio"] = ""
        row["duration"] = vid.get("duration") or aud.get("duration")
        row["audio_duration"] = aud.get("duration") or vid.get("audio_duration")
        if row["frames"] and row["duration"]:
            valid = [[t, p] for t, p in row["frames"] if t is None or t < row["duration"]]
            if len(valid) < len(row["frames"]):
                warn(row, f"已略去 {len(row['frames']) - len(valid)} 张标时超出媒体范围的截图。")
                row["frames"] = valid
        if row["transcript"]:
            raw = parse_segments(Path(row["transcript"]), row)
            row["raw_count"] = len(raw)
            validate(row, raw)
        if row["source"] == "bili" and row["status"] == "partial":
            warn(row, "历史任务只做过部分检查。")
        if row["stated"] and row["duration"] and abs(row["stated"]-row["duration"]) > max(4, row["stated"]*.04):
            if row["parts"] == 1:
                old = next((p for k, p in row["docs"] if k == "旧报告"), None)
                mentioned = re.search(r"([2-9][0-9]*) 个分 *P", read(Path(old))[:900]) if old else None
                if mentioned:
                    row["parts"] = int(mentioned[1])
                    warn(row, f"旧报告注明共 {row['parts']} 个分 P，本地仅覆盖 P{row.get('page',1)}。")
            if row["parts"] == 1:
                warn(row, f"清单 {row['stated']:g} 秒与本机 {row['duration']:.2f} 秒不符，不能断定已覆盖全片。")
    return cache


def verified_facts(rows):
    for fact in load(APP / "复核记录.json", []):
        row = rows.get(fact["id"])
        if not row:
            continue
        found = next(((i, p) for i, (t, p) in enumerate(row["frames"])
                      if t == fact["sample"] and digest(Path(p)) == fact["sha256"]), None)
        if not found:
            warn(row, "历史复核帧已变更或缺失，本次不采用复核内容。")
            continue
        row["facts"].append(dict(time=fact.get("pts", fact["sample"]),
                                 frame=found[0], text=fact["text"],
                                 verified_pts="pts" in fact, sha256=fact["sha256"]))
        if fact.get("warning"):
            warn(row, fact["warning"])


def status(row):
    if row["restricted"]:
        return "受限"
    if row.get("sample"):
        return "公开片段"
    if row["kind"] == "guide":
        return "手册"
    if row["video"]:
        return "本地视频"
    if row["audio"]:
        return "本地音频"
    if row["kind"] == "note" and (row["frames"] or row["sheets"]):
        return "本地图文"
    if row.get("subtitles") and row["segments"]:
        return "本地字幕"
    if row["segments"] or row["frames"] or row["sheets"]:
        return "有片段"
    if any(k == "图文" for k, _ in row["docs"]):
        return "图文正文"
    if row["docs"]:
        return "仅笔记" if not row["excerpts"] else "仅摘录"
    if row.get("dy_order") and row["title"] == row["id"]:
        return "仅编号"
    return "仅目录"


def prose(row):
    """Extract searchable text, retaining line numbers, never interpret it as markup."""
    if row["restricted"]:
        return
    def frame_label(match):
        label, key, us = match.groups()
        # Keep the visible text. Only mark matching references for the local frame viewer.
        if key == row["id"] and label.split(" ", 1)[0] == timestamp(int(us) / 1_000_000):
            return "[" + label + "]"
        return label

    for i, (kind, filename) in enumerate(row["docs"]):
        if kind in {"覆盖记录", "Bridge 覆盖记录", "拼图索引"}:
            continue
        if kind == "批次摘录":
            lines = [(n, s) for n, s, p in row["excerpts"] if p == filename]
        else:
            lines = enumerate(read(Path(filename)).splitlines(), 1)
        for n, line in lines:
            if kind == "使用笔记":
                line = NOTE_FRAME.sub(frame_label, line)
            s = clean(line, 24000 if kind == "使用笔记" else 1300)
            if s and not re.fullmatch(r"[-| :#*_+=]+", s):
                yield [i, n, s]


def build(persist=True):
    info = {"version": VERSION, "built": datetime.now().isoformat(timespec="seconds")}
    rows = {}
    bili_catalog(rows, info)
    dy_catalog(rows, info)
    add_guides(rows)
    info["public_revision"] = attach_public(rows)
    attach_local(rows)
    import douyin
    info["dy_revision"] = douyin.attach(rows)
    attach_notes(rows)
    attach_samples(rows)
    if not rows and load(INDEX, {}, 100_000_000).get("rows"):
        raise WatchError("这次没有找到本机收藏目录。未覆盖已有快照。")
    cache = collect_probes(rows, load(STORE / "probe.json", {}))
    verified_facts(rows)
    for row in rows.values():
        row["lines"] = list(prose(row))
        row["subtitles"] = bool(row.get("subtitles"))
        row["label"] = status(row)
        row["usable"] = bool(row["video"] or row["audio"] or row["segments"] or
                             row["frames"] or row["sheets"]) and not row["restricted"]
        row["noted"] = any(k in ("使用笔记", "旧笔记", "旧报告") for k, _ in row["docs"])
    info["counts"] = dict(Counter(r["source"] for r in rows.values()))
    info["favorites"] = dict(Counter(r["source"] for r in rows.values() if r["group"] == "收藏"))
    info["dy_favorites"] = sum(r["source"] == "dy" and (r["group"] == "收藏" or bool(r.get("dy_order")))
                               for r in rows.values())
    info["public"] = sum(bool(r.get("public_order")) for r in rows.values())
    info["updates"] = sum(bool(r.get("new_order")) for r in rows.values())
    info["available"] = sum(r["usable"] for r in rows.values())
    info["queued"] = sum(bool(r.get("queued")) for r in rows.values())
    info["notes"] = sum(any(k == "使用笔记" for k, _ in r["docs"]) for r in rows.values())
    result = dict(info=info, rows=rows)
    if persist:
        dump(STORE / "probe.json", cache)
        dump(INDEX, result)
    return result


def snapshot(refresh=False):
    data = {} if refresh else load(INDEX, {}, 100_000_000)
    if not isinstance(data.get("rows"), dict) or data.get("info", {}).get("version") != VERSION:
        return build()
    return data
