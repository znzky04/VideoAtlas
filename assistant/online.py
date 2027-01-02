"""Anonymous access to an explicitly selected public folder or a submitted search."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, quote, urlsplit

import common as c
from common import WatchError
from catalog import SECRET, clean

SITES = {"bili": "B 站", "dy": "抖音"}
ERRORS = {
    "verify": "网站要求验证，已停止。可以去站内看，或交给 AI 查找可公开访问的作品页。",
    "runtime": "未找到可用的 Chromium 或 Playwright。请查看安装说明，或复制检索任务交给 AI。",
    "identity": "公开页没有显示指定的收藏夹及创建者。请核对链接，保留上次记录。",
    "range": "公开页没有显示可核对的总数，或收藏超过本次 2000 项上限。",
    "changed": "读取期间列表发生变化，请稍后再试。原记录已保留。",
    "unavailable": "公开页未显示可读作品，可能需登录、验证或暂时不可用。",
    "network": "公开页连接失败或超时，请稍后再试。",
}


def folder_id(value):
    if not isinstance(value, str) or len(value) > 1500:
        raise WatchError("请提供 B 站公开收藏夹的完整链接。")
    value = value.strip()
    md = re.fullmatch(r"\[[^\]\n]*\]\((https://[^)\s]+)\)", value)
    try:
        u = urlsplit(md[1] if md else value)
        params = parse_qs(u.query, keep_blank_values=True, max_num_fields=25)
        owner = re.fullmatch(r"/([1-9]\d{0,18})/favlist/?", u.path, flags=re.ASCII)
        ids = params.get("fid", [])
        if (u.scheme == "https" and u.netloc == "space.bilibili.com" and owner
                and len(ids) == 1 and re.fullmatch(r"[1-9][0-9]{1,18}", ids[0])
                and params.get("ftype", ["create"]) == ["create"]):
            return {"owner": owner[1], "fid": ids[0]}
    except ValueError:
        pass
    raise WatchError("仅支持 B 站个人空间中带 fid 的公开自建收藏夹链接。请勿粘贴账号资料。")


def folder_link(cfg):
    return f"https://space.bilibili.com/{cfg['owner']}/favlist?fid={cfg['fid']}&ftype=create"


def keyword(q):
    if (not isinstance(q, str) or not 1 <= len(q.strip()) <= 90 or SECRET.search(q)
            or re.search(r"[\x00-\x1f\x7f]|://|[\\/]|[\w.-]+@[\w.-]+", q)
            or not re.search(r"\w", q)):
        raise WatchError("只填 1 至 90 字公开关键词，不要传网址、文件路径或私人信息。")
    return " ".join(q.split())


def read_public(payload):
    c.guard(90_000_000)
    tmp = c.STORE / "tmp"
    if not c.confined(tmp, c.STORE):
        raise WatchError("临时目录无效。")
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    for name in ("PLAYWRIGHT_CORE", "BROWSER_PATH"):
        configured = c.configured_path(name.lower(), None)
        if configured:
            env.setdefault(name, str(configured))
    try:
        run = subprocess.run(["node", str(c.APP / "public_page.cjs")], cwd=c.APP,
                             input=json.dumps(payload).encode(), capture_output=True, env=env,
                             timeout={"feed": 136, "sample": 95}.get(payload["op"], 45), creationflags=c.CREATE_FLAGS)
        if len(run.stdout) > 4_000_000:
            raise WatchError("返回数据过多，未写入。")
        result = json.loads(run.stdout)
    except FileNotFoundError:
        raise WatchError("本机缺少 Node.js。可以用 AI 的联网搜索入口。") from None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise WatchError(ERRORS["network"]) from None
    if not isinstance(result, dict) or result.get("error") or run.returncode:
        reason = result.get("error") if isinstance(result, dict) else None
        raise WatchError(ERRORS.get(reason, ERRORS["network"]))
    return result


def feed_file():
    return c.STORE / "public.json"


def state():
    path = feed_file()
    if not path.exists():
        return {}
    feed = c.load(path, {})
    try:
        if (folder_id(folder_link(feed)) != {k: feed[k] for k in ("owner", "fid")} or
                not isinstance(feed["entries"], dict) or not isinstance(feed["current"], list) or
                not all(c.BV.fullmatch(k) and isinstance(v, dict) for k, v in feed["entries"].items())
                or not all(key in feed["entries"] for key in feed["current"] + feed["updates"])):
            raise ValueError
        datetime.fromisoformat(feed["checked"])
        return feed
    except (KeyError, TypeError, ValueError, WatchError):
        raise WatchError("公开夹同步记录异常。请保留 public.json，检查备份后再同步。") from None


def summary(feed):
    if not feed:
        return {"configured": False, "auto": False}
    return dict(configured=True, url=folder_link(feed), name=feed["name"],
                checked=feed["checked"], inspected=feed["inspected"], total=feed["total"],
                visible=len(feed["current"]), updates=len(feed["updates"]), mode=feed["mode"],
                lastChange=feed["lastChange"], added=feed["added"], previousMissing=feed["previousMissing"],
                auto=False, fullAt=feed["fullAt"], baseline=feed["baseline"])


def normalize(rows, site, limit):
    if not isinstance(rows, list) or len(rows) > limit:
        raise WatchError("页面结果格式异常，未写入。")
    valid = c.BV if site == "bili" else c.DY_ID
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        key = row["id"]
        if valid.fullmatch(key) and key not in result:
            title = clean(row.get("title"), 200) or key
            kind = "note" if site == "dy" and row.get("kind") == "note" else "video"
            result[key] = dict(id=key, title=title, author=clean(row.get("author"), 55), kind=kind)
    if not result:
        raise WatchError(ERRORS["unavailable"])
    return result


def baseline(fid):
    raw = c.load(c.ROOT / "manifest" / f"bilibili_{fid}.json", {})
    if str(raw.get("fid")) != fid:
        return set()
    return {r.get("bvid") for r in raw.get("items", [])
            if isinstance(r, dict) and c.BV.fullmatch(str(r.get("bvid", "")))}


def merge(cfg, old, raw, now, full, initial):
    if raw.get("fid") != cfg["fid"] or raw.get("owner") != cfg["owner"]:
        raise WatchError(ERRORS["identity"])
    batch = normalize(raw.get("rows"), "bili", 2000)
    total = raw.get("total")
    if type(total) is not int or not len(batch) <= total <= 2000:
        raise WatchError(ERRORS["changed"])
    current = list(batch)
    previous = old.get("current", [])
    previous_set = set(previous) if old else initial
    if not full and len(batch) < total:
        # Same prefix + unchanged total delta is the only safe fast path.
        anchor = previous[:3]
        try:
            offset = current.index(anchor[0])
        except (IndexError, ValueError):
            return None
        overlap = current[offset:]
        if (len(anchor) < 3 or len(overlap) < 3 or previous[:len(overlap)] != overlap
                or total - old["total"] != offset or set(current[:offset]) & previous_set):
            return None
        current = current[:offset] + previous
    else:
        full = True
        gap = total - len(batch)
        if gap:
            # A timeout is not an end marker. New cards can hide a lost tail even when
            # the number of readable cards is higher than on the previous check.
            rendered, skipped = raw.get("rendered"), raw.get("skipped")
            accounted = (type(rendered) is int and type(skipped) is int
                         and rendered == total and skipped == gap)
            stable = previous and previous_set.issubset(batch) and gap <= old["total"] - len(previous)
            if raw.get("endSeen") is not True and not accounted and not stable:
                raise WatchError("公开夹未确认展开到末尾，保留原记录。请稍后再检查。")
    known = old.get("entries", {})
    added = [k for k in current if k not in known and k not in initial] if old or initial else []
    batches = dict(old.get("batches", {}))
    if old.get("lastChange"):
        batches.setdefault(old["lastChange"], old["updates"])
    if added:
        # Already copied --batch links must keep pointing to exactly the same IDs.
        while now in batches:
            now = (datetime.fromisoformat(now) + timedelta(microseconds=1)).isoformat()
        batches[now] = added
    entries = dict(known)
    for key, r in batch.items():
        entries[key] = dict(title=r["title"], first=known.get(key, {}).get("first", now))
    missing = len(previous_set - set(current)) if full else old["previousMissing"]
    return dict(**cfg, entries=entries, current=current, batches=batches,
                name=clean(raw.get("title"), 64) or "公开收藏",
                updates=added or old.get("updates", []), lastChange=now if added else old.get("lastChange", ""),
                total=total, inspected=len(batch), checked=now, added=len(added), previousMissing=missing,
                auto=False, fullAt=now if full else old["fullAt"],
                baseline=old.get("baseline", len(initial)), mode="full" if full else "head")


def sync(link="", *, full=False):
    """Read once after an explicit user request. Never schedule from saved state."""
    from actions import writer
    from catalog import public_revision, snapshot
    old = state()
    if not link and not old:
        raise WatchError("先提供一个公开收藏夹链接。")
    cfg = folder_id(link or folder_link(old))
    if old and folder_link(cfg) != folder_link(old):
        raise WatchError("已连接另一个公开夹。为保护现有记录，本版仅同步已指定的一个收藏夹。")
    now = datetime.now()
    full = full or not old or now-datetime.fromisoformat(old["fullAt"]) >= timedelta(days=1)
    base = baseline(cfg["fid"])
    for entire in ([True] if full else [False, True]):
        raw = read_public(dict(op="feed", site="bili", full=entire,
                               anchor=old.get("current", [])[:3], **cfg))
        feed = merge(cfg, old, raw, datetime.now().isoformat(timespec="seconds"), entire, base)
        if feed:
            break
    if not feed:
        raise WatchError(ERRORS["changed"])
    with writer():
        current = state()
        if current != old:
            raise WatchError("另一个窗口刚更新了此收藏夹，请刷新。")
        # A process can exit after replacing public.json but before updating the catalog.
        changed = (feed["current"] != old.get("current") or feed["entries"] != old.get("entries")
                   or snapshot()["info"].get("public_revision") != public_revision(feed))
        c.guard(10_000_000)
        c.dump(feed_file(), feed)
        try:
            if changed:
                snapshot(True)
        except Exception:
            if old:
                c.dump(feed_file(), old)
            else:
                feed_file().unlink(missing_ok=True)
            raise
    return {**summary(feed), "changed": changed, "ids": feed["updates"][:20] if feed["added"] else []}


def updates(since="", batch="", source="bili"):
    from catalog import snapshot
    import douyin
    feed = douyin.state() if source == "dy" else state()
    if not feed and source == "dy":
        return []
    if not feed:
        raise WatchError("还没有指定公开收藏夹。")
    if since and batch:
        raise WatchError("请在日期与指定批次中选一个。")
    if since:
        try:
            since = datetime.strptime(since, "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise WatchError("请提供起始日期，如 2026-12-27。") from None
    batches = dict(feed.get("batches", {}))
    if feed.get("lastChange"):
        batches.setdefault(feed["lastChange"], feed["updates"])
    if batch and batch not in batches:
        raise WatchError("没有这个发现批次。用 updates --since 加日期查找。")
    data = snapshot()["rows"]
    valid = c.DY_ID if source == "dy" else c.BV
    out = []
    for stamp in sorted(batches, reverse=True):
        if stamp < since or not since and stamp != (batch or feed["lastChange"]):
            continue
        for key in batches[stamp]:
            row = data.get(key)
            if row and valid.fullmatch(key):
                out.append(dict(id=key, found=stamp, title=row["title"], label=row["label"],
                                current=bool(row.get("dy_order" if source == "dy" else "public_order")),
                                url=c.public_url(key, row["kind"])))
    return out


def feed_request(source="bili"):
    import douyin
    if source not in SITES:
        raise WatchError("请选择收藏来源。")
    feed = douyin.state() if source == "dy" else state()
    extra = " --source dy" if source == "dy" else ""
    if not feed.get("updates"):
        raise WatchError("暂时没有记录到新作品。")
    return (f"请先读本机「{c.ROOT / '给AI看.md'}」。用 VideoAtlas 看我在 "
            f"{feed['lastChange'].replace('T',' ')} 发现的 {len(feed['updates'])} 个 {SITES[source]}收藏。"
            f"不更新收藏夹。先用 updates{extra} --batch {feed['lastChange']} 查这批资料，按主题归纳，选出最值得我看的 3 条。"
            "仅查本机已有素材。缺少证据时列出需要的片段，等我要求再联网。分别标出标题线索、作者简介、旧笔记、"
            "实际转写和查看画面的时间范围。仅凭开头不能概括全片。"
            "给我能直接尝试的做法，把有依据的步骤和限制写入使用笔记。不要批量下载。")


def discover(q, site, limit=8):
    from catalog import snapshot
    from search import norm, split_words
    q = keyword(q)
    if site not in ("all", *SITES) or not 1 <= limit <= 20:
        raise WatchError("请选择平台，每站最多 20 个候选。")
    hosts = ["bili", "dy"] if site == "all" else [site]
    data = snapshot()["rows"]
    words = split_words(q)
    results = []
    for source in hosts:
        encoded = quote(q, safe="")
        url = ("https://search.bilibili.com/all?keyword=" + encoded if source == "bili"
               else "https://www.douyin.com/search/" + encoded + "?type=video")
        group = dict(site=source, label=SITES[source], url=url, items=[], error="")
        results.append(group)
        try:
            raw = read_public(dict(op="search", site=source, q=q))
            batch = normalize(raw.get("rows"), source, 40)
        except WatchError as exc:
            group["error"] = str(exc)
            continue
        for row in batch.values():
            key = row["id"]
            local = data.get(key, {})
            text = norm(row["title"] + " " + row["author"])
            match = sum(any(t in text for t in g) for g in words)
            if not match and norm(q) not in text:
                continue
            row.update(url=c.public_url(key, row["kind"]), matches=match,
                       label=local.get("label", "仅搜索结果"), known=bool(local), usable=bool(local.get("usable")))
            group["items"].append(row)
        group["items"].sort(key=lambda r: (-r["matches"], -int(r["usable"])))
        del group["items"][limit:]
        if not group["items"]:
            group["error"] = "本页标题与作者没有匹配关键词，可换个说法或交给 AI 搜。"
    return {"q": q, "results": results}
