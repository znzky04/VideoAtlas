"""VideoAtlas desktop and assistant entry point."""
from __future__ import annotations

import argparse
import json
import sys

from actions import TASKS, change_queue, detail, packet, save_note, task, text_doc, writer
from catalog import TAGS, snapshot
from common import MAX_FILE, WatchError, parse_time, timestamp
from prepare import inbox_files, prepare
from search import Library, SCOPE, get_row
from subtitles import paired_inputs


def cli():
    p = argparse.ArgumentParser(description="VideoAtlas · 查收藏、看原图、交给 AI、留笔记")
    commands = p.add_subparsers(dest="command", required=True)
    def add(name, text):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--json", action="store_true", help="输出本机 JSON")
        return sub
    add("status", "查看本机资料范围")
    add("refresh", "重读旧目录和本地笔记")
    s = add("sync", "手动更新一次 B 站公开夹、抖音授权收藏或本机清单")
    s.add_argument("--source", choices=["bili", "dy"], default="bili")
    s.add_argument("--account", action="store_true", help="使用抖音官方授权检查最近收藏")
    s.add_argument("--confirm", action="store_true", help="本人在手机上确认扫码后继续原请求")
    s.add_argument("link", nargs="?", default="", help="B 站公开夹链接，或抖音作品链接 / 编号")
    s.add_argument("--file", help="抖音 TXT 或 JSON 清单路径，- 表示从标准输入读取")
    s.add_argument("--resolve-shares", action="store_true", help="手动联网展开本次粘贴的抖音作品短链")
    s.add_argument("--full", action="store_true", help="重新展开整夹，保留历史")
    setup = add("dy-setup", "为抖音扫码准备可选的官方客户端，不登录或读取收藏")
    setup.add_argument("--distro", required=True, help="已安装的 WSL 2 发行版名称")
    setup.add_argument("--archive", help="已有的官方 Linux x64 压缩包，省略时首次从官方来源下载")
    login = add("dy-login", "仅发起抖音官方扫码，不更新收藏")
    login.add_argument("--confirm", action="store_true", help="本人确认后完成扫码")
    add("dy-status", "检查抖音本机授权，不读取收藏")
    add("dy-logout", "本人要求时退出本机抖音授权，保留待看与笔记")
    add("dy-text", "按需读取一条抖音作品的官方解析文字").add_argument("item")
    s = add("updates", "离线查看最近一批或指定日期以来发现的收藏")
    s.add_argument("--source", choices=["bili", "dy"], default="bili")
    s.add_argument("--since", default="", help="按本机首次发现日期，例如 2026-12-27")
    s.add_argument("--batch", default="", help="按当时的发现时间回查")
    s = add("sample", "按需检查一条 B 站讲解的公开开头，最多 26 秒")
    s.add_argument("item")
    s = add("online", "用主动提供的公开关键词查找候选，不下载作品")
    s.add_argument("query", nargs="+")
    s.add_argument("--source", choices=["all", "bili", "dy"], default="all")
    s.add_argument("--limit", type=int, default=8)
    s = add("search", "按主题、作者、链接或编号检索")
    s.add_argument("query", nargs="*", default=[])
    s.add_argument("--source", default="all", choices=["all", *TAGS])
    s.add_argument("--scope", default="all", choices=SCOPE)
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--offset", type=int, default=0)
    show = add("show", "查看或对照多条证据")
    show.add_argument("items", nargs="+")
    show.add_argument("--at", type=parse_time)
    show.add_argument("--window", type=int, default=25)
    show.add_argument("--full", action="store_true")
    doc = add("doc", "按编号和文档序号阅读原文摘录")
    doc.add_argument("item")
    doc.add_argument("index", type=int)
    doc.add_argument("--line", type=int, default=1)
    doc.add_argument("--limit", type=int, default=70)
    a = add("task", "生成可复制的 AI 请求")
    a.add_argument("items", nargs="+")
    a.add_argument("--mode", choices=TASKS, default="summary")
    a.add_argument("--goal", default="")
    a.add_argument("--at", type=parse_time)
    a.add_argument("--excerpts", action="store_true", help="附上本机文字摘录，省略路径及个人笔记")
    for name in ("queue", "done"):
        s = add(name, "加入待看" if name == "queue" else "移出待看，保留已准备的资料")
        s.add_argument("items", nargs="+")
    save = add("note", "增加使用笔记。省略正文时从标准输入读")
    save.add_argument("item")
    save.add_argument("text", nargs="?")
    save.add_argument("--at", type=parse_time)
    for name in ("prepare", "frame"):
        s = add(name, "添加本地素材或复用旧缓存" if name == "prepare" else "按时间补一张原图")
        s.add_argument("items", nargs="*" if name == "prepare" else "+")
        if name == "prepare":
            s.add_argument("--id", help="把单个文件跟完整作品链接或编号关联")
            s.add_argument("--visuals-only", action="store_true")
        else:
            s.add_argument("--at", type=parse_time, required=True)
    web = add("web", "启动本机搜索页")
    web.add_argument("--no-open", action="store_true")
    web.add_argument("--port", type=int, default=0)
    return p


def emit(x):
    print(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False))


def status_line(i):
    return ("旧快照 · B 站 " + str(i["favorites"].get("bili", 0)) + " 条 · " + i["bili_date"]
            + "    抖音 " + str(i["favorites"].get("dy", 0)) + " 条 · " + i["dy_date"]
            + f"\n可查本地素材 {i['available']} 条，含历史库。待看 {i['queued']} 条，"
              f"有使用笔记 {i['notes']} 条。\n只读本机记录。线上收藏仅手动更新。")


def report_account(out, as_json):
    if out.get("status") == "pending":
        if out.get("image"):
            from pathlib import Path
            import os
            from dy_client import qr_bytes
            qr_bytes(Path(out["image"]))
            try:
                os.startfile(out["image"])
            except (OSError, AttributeError):
                pass  # The caller can still show the private local image.
        if not as_json:
            print("抖音客户端会请求该版本的默认权限。请本人扫码，核对权限后确认。有效至 " + out["expires"])
            if out.get("image"):
                print(out["image"])
            print("确认后继续原命令并加 --confirm。尚未更新收藏。")
    elif not as_json:
        if "added" in out:
            print(f"抖音本次核对 {out['inspected']} 项，新发现 {out['added']} 项。{out['coverage']}")
        elif out.get("needsSetup"):
            print("尚未设置抖音账号工具，见 docs/douyin.md。可以直接导入本机清单。")
        elif "active" in out:
            print("已授权" if out["active"] else "需要扫码" if out["needsScan"] else "下次请求时尝试续期")
        else:
            print("已退出本机抖音授权。" if out.get("status") == "signed-out" else "已确认抖音授权，未更新收藏。")
    if as_json:
        emit(out)
    return 0


def process(items, notify=print, **options):
    if not items:
        raise WatchError("待看文件夹还没有音视频、图片或字幕。也可以将文件拖到「添加素材.cmd」。")
    items = paired_inputs(items)
    if len(items) > 60 or len(items) != 1 and options.get("explicit"):
        raise WatchError("一次最多 60 项。指定作品编号时只能选一项。")
    records = []
    with writer():
        data = snapshot()
        for i, (item, subtitle) in enumerate(items):
            def progress(message):
                notify(f"{i+1}/{len(items)} · {message}")
            try:
                result = prepare(data, item, subtitle=subtitle, progress=progress, **options)
                records.append(result)
                progress(f"{result['id']} · " + ("已复用" if result["reused"] else "已准备"))
            except (WatchError, OSError) as e:
                msg = str(e) if isinstance(e, WatchError) else "本地文件读写失败，请检查位置、磁盘或占用。"
                records.append({"position": i+1, "error": msg})
                progress(msg)
        if any(not r.get("reused") for r in records):
            notify("正在更新本地索引…")
            snapshot(True)
    return records


def run(args):
    cmd = args.command
    if cmd == "web":
        from server import start
        return start(args.no_open, args.port)
    if cmd in ("status", "refresh"):
        if cmd == "refresh":
            with writer():
                info = snapshot(True)["info"]
        else:
            info = snapshot()["info"]
        import online
        import douyin
        public = online.summary(online.state())
        dy = douyin.summary(douyin.state())
        if args.json:
            emit(dict(info, feed=public, douyin=dy))
        else:
            print(status_line(info))
            if public["configured"]:
                print(f"公开夹「{public['name']}」可查 {public['visible']} / 页面显示 {public['total']} 项，"
                      f"上次检查于 {public['checked']}，当次新增 {public['added']} 项。")
                if public["lastChange"]:
                    print(f"最近有新增的一批发现于 {public['lastChange']}，共 {public['updates']} 项。")
            if dy["configured"]:
                what = "授权收藏核对" if dy.get("channel") == "account" else "本机清单导入"
                print(f"抖音上次{what}于 {dy['checked']}，当次新增 {dy['added']} 项。{dy.get('coverage', '')}")
                if dy["lastChange"]:
                    print(f"最近有新增的一批发现于 {dy['lastChange']}，共 {dy['updates']} 项。")
    elif cmd == "dy-setup":
        import dy_client
        with writer(timeout=1):
            result = dy_client.setup(args.distro, args.archive)
        emit(result) if args.json else print("抖音官方客户端已就绪。未登录或读取收藏。请打开「收藏更新 → 抖音收藏」。")
    elif cmd in ("dy-login", "dy-status", "dy-logout"):
        import dy_client
        with writer(timeout=1):
            if cmd == "dy-login":
                result = dy_client.login(args.confirm)
            elif cmd == "dy-status" and not dy_client.configured():
                result = dict(active=False, needsScan=False, needsSetup=True)
            else:
                result = dy_client.logout() if cmd == "dy-logout" else dy_client.status()
            return report_account(result, args.json)
    elif cmd == "dy-text":
        import dy_account
        with writer(timeout=1):
            result = dy_account.text(args.item)
        if args.json:
            emit(result)
        else:
            print(result["id"], "· 抖音官方解析文字，未核对全片画面或时间轴。")
            print(result["text"])
    elif cmd == "sync":
        if args.account or args.confirm:
            if args.source != "dy" or not args.account or args.file is not None or args.link or args.full or args.resolve_shares:
                raise WatchError("账号核对仅用 sync --source dy --account。手机确认后可加 --confirm。")
            import douyin
            return report_account(douyin.sync_account(confirm=args.confirm), args.json)
        if args.source == "dy":
            import douyin
            if args.full or args.link and args.file is not None:
                raise WatchError("导入抖音清单请只传作品链接或 --file 文件。查询授权收藏请单独使用 --account。")
            if args.resolve_shares and not (args.link or args.file == "-"):
                raise WatchError("仅能联网展开本次粘贴的短链。请提供作品链接或通过 --file - 读入分享文字。")
            if args.file == "-":
                text = sys.stdin.read(MAX_FILE + 1)
            else:
                text = args.link or douyin.from_file(args.file)
            out = douyin.sync(text, resolve_shares=args.resolve_shares)
            if args.json:
                emit(out)
            else:
                print(f"抖音本机清单核对 {out['inspected']} 项，本次新增 {out['added']} 项。未访问账号。")
                print("用 updates --source dy 查看最近有新增的一批。")
            return 0
        import online
        if args.file is not None or args.resolve_shares:
            raise WatchError("导入抖音清单请指定 --source dy。")
        out = online.sync(args.link, full=args.full)
        if args.json:
            emit(out)
        else:
            print(f"{out['name']} · 本次核对 {out['inspected']} 项，新发现 {out['added']} 项，"
                  f"当前可查 {out['visible']} / 页面显示 {out['total']} 项。")
            print("最近一批见 search --scope updates。未读到的旧条目保留。")
    elif cmd == "updates":
        import online
        rows = online.updates(args.since, args.batch, args.source)
        if args.json:
            emit(rows)
        else:
            print(f"共 {len(rows)} 项。时间为本机首次发现批次，无法据此推算收藏日期。")
            for row in rows:
                print(row["found"], row["id"], row["label"], row["title"],
                      "" if row["current"] else "（当前公开页未读到）")
    elif cmd == "sample":
        from public_sample import sample
        out = sample(args.item, lambda s: print(s, file=sys.stderr if args.json else sys.stdout))
        if args.json:
            emit(out)
        else:
            print(f"{out['id']} · 仅开头 {out['start']:g}–{out['end']:g} 秒，全片 {out['duration']:g} 秒。")
            print("已复用，未再次播放。" if out["reused"] else "已准备公开片段，请按时间范围总结。")
    elif cmd == "online":
        import online
        out = online.discover(" ".join(args.query), args.source, args.limit)
        if args.json:
            emit(out)
        else:
            print("候选标题与链接，未观看视频。")
            for group in out["results"]:
                print(group["label"], group["url"])
                if group["error"]:
                    print(group["error"], "可用当前 AI 的公开网页搜索继续。")
                for r in group["items"]:
                    print(r["id"], r["title"], r["author"], r["label"], "\n ", r["url"])
        if not any(g["items"] for g in out["results"]):
            return 2
    elif cmd == "search":
        result = Library(snapshot()).search(" ".join(args.query), args.source, args.scope, args.offset, args.limit)
        if args.json:
            emit(result)
        else:
            print(f"找到 {result['total']} 条 · 仅作线索，结论请核对原图与转写。")
            if not result["total"]:
                print("本次筛选没有命中。可换关键词、放宽筛选或补充完整链接与素材。")
            for item in result["items"]:
                print(f"\n{item['id']}  {item['platform']} · {item['label']}  {item['title']}")
                h = item["hit"]
                if h:
                    loc = timestamp(h["start"]) if "start" in h else ""
                    if "line" in h:
                        loc = f"文档 {h['doc']} 第 {h['line']} 行"
                    print(f"  {h['kind']} {loc}  {h['text']}")
                if item["url"]:
                    print("  " + (h or {}).get("url", item["url"]))
    elif cmd == "show":
        if not 0 <= args.window <= 7200 or len(args.items)>20:
            raise WatchError("一次最多 20 条，时间窗口可选 0 至 7200 秒。")
        data = snapshot()
        results = []
        failed = False
        for value in dict.fromkeys(args.items):
            try:
                r = get_row(data, value)
                results.append(detail(r, paths=True) if args.json else
                               packet(r, args.at, args.window, args.full))
            except WatchError as exc:
                results.append({"error": str(exc)} if args.json else f"未读取 · {exc}")
                failed = True
        if args.json:
            emit(results[0] if len(results)==1 else results)
        else:
            print("\n\n---\n\n".join(results))
        if failed:
            return 2
    elif cmd == "doc":
        row = get_row(snapshot(), args.item)
        if not 1 <= args.limit <= 500:
            raise WatchError("单次可读 1 到 500 行。")
        rows = [x for x in text_doc(row, args.index) if x[0]>=args.line][:args.limit]
        emit(rows) if args.json else print("\n".join(f"{n} | {s}" for n, s in rows))
    elif cmd == "task":
        output = task(args.items, args.mode, args.goal, at=args.at,
                      excerpts=snapshot() if args.excerpts else None)
        emit({"prompt": output}) if args.json else print(output)
    elif cmd in ("queue", "done"):
        with writer():
            keys = change_queue(args.items, cmd == "done")
        emit(keys) if args.json else print("已更新待看清单 · " + "、".join(keys))
    elif cmd == "note":
        text = args.text if args.text is not None else sys.stdin.read(24001)
        with writer():
            path = save_note(args.item, text, args.at)
        emit({"note": str(path)}) if args.json else print("笔记保存在 " + str(path))
    elif cmd in ("prepare", "frame"):
        def log(s):
            print(s, file=sys.stderr if args.json else sys.stdout, flush=True)
        records = process(args.items or inbox_files(), log, at=getattr(args, "at", None),
                          explicit=getattr(args, "id", None), visuals_only=getattr(args, "visuals_only", False))
        if args.json:
            emit(records)
        else:
            for record in records:
                for f in record.get("added", []):
                    print(f"实帧 {timestamp(f['pts'])}  {f['file']}")
                if record.get("message"):
                    print(record["message"])
        if any("error" in r for r in records):
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run(cli().parse_args()))
    except WatchError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    except OSError as exc:
        print("本机读写失败，请检查文件占用、路径与磁盘余量。", file=sys.stderr)
        sys.exit(3)
    except KeyboardInterrupt:
        print("已停止。已完成的素材可继续复用。", file=sys.stderr)
        sys.exit(130)
