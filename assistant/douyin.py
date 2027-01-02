"""Additive Douyin favorites. Account access and offline imports are separate actions."""
from __future__ import annotations

from datetime import datetime
import http.client
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlsplit

import common as c
from common import WatchError
from catalog import clean, record, SECRET

MAX_ITEMS = 2000
MAX_SAVED = 10000
URL = re.compile(r"https?://[^\s，。！？、<>\"'（）\[\]]+", re.I)
SHORT = re.compile(r"(?i)\bv\.douyin\.com/")
HOSTS = {"douyin.com", "www.douyin.com", "m.douyin.com", "www.iesdouyin.com", "iesdouyin.com"}


def location():
    return c.STORE / "douyin.json"


def from_file(name=""):
    """Use an explicit local file or one unambiguous inbox file. Never scan the account."""
    if name:
        path = Path(name).absolute()
    else:
        paths = [c.INBOX / ("抖音收藏" + ext) for ext in (".txt", ".json")]
        files = [p for p in paths if c.confined(p, c.APP) and p.is_file()]
        if len(files) != 1:
            raise WatchError("请指定一份清单，或在待看目录放一份「抖音收藏.txt」或「抖音收藏.json」。未访问账号。")
        path = files[0]
    if path.suffix.lower() not in (".txt", ".json") or not c.local_file(path):
        raise WatchError("请选择非空的本机 TXT 或 JSON 清单。")
    with path.open("rb") as f:
        data = f.read(c.MAX_FILE + 1)
    if len(data) > c.MAX_FILE:
        raise WatchError("单份清单请控制在 8 MiB 内。")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        raise WatchError("请将清单保存为 UTF-8。") from None


def work_link(value):
    try:
        u = urlsplit(value)
        if u.scheme not in ("https", "http") or u.netloc.lower() not in HOSTS:
            return None
        work = re.fullmatch(r"/(?:share/)?(video|note)/([0-9]{16,20})/?", u.path)
        modal = parse_qs(u.query, keep_blank_values=True, max_num_fields=100).get("modal_id")
        if modal is not None:
            if len(modal) != 1 or not c.DY_ID.fullmatch(modal[0]) or work and work[2] != modal[0]:
                return None
            if not work:
                return modal[0], "video"
        if work:
            return work[2], work[1]
    except ValueError:
        pass
    return None


def resolve_share(code, timeout):
    """Ask the short-link service for a single redirect. Never open its destination."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", code):
        raise WatchError("无法识别这条抖音短链。")
    conn = http.client.HTTPSConnection("v.douyin.com", timeout=timeout)
    try:
        conn.request("GET", "/" + code + "/", headers={"Connection": "close"})
        with conn.getresponse() as response:
            target = response.getheader("Location", "")
            if response.status in (301, 302, 303, 307, 308) and len(target) <= 4096:
                pair = work_link(target)
                if pair:
                    return c.public_url(*pair)
    except (OSError, http.client.HTTPException, ValueError):
        raise WatchError("短链暂时无法连接。请复制浏览器地址栏中的完整作品链接，原清单已保留。") from None
    finally:
        conn.close()
    raise WatchError("短链未直接指向可识别的抖音作品。请用完整作品链接，原清单已保留。")


def expand_shares(text):
    """Only expand explicitly submitted text. No background checks or saved link replay."""
    if not isinstance(text, str) or len(text) > 24000 or text.lstrip().startswith(("{", "[")) or SECRET.search(text):
        raise WatchError("请只粘贴抖音分享文字，每次最多 24000 字。")
    codes = {}
    for raw in URL.findall(text):
        # Drop optional tracking parameters and never pass the user-provided URL to an HTTP client.
        link = raw.rstrip(".,!;)")
        m = re.fullmatch(r"https://v\.douyin\.com/([A-Za-z0-9_-]{4,64})/?(?:[?#][^\s]*)?", link, re.I | re.ASCII)
        if m:
            codes[link] = m[1]
        elif not work_link(link):
            raise WatchError("请只粘贴抖音作品链接。")
    unique = list(dict.fromkeys(codes.values()))
    if not 1 <= len(unique) <= 10:
        raise WatchError("一次可手动展开 1 至 10 条抖音短链。")
    end = time.monotonic() + 25
    resolved = {}
    for code in unique:
        remaining = end - time.monotonic()
        if remaining <= 0:
            raise WatchError("展开短链超时，请分批导入。原清单已保留。")
        resolved[code] = resolve_share(code, min(6, remaining))

    def substitute(match):
        link = match[0].rstrip(".,!;)")
        return resolved[codes[link]] if link in codes else match[0]
    return URL.sub(substitute, text)


def parse(text):
    if not isinstance(text, str) or len(text.encode("utf-8", errors="replace")) > c.MAX_FILE:
        raise WatchError("请提供不超过 8 MiB 的文字或 JSON 清单。")
    text = text.lstrip("\ufeff").strip()
    if not text or "\x00" in text:
        raise WatchError("请先粘贴抖音作品链接或选择清单。")
    found = {}
    count = 0

    def add(key, kind, title="", author=""):
        nonlocal count
        if not c.DY_ID.fullmatch(key) or kind not in ("video", "note"):
            raise WatchError("清单里有无效的作品编号或类型，请核对。")
        count += 1
        if count > MAX_ITEMS:
            raise WatchError("一次最多核对 2000 条，请拆成多份。")
        entry = found.setdefault(key, dict(title="", author="", kind=kind))
        if kind == "note":
            entry["kind"] = kind
        for field, val, limit in (("title", title, 200), ("author", author, 55)):
            if isinstance(val, str) and not entry[field]:
                entry[field] = clean(val.encode("utf-8", "replace").decode("utf-8"), limit)

    def line(value):
        value = value.strip()
        if not value:
            return
        if SHORT.search(value):
            raise WatchError("清单含抖音短链。请在浏览器打开，复制地址栏中的完整作品链接。整批尚未写入。")
        if SECRET.search(value):
            raise WatchError("请只提交作品链接或编号，移除账号资料。")
        number = re.fullmatch(r"([0-9]{16,20})(?:\s+(.+))?", value)
        if number and not URL.search(value):
            add(number[1], "video", number[2])
            return
        links = URL.findall(value)
        for link in links:
            pair = work_link(link.rstrip(".,!;)"))
            if not pair:
                raise WatchError("请只粘贴抖音视频或图文的完整链接。个人主页和合集无法代替收藏清单。")
            title = value.partition("\t")[2] if len(links) == 1 and value.startswith(link + "\t") else ""
            if not title and len(links) == 1 and "的作品】" in value:
                title = value.split("的作品】", 1)[1].partition(link)[0].strip()
            add(*pair, title)
        if not links and not re.fullmatch(r"复制(?:此)?链接[，, ]*打开抖音(?:搜索)?[，, ]*(?:直接)?观看[！!。]?", value):
            raise WatchError("有一行缺少有效作品链接或编号，请检查清单。")

    if text.startswith(("{", "[")) and not re.match(r"^\[[^\n]*?\]\(https?://", text):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            raise WatchError("JSON 清单不完整，请检查文件。") from None
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise WatchError("请选择至多 2000 项的作品数组或含 items 的收藏清单。")
        for item in items:
            if isinstance(item, (str, int)):
                line(str(item))
            elif isinstance(item, dict):
                key = str(item.get("id", item.get("aweme_id", "")))
                url = item.get("url")
                pair = work_link(url) if isinstance(url, str) else None
                if url not in (None, "") and not pair:
                    raise WatchError("清单中的 url 需要是抖音作品的完整链接。")
                if pair and key and pair[0] != key:
                    raise WatchError("清单中的作品链接与编号不一致。")
                add(key or (pair[0] if pair else ""), item.get("type", item.get("kind", pair[1] if pair else "video")),
                    item.get("title") or item.get("desc"), item.get("author"))
            else:
                raise WatchError("清单应包含作品编号、链接或作品记录。")
    else:
        for value in text.splitlines():
            line(value)
    if not found:
        raise WatchError("未读到抖音作品，保留原记录。")
    return found


def state():
    if not location().exists():
        return {}
    data = c.load(location(), {})
    try:
        entries, batches = data["entries"], data["batches"]
        if not isinstance(entries, dict) or len(entries) > MAX_SAVED or not isinstance(batches, dict):
            raise ValueError
        if not entries and (data.get("channel") != "account" or data.get("inspected") != 0):
            raise ValueError
        if data.get("channel", "file") not in ("file", "account") or not isinstance(data.get("coverage", ""), str):
            raise ValueError
        if type(data.get("through", 0)) is not int or not 0 <= data.get("through", 0) < 2**63:
            raise ValueError
        if "binding" in data and not re.fullmatch("[0-9a-f]{64}", data["binding"]):
            raise ValueError
        resume = data.get("resume")
        if resume is not None and (not isinstance(resume, list) or len(resume) != 3 or
                any(type(n) is not int for n in resume) or not 0 < resume[0] < resume[1] < resume[2] < 2**63):
            raise ValueError
        for k, v in entries.items():
            if (not c.DY_ID.fullmatch(k) or not isinstance(v, dict) or v["kind"] not in ("video", "note")
                    or not all(isinstance(v[f], str) for f in ("author", "title"))):
                raise ValueError
        datetime.fromisoformat(data["checked"])
        datetime.fromisoformat(data["revision"])
        for stamp, keys in batches.items():
            datetime.fromisoformat(stamp)
            if not isinstance(keys, list) or not keys or any(k not in entries for k in keys):
                raise ValueError
        if (not all(type(data[k]) is int for k in ("inspected", "added"))
                or not 0 <= data["added"] <= data["inspected"] <= MAX_ITEMS):
            raise ValueError
        last = next(reversed(batches), "")
        return dict(data, lastChange=last, updates=batches.get(last, []))
    except (TypeError, KeyError, ValueError):
        raise WatchError("抖音清单记录异常。请保留 douyin.json 并检查备份，未覆盖原记录。") from None


def summary(feed):
    return dict(configured=bool(feed), auto=False, checked=feed.get("checked", ""),
                channel=feed.get("channel", "file"), coverage=feed.get("coverage", ""),
                inspected=feed.get("inspected", 0), added=feed.get("added", 0),
                updates=len(feed.get("updates", [])), lastChange=feed.get("lastChange", ""))


def attach(rows):
    feed = state()
    latest = {k: i for i, k in enumerate(feed.get("updates", []), 1)}
    for i, (k, item) in enumerate(feed.get("entries", {}).items(), 1):
        row = rows.setdefault(k, record(k, item["title"], "dy", "抖音收藏", kind=item["kind"]))
        if row["group"] == "新增" and row.get("queued"):
            row["group"] = "抖音收藏"
        if not row["restricted"]:
            if row["title"] == k and item["title"]:
                row["title"] = clean(item["title"], 200) or k
            if not row["author"]:
                row["author"] = clean(item["author"], 55)
            if item["kind"] == "note" and not row["video"]:
                row["kind"] = "note"
        row["dy_order"] = i
        row["dy_new_order"] = latest.get(k)
    return feed.get("revision")


def sync(text, *, resolve_shares=False):
    """Only mark previously unknown favorites. Absence from a partial list never deletes anything."""
    from actions import writer
    batch = parse(expand_shares(text) if resolve_shares else text)
    with writer():
        return _merge(batch, state(), online=resolve_shares)


def sync_account(*, confirm=False):
    """One explicit user request, serialized with CLI and viewer writes. No background work."""
    import dy_client
    import dy_account
    from actions import writer
    with writer(timeout=1):
        old = state()
        auth = dy_client.login(confirm, identify=True)
        if auth["status"] == "pending":
            return auth
        if old.get("binding") and old["binding"] != auth.get("binding"):
            raise WatchError("这次扫码的账号与上次不同。请先退出授权，再用原账号扫码。未合并收藏。")
        try:
            batch, metadata = dy_account.read_recent(old)
        except dy_client.LoginRequired:
            fresh = dy_client.login(identify=True, renew=True)
            if fresh["status"] == "pending":
                return fresh
            raise
        metadata["binding"] = auth["binding"]
        return _merge(batch, old, online=True, account=metadata)


def _merge(batch, old, *, online, account=None):
    from catalog import snapshot
    current = snapshot()
    rows = current["rows"]
    known = old.get("entries", {})
    added = [k for k in batch if k not in known and rows.get(k, {}).get("group") not in ("收藏", "历史")]
    entries = {}
    for key, item in batch.items():
        prior = known.get(key, {})
        entries[key] = dict(title=item["title"] or prior.get("title", ""),
                            author=item["author"] or prior.get("author", ""),
                            kind="note" if "note" in (item["kind"], prior.get("kind")) else "video")
    entries = {**entries, **{k: v for k, v in known.items() if k not in batch}}
    now = datetime.now().isoformat(timespec="microseconds")
    batches = dict(old.get("batches", {}))
    if added:
        batches[now] = added
    # If a previous run stopped between the two atomic writes, retry the index build too.
    changed = (not old or entries != known or list(entries) != list(known) or
               current["info"].get("dy_revision") != old.get("revision"))
    data = dict(entries=entries, batches=batches, checked=now, inspected=len(batch), added=len(added),
                through=old.get("through", 0), channel="file", coverage="",
                revision=now if changed else old["revision"])
    if account is not None:
        data.update(channel="account", through=account["through"], coverage=account["coverage"],
                    binding=account["binding"])
    elif old.get("binding"):
        data["binding"] = old["binding"]
    resume = (account if account is not None else old).get("resume")
    if resume:
        data["resume"] = resume
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(entries) > MAX_SAVED or len(raw) > c.MAX_FILE:
        raise WatchError("已达到抖音本机清单上限，保留原记录。")
    c.guard(len(raw) + 10_000_000)
    previous = location().read_bytes() if old else None
    c.atomic(location(), raw)
    try:
        if changed:
            snapshot(True)
    except BaseException:
        if previous is None:
            location().unlink(missing_ok=True)
        else:
            c.atomic(location(), previous)
        raise
    result = summary(state())
    return dict(result, changed=changed, ids=added[:20], source="dy", online=online)
