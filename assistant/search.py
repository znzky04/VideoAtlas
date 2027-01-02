"""Find source passages in the small local collection, without a model or network."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re
import unicodedata

from catalog import TAGS
from common import WatchError, identity, public_url

GUIDE = re.compile(r"guide-[0-9a-f]{16}")
SCOPE = ("all", "available", "favorites", "notes", "queue", "missing", "recent", "public", "updates", "dy-favorites", "dy-updates")
SHORT = "短链接不能离线识别。请在浏览器打开，复制地址栏里的完整链接，或提供本地文件。"
ALIAS = [
    ("固定种子", "固定随机种子", "相同种子", "锁定种子", "锁种", "种子固定", "固定seed", "固定噪声", "不换种子", "种子不变", "保持种子", "fixed"),
    ("种子", "随机种子", "seed"),
    ("比较", "对比", "测试", "比较不同", "对照"),
    ("同参数", "相同参数", "一样的参数", "参数不变", "同样参数"),
    ("工作流", "workflow"),
    ("多图", "多张", "多个参考图", "几张参考图", "多图提取"),
    ("训练", "训练器", "训练过程"),
    ("参数", "设置参数", "参数值"),
    ("画风", "绘画风格", "风格", "画面风格"),
    ("反推", "反求", "逆推", "反向推导", "反向提示", "提取提示词", "反向提取"),
    ("提示词", "prompt", "咒语"),
    ("负面词", "负面提示词", "反向词", "negative"),
    ("生成图", "画图", "绘画", "生图", "出图"),
    ("模型", "底模", "checkpoint"),
    ("批次大小", "批量", "batchsize"),
    ("训练步数", "总步数", "总步", "steps"),
    ("轮数", "epoch", "训练轮次"),
    ("显存", "vram"),
    ("素材库", "资源库", "素材数量"),
    ("comfyui", "康菲", "comfy"),
    ("lora", "洛拉"),
    ("dsh", "大肥鱼", "deepseekharness"),
    ("incrementwrap", "increasewarp"),
    ("openmaic", "互动课堂", "互动练习"),
]
NOISE = re.compile(
    r"具体在哪一分钟|怎么操作|怎么|之前|收藏夹?|看过|哪个|哪些|视频里?|教程里?|提到过?|说过|有没有|怎么做|怎样|如何|"
    r"具体|里面|从前|哪里|在哪|哪一?分钟|什么|多少|帮我|请问|帮忙|一下|能否|可以|是否|"
    r"告诉我|上次|原来|关于|整理|需要|介绍|有几[个张种]?|分别|给我|找出|搜一下|搜搜|"
    r"看一下|搜|的|了|吗|呢|和|与|要|在|有|是|把|我|想|用|找|将|让|做|到|都|去|来|中"
)
WORD = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*|[\u3400-\u9fff]+")
TOKEN = {w: group for group in ALIAS for w in group}
PHRASES = sorted(TOKEN, key=len, reverse=True)
IMPORTANT = {TOKEN[k] for k in ("固定种子", "画风", "反推", "素材库", "comfyui", "负面词",
                                "openmaic", "lora", "incrementwrap", "工作流", "多图")}
SHORTCUT = re.compile(r"(^|\s)(?:https?://)?(?:v\.douyin\.com|b23\.tv)/", re.I)
STRIP = re.compile(r"[\W_]+", re.UNICODE)
NUMBER = re.compile(r"(\d+(?:[.点]\d+)*)\s*(步|张|轮|秒|gb|mb|帧|分钟)?")
DIMENSIONS = re.compile(r"(?<!\d)(?<!\d[.点])(\d+)\s*(?:[x×*]|乘以?)\s*(\d+)(?!\d|[.点]\d)")


def norm(s):
    s = unicodedata.normalize("NFKC", s).casefold()
    return STRIP.sub("", re.sub(r"(?<=\d)\.(?=\d)", "点", s))


def parameter_counts(text):
    # Count before stripping separators so 20, 7 stays distinct from 207.
    # A value with a unit also satisfies a bare number, but only once.
    counts = Counter()
    for value, unit in NUMBER.findall(unicodedata.normalize("NFKC", text).casefold()):
        value = value.replace(".", "点")
        counts[value] += 1
        if unit:
            counts[value + unit] += 1
    return counts


def dimension_pairs(text):
    return set(DIMENSIONS.findall(unicodedata.normalize("NFKC", text).casefold()))


def key_for(value):
    raw = value.strip()
    return raw if GUIDE.fullmatch(raw) else identity(raw)


def require_key(value):
    key = key_for(value)
    if key:
        return key
    if SHORTCUT.search(value):
        raise WatchError(SHORT)
    raise WatchError("请使用 BV 号、抖音作品号、完整作品链接或本地条目编号。")


def get_row(data, value):
    key = require_key(value)
    row = data["rows"].get(key)
    if not row:
        raise WatchError(f"{key} 尚未收录。请加入待看或提供这个分集的本地文件。")
    return row


def split_words(q):
    raw = unicodedata.normalize("NFKC", q).casefold()
    raw = re.sub(r"(?<=\d)\s*x\s*(?=\d)", " ", raw)
    raw = re.sub(r"(?:固定|锁定|相同)\s*(?:的)?\s*(?:随机)?\s*(?:seed|种子)|(?:seed|种子)\s*(?:固定|不变)", "固定种子", raw)
    tokens = []
    for word in WORD.findall(NOISE.sub(" ", raw)):
        if word.isascii():
            tokens.append(norm(word))
            continue
        i = 0
        while i < len(word):
            found = next((w for w in PHRASES if word.startswith(w, i)), None)
            if found:
                tokens.append(found)
                i += len(found)
                continue
            if i < len(word)-1:
                tokens.append(word[i:i+2])
            elif len(word) == 1 and not tokens:
                tokens.append(word)
            i += 1
    groups = list(dict.fromkeys(TOKEN.get(w, (w,)) for w in tokens if w))
    return groups[:18] or [(norm(q),)]


def nearest(r, time):
    candidates = [(abs(t-time), i) for i, (t, _) in enumerate(r["frames"]) if t is not None]
    return min(candidates)[1] if candidates else None


def excerpt(text, terms, limit=133):
    if len(text) <= limit:
        return text
    pos = [text.casefold().find(w) for w in terms if w in text.casefold()]
    start = max(0, min(pos, default=0) - 35)
    return ("…" if start else "") + text[start:start+limit] + ("…" if len(text) > start+limit else "")


def primary_frame(r, hit):
    if hit and hit.get("frame") is not None:
        return hit["frame"]
    if r["frames"]:
        return len(r["frames"]) // 3 if r["kind"] != "note" else 0
    return None


def brief(r, hit=None):
    keys = ("id", "source", "group", "author", "title", "kind", "label", "duration",
            "stated", "usable", "noted", "restricted", "queued", "batch", "subtitles", "public_order", "new_order", "sample")
    out = {k: r.get(k) for k in keys}
    out.update(platform=TAGS[r["source"]], url=public_url(r["id"], r["kind"]),
               segments=len(r["segments"]), frames=len(r["frames"]), sheets=len(r["sheets"]),
               verified=len(r["facts"]), hit=hit, thumbnail=primary_frame(r, hit),
               notes=sum(k == "使用笔记" for k, _ in r["docs"]))
    return out


def scope_match(row, scope):
    if scope == "dy-favorites":
        return row["source"] == "dy" and (row["group"] == "收藏" or bool(row.get("dy_order")))
    if scope == "dy-updates":
        return bool(row.get("dy_new_order"))
    if scope in ("public", "updates"):
        return bool(row.get("public_order" if scope == "public" else "new_order"))
    if scope == "available":
        return row["usable"]
    if scope == "favorites":
        return row["group"] == "收藏"
    if scope == "notes":
        return any(k == "使用笔记" for k, _ in row["docs"])
    if scope == "queue":
        return bool(row.get("queued"))
    if scope == "missing":
        return not row["usable"] and row["source"] != "guide"
    if scope == "recent":
        return row["group"] == "新增" or bool(row.get("queued"))
    return True


def make_passages(row):
    yield "标题", 0, row["title"] + " " + row["author"]
    for i, item in enumerate(row["facts"]):
        yield "画面复核", i, item["text"]
    segs = row["segments"]
    for i, (t, end, text, repeat) in enumerate(segs):
        if repeat:
            continue
        if i+1 < len(segs) and segs[i+1][0] - (end or t) < 4 and not segs[i+1][3]:
            yield "连续转写", i, text + " " + segs[i+1][2]
        yield "语音转写", i, text
    for i, (doc, line, text) in enumerate(row["lines"]):
        yield row["docs"][doc][0], i, text


def describe_hit(row, kind, i, text, terms):
    label = "导入字幕" if row.get("subtitles") and kind in ("语音转写", "连续转写") else kind
    hit = {"kind": label, "text": excerpt(text, terms)}
    if kind == "画面复核":
        f = row["facts"][i]
        hit.update(start=f["time"], frame=f["frame"], fact=i)
    elif kind in ("连续转写", "语音转写"):
        start = row["segments"][i][0]
        end = row["segments"][i+(kind == "连续转写")][1]
        hit.update(start=start, end=end, segment=i, frame=nearest(row, start))
    elif kind != "标题":
        hit.update(doc=row["lines"][i][0], line=row["lines"][i][1])
    if hit.get("start") is not None:
        hit["url"] = public_url(row["id"], row["kind"], hit["start"])
    return hit


def weight(row):
    return (bool(row.get("queued")), row.get("queued", ""), row["group"] == "新增",
            any(k == "使用笔记" for k, _ in row["docs"]), bool(row["facts"]),
            row["usable"], row["group"] == "收藏", bool(row["segments"]),
            any(k == "旧笔记" for k, _ in row["docs"]), not row["restricted"], -row["order"])


BOOST = {"画面复核": 20, "标题": 11, "语音转写": 12, "连续转写": 10,
         "使用笔记": 13, "图文": 8, "旧笔记": 5, "旧报告": 4, "旧审核": 2}


class Library:
    def __init__(self, data):
        self.data = data
        self.rows = data["rows"]
        self.items = {}
        self.alltext = {}
        for row in self.rows.values():
            k = row["id"]
            seq = [(name, idx, text, norm(text)) for name, idx, text in make_passages(row)]
            self.items[k] = seq
            self.alltext[k] = "\n".join(s[-1] for s in seq)
        # Keep the cache local to this exact version of the library.
        self.ranked = lru_cache(32)(self._ranked)

    def _ranked(self, q):
        key = key_for(q)
        if key:
            if key in self.rows:
                return [(key, None)]
            return []
        if SHORTCUT.search(q):
            raise WatchError(SHORT)
        if "://" in q or q.startswith(("guide-", "local-")):
            raise WatchError("未识别作品链接或编号，请核对地址和分 P。")
        if not q:
            return [(k, None) for k in sorted(self.rows, key=lambda k: weight(self.rows[k]), reverse=True)]
        phrase = norm(q)
        if not phrase:
            return []
        groups = split_words(q)
        literals = [w for g in groups for w in g]
        required = set(groups).intersection(IMPORTANT)
        # Do not silently drop an unfamiliar product or parameter in a mixed-language query.
        required.update(g for g in groups if len(g)==1 and len(g[0])>=3 and re.search("[a-z]",g[0]))
        numbers = parameter_counts(q)
        dimensions = dimension_pairs(q)
        # A cheap substring check skips unrelated passages before parsing their values.
        longest = max(numbers, key=len, default="")
        results = []
        for k, r in self.rows.items():
            hay = self.alltext[k]
            if numbers and not all(value in hay for value in numbers):
                continue
            available = [g for g in groups if any(w in hay for w in g)]
            exact = phrase in hay
            if not exact and (not required.issubset(available) or not available or len(available) / len(groups) < .6):
                continue
            candidates = []
            for kind, idx, text, folded in self.items[k]:
                if longest and longest not in folded:
                    continue
                full = phrase in folded
                matches = sum(any(w in folded for w in g) for g in available)
                if not full and not matches:
                    continue
                if numbers and not numbers <= parameter_counts(text):
                    continue
                if dimensions and not dimensions <= dimension_pairs(text):
                    continue
                score = ((13 if r["source"] == "guide" else 36) * full + 66 * matches / len(groups)
                         + BOOST.get(kind, 0) - min(len(text) / 240, 3))
                candidates.append((score, kind, idx, text))
            if not candidates:
                continue
            best = max(candidates, key=lambda a: a[0])
            score, kind, idx, msg = best
            score += (26 * len(available)/len(groups) + 11*r["usable"]
                      - 6*(r["source"] == "guide") - 5*r["restricted"])
            hit = describe_hit(r, kind, idx, msg, literals)
            results.append((score, k, hit))
        return [(k, h) for _, k, h in sorted(results, key=lambda x: -x[0])]

    def search(self, q="", source="all", scope="all", offset=0, limit=24):
        q = q.strip()
        if source not in ("all", *TAGS) or scope not in SCOPE:
            raise WatchError("请检查平台和范围筛选。")
        if len(q) > 480 or offset < 0 or not 1 <= limit <= 100:
            raise WatchError("查询过长或页码无效。")
        ranked = self.ranked(q)
        scope_rows = [(k, h) for k, h in ranked if scope_match(self.rows[k], scope)]
        if not q and scope == "dy-favorites":
            scope_rows.sort(key=lambda pair: (not self.rows[pair[0]].get("dy_order"),
                                              self.rows[pair[0]].get("dy_order") or self.rows[pair[0]]["order"]))
        elif not q and scope in ("updates", "public", "dy-updates"):
            order = {"updates": "new_order", "public": "public_order", "dy-updates": "dy_new_order"}[scope]
            scope_rows.sort(key=lambda pair: self.rows[pair[0]][order])
        counts = Counter(self.rows[k]["source"] for k, _ in scope_rows)
        matches = [(k, h) for k, h in scope_rows if source == "all" or self.rows[k]["source"] == source]
        items = [brief(self.rows[k], h) for k, h in matches[offset:offset+limit]]
        return dict(total=len(matches), offset=offset, items=items, counts=dict(counts),
                    all=len(scope_rows), key=key_for(q), known=key_for(q) in self.rows)
