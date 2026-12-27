"""Bounded, serial reads of the user's authorized favorites and explicitly selected text."""
from __future__ import annotations

from datetime import datetime
import json
import re
import time

import common as c
import douyin
import dy_client as cli
from catalog import clean, snapshot
from common import WatchError

DAY = 86_400_000_000  # The favorites API uses microseconds, not publication time.
PAGE = 30
MAX_PAGES = 20


def _value(obj, *names):
    for name in names:
        if name in obj and obj[name] is not None:
            return obj[name]
    return None


def _body(data):
    for _ in range(4):
        if not isinstance(data, dict):
            raise WatchError("抖音响应不完整，本机记录已保留。")
        for key in ("err_no", "status_code", "error_code", "code"):
            if key in data and str(data[key]) != "0":
                raise WatchError("抖音未返回可用结果，请检查此作品或收藏访问权限。")
        if data.get("success") is False or data.get("ok") is False:
            raise WatchError("抖音未完成查询，保留上次结果。")
        if not isinstance(data.get("data"), dict):
            return data
        data = data["data"]
    raise WatchError("抖音响应格式有变化。请保留上次结果。")


def _object(value):
    return value if isinstance(value, dict) else {}


def _works(data):
    # This API can return fewer detail records than collected IDs. Match by ID, never by position.
    ids, rows = data.get("ItemIds"), data.get("Items")
    if rows is None and "Items" in data:
        rows = []
    if ids is None and "ItemIds" in data and not rows and data.get("HasMore") is False:
        ids = []
    if not isinstance(ids, list) or not isinstance(rows, list) or max(len(ids), len(rows)) > PAGE:
        raise WatchError("未识别到抖音官方收藏列表，保留原有资料。")
    works = {}
    for value in ids:
        key = str(value)
        if not c.DY_ID.fullmatch(key):
            raise WatchError("缺少可确认的抖音作品编号，整批未写入。")
        works[key] = {"id": key}
    for row in rows:
        info = _object(_object(row).get("ItemInfo"))
        base = _object(info.get("BaseInfo"))
        key = str(base.get("Id"))
        if key not in works or _object(info.get("MarkerInfo")).get("IsCollected") is False:
            raise WatchError("抖音详情与收藏编号不一致，整批未写入。")
        link = _object(info.get("ShareInfo")).get("Url")
        pair = douyin.work_link(link) if isinstance(link, str) else None
        if pair and pair[0] != key:
            raise WatchError("抖音链接与作品编号不符，整批未写入。")
        title = next((base[k] for k in ("Desc", "ItemTitle", "Caption")
                      if isinstance(base.get(k), str) and base[k].strip()), "")
        user = _object(_object(row.get("RelatedUserInfo")).get(str(base.get("OpenUserId", ""))))
        author = _object(user.get("BaseInfo")).get("Nickname")
        works[key].update(title=title, author=author if isinstance(author, str) else "",
                          type=pair[1] if pair else "video")
    return list(works.values())


def _start(old, now):
    if old.get("through", 0):
        lower = old["through"] - DAY
    else:
        stamp = snapshot()["info"].get("dy_date", "")
        try:
            lower = int(datetime.strptime(stamp, "%Y-%m-%d").timestamp()) * 1_000_000
        except (ValueError, TypeError, OSError):
            lower = now - 30 * DAY
    if not 0 < lower < now:
        raise WatchError("本机日期与上次记录不一致，请核对系统时间。")
    return lower


def read_recent(old):
    upper = time.time_ns() // 1000
    lower = _start(old, upper)
    resumed = old.get("resume")
    # Finish an earlier window first, then check what was collected since that request.
    # A coalesced overlap is intentional. It is deduplicated by ID before committing.
    checkpoint = old.get("through", 0)
    end = upper
    target = upper
    if resumed:
        lower, end, target = resumed
        if not 0 < lower < end < target <= upper:
            raise WatchError("未完成的收藏检查时间有误，保留上次结果。")
    initial = lower
    works = []
    older = []
    complete = False
    deadline = time.monotonic() + 100
    for _ in range(MAX_PAGES):
        if time.monotonic() >= deadline:
            break
        data = _body(cli.call("user", "favorites", "--count", str(PAGE),
                              "--min-time", str(lower), "--max-time", str(end)))
        works.extend(_works(data))
        more = data.get("HasMore")
        if more in (False, 0, "0", "false"):
            if target < upper:
                checkpoint = target
                lower = max(initial, target - DAY)
                end = target = upper
                older, works = works, []
                continue
            complete = True
            break
        if more not in (True, 1, "1", "true"):
            break
        cursor = str(data.get("Cursor"))
        if not re.fullmatch(r"[0-9]{15,17}", cursor) or not lower < int(cursor) < end:
            break
        end = int(cursor)
    works.extend(older)
    if not works and not complete:
        raise WatchError("抖音未返回可确认的收藏页，保留上次结果。")
    batch = douyin.parse(json.dumps(works, ensure_ascii=False)) if works else {}
    since = datetime.fromtimestamp(initial / 1_000_000).strftime("%Y-%m-%d %H:%M")
    resume = [lower, end, target] if not complete and lower < end < target else None
    coverage = (f"已查自 {since} 起接口可见的收藏。" if complete else
                "仅核对了已返回的部分收藏，未确认覆盖全部新增。")
    missing = sum(not item["title"] for item in batch.values())
    if missing:
        coverage += f"其中 {missing} 项未返回可用标题。"
    if resume:
        coverage += "下次手动更新会接着核对。"
    return batch, dict(through=upper if complete else checkpoint, coverage=coverage, resume=resume)


def text(value):
    """A single selected work, no background fetching or automatic transcript claims."""
    key = c.identity(value)
    row = snapshot()["rows"].get(key)
    if not key or not c.DY_ID.fullmatch(key) or not row or row["restricted"]:
        raise WatchError("请指定一条本机已收录且可访问的抖音作品。")
    binding = douyin.state().get("binding")
    auth = cli.status(identify=bool(binding))
    if auth["needsScan"]:
        raise WatchError("请先用 dy-login 完成本机抖音扫码授权。未请求作品。")
    if binding and auth.get("binding") != binding:
        raise WatchError("无法核实为上次收藏账号。请用原账号授权，未请求作品。")
    data = _body(cli.call("video", "text", "--video-id", key))
    identity = _value(data, "item_id", "ItemID", "ItemId")
    if identity is not None and str(identity) != key:
        raise WatchError("作品编号不符，未使用本次返回的文字。")
    raw = _value(data, "high_quality_text", "HighQualityText")
    excerpt = clean(raw, 60_000) if isinstance(raw, str) else ""
    if not excerpt:
        raise WatchError("此作品没有可用的官方解析文字，不能据此概括全片。")
    return dict(id=key, text=excerpt, truncated=len(raw) > 60_000, evidence="抖音官方解析文字，未核对画面或时间轴")
