"""Prepare only selected local materials. Network and model downloads are disabled."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

from common import (APP, CREATE_FLAGS, ID, IMAGES, INBOX, MEDIA, RUNTIME, SKIP_TRANSCRIPTS, STORE,
                    WatchError, atomic, confined, digest, dump, existing, ff_input, guard,
                    identity, load, local_file, number, probe, signature, timestamp)
from search import get_row, key_for, require_key
from subtitles import EXTENSIONS, read_cues

CHUNK = 180
MAX_DURATION = 4 * 3600
MAX_SAMPLES = 180
MAX_PICTURES = 60
SCALE = r"scale=w=min(iw\,1440):h=min(ih\,1600):force_original_aspect_ratio=decrease"
PTS = re.compile(rb"\bn:\s*0\s+pts:\s*-?\d+\s+pts_time:\s*([0-9.eE+-]+)")


def ff(args, timeout=70):
    try:
        return subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", *args],
                              capture_output=True, timeout=timeout, creationflags=CREATE_FLAGS,
                              check=True)
    except FileNotFoundError:
        raise WatchError("找不到 FFmpeg，请检查本机安装。")
    except (OSError, subprocess.SubprocessError):
        raise WatchError("本地媒体无法解码或处理超时，请检查文件。")


def sample(path, seconds):
    run = ff(["-loglevel", "info", "-ss", f"{seconds:.6f}", "-copyts", "-start_at_zero",
              *ff_input(path), "-map", "0:V:0", "-vf", "showinfo,"+SCALE,
              "-frames:v", "1", "-an", "-q:v", "3", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"])
    match = PTS.search(run.stderr)
    pts = number(match[1]) if match else None
    if (pts is None or not run.stdout.startswith(b"\xff\xd8") or
            len(run.stdout) > 6_000_000 or pts < seconds - .15):
        raise WatchError("这个时间没有可解码的画面，请往前选一点。")
    return pts, run.stdout


def picture(path):
    # The inbox accepts individual still images, never an image sequence pattern.
    if path.stat().st_size > 50_000_000:
        raise WatchError("单张图片超过 50 MB，请先缩小。")
    run = ff(["-v", "error", "-protocol_whitelist", "file", "-f", "image2",
              "-pattern_type", "none", "-i", str(path), "-vf", SCALE,
              "-frames:v", "1", "-q:v", "2", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"])
    if not run.stdout.startswith(b"\xff\xd8") or len(run.stdout) > 6_000_000:
        raise WatchError("图片未能解码，请使用 JPG、PNG 或 WebP。")
    return run.stdout


def model_path():
    if os.environ.get("VIDEOATLAS_MODEL"):
        py = Path(os.environ.get("VIDEOATLAS_ASR_PYTHON") or sys.executable)
        model = Path(os.environ["VIDEOATLAS_MODEL"])
        if py.is_file() and all((model / name).is_file() for name in ("model.bin", "tokenizer.json", "config.json")):
            return py, model
        raise WatchError("请核对本机转写环境和模型目录。未尝试下载。")
    py = RUNTIME / "venv" / "Scripts" / "python.exe"
    if not py.is_file():
        raise WatchError("未找到本地转写环境，仍可使用已有画面。")
    for size in ("small", "medium"):
        folder = RUNTIME / "hf" / "hub" / ("models--Systran--faster-whisper-"+size) / "snapshots"
        for sub in sorted(folder.glob("*")):
            if all((sub / name).is_file() for name in ("model.bin", "tokenizer.json", "config.json")):
                return py, sub
    raise WatchError("离线模型缺失，未尝试下载。请提供字幕或先用画面。")


def speech(path, start, length):
    py, model = model_path()
    run = ff(["-v", "error", "-ss", str(start), *ff_input(path), "-t", str(length),
              "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"])
    if not run.stdout:
        raise WatchError("没有可解码音轨，已保留之前的结果。")
    tmp = STORE / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               HF_HOME=str(RUNTIME / "hf"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HF_HUB_DISABLE_TELEMETRY="1", XDG_CACHE_HOME=str(tmp),
               TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), NUMBA_CACHE_DIR=str(tmp))
    try:
        proc = subprocess.run([str(py), "-B", "-X", "utf8", str(APP / "asr_worker.py"),
                               str(model), str(start)], input=run.stdout,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                              timeout=720, creationflags=CREATE_FLAGS, check=True)
        data = json.loads(proc.stdout)
        if not isinstance(data.get("segments"), list):
            raise ValueError
        return data
    except (subprocess.SubprocessError, ValueError, OSError):
        raise WatchError("本机离线转写失败或超时。画面和已完成片段保留，再试可续接。")


def filename_key(path):
    stem = path.stem
    if re.match(r"^BV[a-zA-Z0-9]{10}[-_ .]*[pP](?:0|[0-9]{6})", stem):
        raise WatchError("文件名中的分 P 无效。请检查分集编号。")
    m = re.match(r"^(BV[a-zA-Z0-9]{10})(?:[-_ .]*[pP]([1-9][0-9]{0,4}))?(?:[-_ .【(]|$)", stem)
    if m:
        return identity(m[1]+("-p"+m[2] if m[2] else ""))
    m = re.match(r"^([0-9]{16,20})(?:[-_ .【(]|$)", stem)
    return m[1] if m else None


def local_key(files):
    # Re-adding a renamed file reuses the same entry.
    h = hashlib.sha256()
    for path in files:
        h.update(bytes.fromhex(digest(path)))
    return "local-"+h.hexdigest()[:24]


def inbox_files():
    if not confined(INBOX, APP):
        raise WatchError("待看目录必须位于项目内。")
    INBOX.mkdir(parents=True, exist_ok=True)
    return [f for f in sorted(INBOX.iterdir()) if confined(f, INBOX) and not f.is_symlink()
            and (f.is_file() and f.suffix.lower() in MEDIA | IMAGES | EXTENSIONS or f.is_dir() and
                 any(p.is_file() and p.suffix.lower() in IMAGES for p in f.iterdir()))]


def own_folder(key):
    if not ID.fullmatch(key):
        raise WatchError("编号不可用。")
    folder = STORE / "prepared" / key
    if not confined(folder, STORE):
        raise WatchError("素材缓存目录不在本机工作区内。")
    return folder


def prepare_images(data, path, explicit=None):
    files = [path] if path.is_file() else sorted(
        [p for p in path.iterdir() if p.suffix.lower() in IMAGES and confined(p, path)],
        key=lambda p: [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", p.name)])
    if not (1 <= len(files) <= MAX_PICTURES and all(local_file(p) for p in files)):
        raise WatchError(f"图文文件夹应有 1 到 {MAX_PICTURES} 张本地图片。")
    fingerprint = local_key(files)
    key = explicit or filename_key(path) or fingerprint
    folder = own_folder(key)
    old = load(folder / "source.json", {})
    if old:
        if old.get("fingerprint") != fingerprint:
            raise WatchError("这个编号已有其他素材。请用不带编号的文件夹另存一版。")
        if old.get("images") and all(existing(folder / i["file"]) for i in old["images"]):
            return dict(id=key, reused=True, pictures=len(files))
    row = data["rows"].get(key)
    if row and (row["restricted"] or not old and row["usable"]):
        raise WatchError("这个编号受限或已有素材，未混合不同来源。")
    images = []
    for i, pic in enumerate(files):
        name = f"img_{i:03d}.jpg"
        atomic(folder / name, picture(pic))
        images.append(dict(file=name, sha256=digest(pic)))
    dump(folder / "source.json", dict(id=key, title=path.stem, state="ready",
                                      images=images, fingerprint=fingerprint))
    return dict(id=key, pictures=len(files), reused=False)


def prepare_subtitle(data, path, explicit, limit=None):
    cues = read_cues(path)
    key = explicit or filename_key(path) or local_key([path])
    folder = own_folder(key)
    row = data["rows"].get(key)
    if row and (row["restricted"] or row["kind"] != "video"):
        raise WatchError("该作品受限或没有视频时间轴，未关联字幕。")
    target = folder / "subtitles.json"
    old = load(target, {})
    if old and old.get("sha256") != digest(path):
        raise WatchError("这个编号已有另一份字幕，请将新版不带编号单独导入。")
    if old or row and row["segments"] and not row.get("sample"):
        return dict(id=key, reused=True, segments=len(old.get("segments", [])) if old else len(row["segments"]))
    limit = limit or ((row["audio_duration"] or row["duration"] or row["stated"]) if row else None)
    if limit and not any(s["end"] <= limit for s in cues):
        raise WatchError("所选字幕全部超出片长，请核对分集和版本。")
    from catalog import clean
    for s in cues:
        s["text"] = clean(s["text"])
    cues = [s for s in cues if s["text"]]
    if not cues:
        raise WatchError("没有可安全读取的字幕文字。")
    dump(target, dict(id=key, title=clean(path.stem), sha256=digest(path), segments=cues))
    return dict(id=key, reused=False, segments=len(cues))


def resolve_item(data, value, explicit=None):
    key = key_for(str(value))
    if key:
        row = get_row(data, key)
        if row["restricted"]:
            raise WatchError("历史记录标记访问受限，没有读取媒体。")
        if not row["video"] and not row["audio"]:
            if row["frames"] or row["sheets"] or row["segments"]:
                return key, None, row
            raise WatchError("本机只有目录或文字。请提供该作品的本地音视频或图文。")
        return key, Path(row["video"] or row["audio"]), row
    if "://" in str(value):
        require_key(str(value))
    path = Path(value).absolute()
    if (str(path).startswith(("\\\\", "//")) or str(path.resolve()).startswith(("\\\\", "//"))
            or not (local_file(path) or path.is_dir())):
        raise WatchError("未找到非空的本地文件。请检查名称和磁盘。")
    if path.is_dir() or path.suffix.lower() in IMAGES:
        return None, path, None
    if path.suffix.lower() not in MEDIA:
        raise WatchError("不支持这种文件。请使用常见音视频或图片。")
    # Dragging an old video.mp4 should reuse its platform ID as well as its ASR.
    known = next((key for key, row in data["rows"].items()
                  if any(row.get(k) and Path(row[k]) == path for k in ("video", "audio"))), None)
    if known and explicit and explicit != known:
        raise WatchError("此文件已经绑定到另一个作品编号，请先核对分 P。")
    key = explicit or known or filename_key(path) or local_key([path])
    row = data["rows"].get(key)
    if row and row["restricted"]:
        raise WatchError("条目标记访问受限。未连接本地文件。")
    if row and (row["video"] or row["audio"]):
        other = Path(row["video"] or row["audio"])
        if known:
            path = other
        elif other != path and local_file(other):
            if path.stat().st_size != other.stat().st_size or digest(other) != digest(path):
                raise WatchError("同一编号已有不同版本。请用不带编号的文件名另存一条。")
            path = other
        elif other != path and not load(own_folder(key) / "source.json", {}).get("fingerprint"):
            raise WatchError("旧媒体位置已经变化，请刷新本机索引再添加。")
    return key, path, row


def prepare(data, value, *, explicit=None, visuals_only=False, at=None, subtitle=None, progress=lambda msg: None):
    guard(8_000_000)
    if explicit:
        explicit = require_key(explicit)
        if not ID.fullmatch(explicit) or key_for(str(value)):
            raise WatchError("请为本地文件指定一个作品编号。")
    if "://" not in str(value) and Path(value).suffix.lower() in EXTENSIONS:
        if at is not None:
            raise WatchError("仅有字幕，不能截取画面。")
        return prepare_subtitle(data, Path(value).absolute(), explicit)
    key, path, row = resolve_item(data, value, explicit)
    if key is None:
        if at is not None:
            raise WatchError("图片没有视频时间轴。")
        return prepare_images(data, path, explicit)
    if path is None:
        if at is not None:
            raise WatchError("这条图文或截图没有本地视频。")
        return dict(id=key, reused=True, pictures=len(row["frames"]))
    if row and row.get("sample"):
        # A full local recording always has its own source and speech timeline.
        row = dict(row, segments=[], frames=[], transcript="")
    if not local_file(path) or path.suffix.lower() not in MEDIA:
        raise WatchError("找不到有效媒体文件。")
    meta = probe(path)
    duration = meta.get("duration")
    if not duration or not (meta.get("video") or meta.get("audio")):
        raise WatchError("本地文件无法探测到音视频轨道，未写入索引。")
    if duration > MAX_DURATION and at is None:
        raise WatchError("这条超过 4 小时，请用指定时间补帧或先分段。")
    if at is not None and (not meta.get("video") or not 0 <= at < duration):
        raise WatchError("当前素材没有视频轨，或选取的时间在片外。")
    if row and row.get("stated") and not (row["video"] or row["audio"]):
        if abs(row["stated"]-duration) > max(4, .04*duration) and row["parts"] == 1:
            raise WatchError("本地时长与该编号不符。请核对分 P 或用不带编号的文件名另存。")
    folder = own_folder(key)
    src = folder / "source.json"
    sig = signature(path)
    old = load(src, {})
    moved = bool(old and (old.get("media") != str(path) or old.get("signature") != sig))
    if moved:
        if (old.get("images") or old.get("fingerprint") != local_key([path])):
            raise WatchError("检测到另一版素材。原证据已保留，请换不带编号的文件名添加。")
    frames = load(folder / "frames.json", [])
    frames = [x for x in frames if isinstance(x, dict) and
              re.fullmatch(r"at_\d+\.jpg", x.get("file", "")) and existing(folder / x["file"])]
    info = dict(id=key, title=row["title"] if row and row["title"] != key else path.stem,
                media=str(path), signature=sig, duration=duration, has_video=bool(meta["video"]),
                state="preparing", replace_empty=bool(old.get("replace_empty")))
    if old.get("fingerprint"):
        info["fingerprint"] = old["fingerprint"]
    elif not row or not (row["video"] or row["audio"]):
        info["fingerprint"] = key if key.startswith("local-") and not explicit else local_key([path])
    sidecar = None
    if subtitle:
        sidecar = prepare_subtitle(data, subtitle.absolute(), key, duration)
    has_asr = bool(row and row["segments"] or sidecar or existing(folder / "subtitles.json"))
    existing_frames = len(row["frames"]) if row else 0
    requested = []
    if at is not None:
        requested = [at]
    elif meta["video"] and not (row and (row["sheets"] or existing_frames > len(frames))):
        count = max(1, min(24, math.ceil(duration / 8)))
        requested = [round((i+.35)*duration/count, 6) for i in range(count)]
    already = {f["file"] for f in frames}
    new = [t for t in requested if f"at_{round(t*1_000_000)}.jpg" not in already]
    if len(frames)+len(new)>MAX_SAMPLES:
        raise WatchError("该作品已达 180 张新增截图上限，请先复用已抽取的画面。")
    should_asr = (at is None and not visuals_only and not has_asr and meta["audio"]
                  and key not in SKIP_TRANSCRIPTS)
    if (row and (row["video"] or row["audio"]) and not moved and not new and not should_asr
            and (not sidecar or sidecar["reused"]) and (not old or old.get("state") == "ready")):
        return dict(id=key, reused=True, frames=existing_frames, segments=len(row["segments"]))
    dump(src, info)
    created = []
    try:
        for t in new:
            progress(f"取画面 {timestamp(t)}")
            pts, image = sample(path, t)
            name = f"at_{round(t*1_000_000)}.jpg"
            atomic(folder / name, image)
            entry = dict(time=t, pts=pts, file=name)
            frames.append(entry)
            created.append(dict(time=t, pts=pts, file=str(folder / name)))
            dump(folder / "frames.json", frames)
        count = sidecar["segments"] if sidecar else len(row["segments"]) if row else 0
        if should_asr:
            segments = []
            audio_len = meta.get("audio_duration") or duration
            n = math.ceil(audio_len/CHUNK)
            for i in range(n):
                start = i*CHUNK
                part = folder / f"speech_{i:04d}.json"
                result = load(part, {})
                if not isinstance(result.get("segments"), list):
                    progress(f"本机离线转写 {i+1}/{n}")
                    result = speech(path, start, min(CHUNK, audio_len-start))
                    dump(part, result)
                segments.extend(result["segments"])
            dump(folder / "transcript.json", dict(id=key, segments=segments))
            count = len(segments)
            info["replace_empty"] = True
            if not segments:
                info["message"] = "离线识别没有得到可用语音，请看画面或补充字幕。"
        if signature(path) != sig:
            raise WatchError("处理时素材被改动，请保留旧版后另存文件再试。")
        info["state"] = "ready"
        dump(src, info)
        return dict(id=key, reused=False, added=created,
                    duration=duration, segments=count, message=info.get("message",""))
    except WatchError as e:
        info.update(state="partial", message=str(e))
        dump(src, info)
        raise
