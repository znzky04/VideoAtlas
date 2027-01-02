"""Synthetic manual imports, rollback and separate discovery history for two platforms."""
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import actions
import catalog
import common as c
import douyin
import online
import prepare
import server
import watch
from search import Library
from test_online import A, B, prior

ONE, TWO, THREE = ("100000000000000000" + str(i) for i in range(1, 4))
BASE = "https://www.douyin.com/"
VIDEO = BASE + "video/" + ONE
NOTE = BASE + "note/" + TWO


class DouyinInputs(unittest.TestCase):
    def test_share_text_and_mixed_links(self):
        parsed = douyin.parse(f"看这个 {VIDEO}?from=example ，{NOTE}。\n{ONE} 演示标题\n{TWO}")
        self.assertEqual(list(parsed), [ONE, TWO])
        self.assertEqual(parsed[ONE]["title"], "演示标题")
        self.assertEqual(parsed[TWO]["kind"], "note")
        self.assertNotIn("example", str(parsed))
        self.assertEqual(list(douyin.parse(VIDEO + "\n复制此链接，打开抖音搜索，直接观看！")), [ONE])

    def test_works_from_selected_cards_and_modal(self):
        parsed = douyin.parse(f"{NOTE}\t图文练习\n{BASE}user/demo?modal_id={THREE}")
        self.assertEqual(parsed[TWO]["title"], "图文练习")
        self.assertEqual(list(parsed), [TWO, THREE])

    def test_exported_items_keep_precision_only_import_visible_fields(self):
        raw = dict(items=[dict(id=int(ONE), desc="玻璃灯 https://example.invalid/a", type="note",
                               author="示例讲师", authorId="private", cover="omit", playUrl="omit"),
                          dict(url=NOTE, title="二"), dict(aweme_id=THREE, title="三")])
        parsed = douyin.parse(json.dumps(raw))
        self.assertEqual(list(parsed), [ONE, TWO, THREE])
        self.assertEqual(parsed[ONE], dict(title="玻璃灯", kind="note", author="示例讲师"))
        self.assertEqual(parsed[TWO]["kind"], "note")
        self.assertNotIn("omit", str(parsed))

    def test_reject_nonworks_and_ambiguous_data(self):
        for value in (None, "", "[]", "{", "{}", "no links", BASE + "user/home",
                      VIDEO+"?modal_id="+TWO, VIDEO+"?modal_id="+ONE+"&modal_id="+TWO,
                      BASE+"collection/"+ONE, "https://v.douyin.com/example/",
                      "https://www.douyin.com.example.invalid/video/"+ONE,
                      VIDEO.replace("://", "://example@"),
                      json.dumps([dict(id=ONE, url="https://example.invalid/")]),
                      json.dumps([dict(id=ONE, url=NOTE)]), json.dumps([dict(id=ONE, type="album")]),
                      VIDEO + "\n" + "not a work", "Cookie: demo\n" + VIDEO, "1" * 21):
            with self.subTest(value=value), self.assertRaises(c.WatchError):
                douyin.parse(value)

    def test_only_explicit_share_resolution_sends_codes_no_query_or_clipboard(self):
        link = "https://v.douyin.com/Ab-cD_123/?unused=demo"
        text = "复制打开抖音，看看【示例的作品】玻璃布光 " + link + " 分享文字\n" + link
        with patch("http.client.HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = "https://www.iesdouyin.com/share/note/" + TWO + "/?from=example"
            with self.assertRaises(c.WatchError):
                douyin.parse(text)
            connect.assert_not_called()
            parsed = douyin.parse(douyin.expand_shares(text))
            self.assertEqual(parsed[TWO]["kind"], "note")
            self.assertEqual(parsed[TWO]["title"], "玻璃布光")
            connect.assert_called_once_with("v.douyin.com", timeout=6)
            connect.return_value.request.assert_called_once_with("GET", "/Ab-cD_123/", headers={"Connection": "close"})
            connect.return_value.close.assert_called_once()

    def test_expansion_rejects_foreign_links_and_stops_at_first_redirect(self):
        share = "https://v.douyin.com/example/"
        with patch("http.client.HTTPSConnection") as connect:
            for value in (share+" https://example.invalid/", "http://v.douyin.com/example/",
                          json.dumps([share]), "\n".join(share.rstrip("/") + str(i) for i in range(11))):
                with self.assertRaises(c.WatchError):
                    douyin.expand_shares(value)
            connect.assert_not_called()
            response = connect.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = "https://example.invalid/video/" + ONE
            with self.assertRaises(c.WatchError):
                douyin.expand_shares(share)
            connect.assert_called_once()
            connect.return_value.request.assert_called_once()

    def test_bounded(self):
        with self.assertRaises(c.WatchError):
            douyin.parse((ONE + "\n") * 2001)
        with patch.object(c, "MAX_FILE", 12), self.assertRaises(c.WatchError):
            douyin.parse(ONE)


class DouyinWorkflow(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = c.STORE / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        self.root = root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=tmp)))
        db = root / "db"
        for mod in (c, catalog, actions, prepare, server):
            for key, val in dict(STORE=db, INDEX=db/"catalog.json", NOTES=root/"notes", INBOX=root/"inbox").items():
                if hasattr(mod, key):
                    stack.enter_context(patch.object(mod, key, val))
        for key in ("ROOT", "DY", "BRIDGE", "ART"):
            stack.enter_context(patch.object(catalog, key, root/key))
        stack.enter_context(patch.object(online, "read_public", side_effect=AssertionError("unexpected network")))
        c.dump(online.feed_file(), prior())
        catalog.snapshot(True)

    def test_independent_batches_and_ai_handoff(self):
        bili = online.feed_file().read_bytes()
        first = douyin.sync(VIDEO + "\n" + NOTE + "\n" + ONE)
        self.assertEqual((first["inspected"], first["added"], first["ids"]), (2, 2, [ONE, TWO]))
        self.assertFalse(first["online"])
        second = douyin.sync(THREE)
        self.assertEqual(second["ids"], [THREE])
        self.assertEqual(douyin.sync(THREE)["added"], 0)
        self.assertEqual(douyin.state()["updates"], [THREE])
        original = online.updates(batch=first["lastChange"], source="dy")
        self.assertEqual([r["id"] for r in original], [ONE, TWO])
        self.assertEqual(original[1]["url"], NOTE)
        self.assertEqual([r["id"] for r in online.updates(since="2000-01-01", source="dy")], [THREE, ONE, TWO])
        self.assertEqual([r["id"] for r in online.updates()], [A, B])
        self.assertIn("updates --source dy --batch " + second["lastChange"], online.feed_request("dy"))
        self.assertIn("不更新收藏夹", online.feed_request("dy"))
        self.assertEqual(online.feed_file().read_bytes(), bili)

    def test_new_and_legacy_favorites_are_searchable_separately(self):
        folder = catalog.DY / "manifest"
        folder.mkdir(parents=True)
        (folder/"fav_api_2000-02-01.json").write_text(json.dumps(dict(items=[
            dict(id=ONE, type="video", desc="已有标题"), dict(id=THREE, type="note", desc="旧图文")])), encoding="utf8")
        catalog.snapshot(True)
        result = douyin.sync(ONE + " 重复标题\n" + NOTE + "\t新图文")
        self.assertEqual(result["ids"], [TWO])
        lib = Library(catalog.snapshot(True))
        self.assertEqual(lib.rows[ONE]["title"], "已有标题")
        self.assertEqual(lib.search(scope="dy-favorites")["total"], 3)
        self.assertEqual(lib.search(scope="dy-updates")["items"][0]["url"], NOTE)
        self.assertEqual(lib.search("新图文", scope="dy-updates")["total"], 1)
        self.assertEqual(lib.search(scope="updates")["total"], 2)
        self.assertEqual(lib.search(scope="dy-updates", source="bili")["total"], 0)
        self.assertFalse(lib.rows[TWO]["usable"])
        self.assertEqual(douyin.sync(ONE)["added"], 0)
        self.assertEqual(douyin.state()["updates"], [TWO])

    def test_removing_from_queue_preserves_favorite_and_discovery(self):
        actions.change_queue([VIDEO, NOTE])
        douyin.sync(VIDEO + "\n" + NOTE)
        before = douyin.location().read_bytes()
        actions.change_queue([VIDEO, NOTE], remove=True)
        lib = Library(catalog.snapshot())
        self.assertEqual(lib.search(scope="queue")["total"], 0)
        for scope in ("dy-favorites", "dy-updates"):
            self.assertEqual([r["id"] for r in lib.search(scope=scope)["items"]], [ONE, TWO])
        self.assertEqual([r["id"] for r in online.updates(source="dy")], [ONE, TWO])
        self.assertEqual(douyin.location().read_bytes(), before)

    def test_legacy_queued_favorite_allows_notes_and_survives_done(self):
        actions.change_queue([VIDEO, NOTE])
        douyin.sync(VIDEO + "\n" + NOTE)
        data = catalog.snapshot()
        for key in (ONE, TWO):
            data["rows"][key]["group"] = "新增"
        c.dump(c.INDEX, data)
        actions.save_note(ONE, "待核对白卡角度")
        actions.change_queue([VIDEO, NOTE], remove=True)
        self.assertIn(TWO, catalog.snapshot()["rows"])
        lib = Library(catalog.snapshot(True))
        self.assertEqual(lib.search("白卡角度", scope="notes")["total"], 1)
        self.assertEqual(lib.search(scope="dy-favorites")["total"], 2)

    def test_keeps_subtitles_and_queue(self):
        actions.change_queue([VIDEO], title="旧清单中的名称")
        sub = self.root / (ONE + ".srt")
        sub.write_text("1\n00:00:01,000 --> 00:00:03,000\n演示字幕\n", encoding="utf8")
        prepare.prepare_subtitle(catalog.snapshot(), sub, ONE)
        self.assertEqual(douyin.sync(VIDEO)["added"], 1)
        row = catalog.snapshot()["rows"][ONE]
        self.assertTrue(row["queued"])
        self.assertEqual(row["segments"][0][2], "演示字幕")
        self.assertEqual(row["title"], "旧清单中的名称")

    def test_abort_invalid_or_failed_update(self):
        douyin.sync(ONE)
        before = douyin.location().read_bytes(), c.INDEX.read_bytes()
        with self.assertRaises(c.WatchError):
            douyin.sync(NOTE + "\nhttps://v.douyin.com/demo/")
        with patch.object(catalog, "snapshot", side_effect=[catalog.snapshot(), c.WatchError("disk")]), \
                self.assertRaises(c.WatchError):
            douyin.sync(NOTE)
        self.assertEqual((douyin.location().read_bytes(), c.INDEX.read_bytes()), before)

    def test_notes_survive_refresh_for_link_only_favorites(self):
        douyin.sync(NOTE)
        actions.save_note(TWO, "画布比例待复核")
        lib = Library(catalog.snapshot(True))
        self.assertEqual(lib.search("画布比例", scope="notes")["total"], 1)
        self.assertEqual(lib.rows[TWO]["label"], "仅笔记")

    def test_retry_after_interrupted_catalog_write(self):
        before = c.INDEX.read_bytes()
        douyin.sync(NOTE)
        c.atomic(c.INDEX, before)
        self.assertEqual(douyin.sync(NOTE)["added"], 0)
        lib = Library(catalog.snapshot())
        self.assertEqual(lib.search(scope="dy-updates")["total"], 1)

    def test_status_separates_last_import_from_last_change(self):
        first = douyin.sync(NOTE)
        second = douyin.sync(NOTE)
        with redirect_stdout(io.StringIO()) as out:
            watch.run(watch.cli().parse_args(["status"]))
        self.assertIn(first["lastChange"], out.getvalue())
        self.assertIn(second["checked"], out.getvalue())

    def test_damaged_record_does_not_overwrite_catalog(self):
        before = c.INDEX.read_bytes()
        c.atomic(douyin.location(), "{")
        with self.assertRaises(c.WatchError):
            douyin.sync(NOTE)
        with self.assertRaises(c.WatchError):
            catalog.snapshot(True)
        self.assertEqual(c.INDEX.read_bytes(), before)

    def test_manual_only_and_local_queries(self):
        viewer = server.Viewer()
        for obj in ({}, {"text": VIDEO}, {"manual": "true", "text": VIDEO},
                    {"manual": True, "due": True, "text": VIDEO}, {"manual": True, "path": "a.txt"}):
            with self.assertRaises(c.WatchError):
                viewer.post("sync-dy", obj)
        with self.assertRaises(c.WatchError):
            viewer.post("sync", {"manual": True, "source": "dy"})
        self.assertFalse(douyin.location().exists())
        result = viewer.post("sync-dy", {"manual": True, "text": VIDEO})
        self.assertEqual(result["added"], 1)
        self.assertIn("--source dy", viewer.post("feed-request", {"source": "dy"})["text"])
        before = douyin.location().read_bytes()
        with redirect_stdout(io.StringIO()):
            for cmd in ("status", "updates --source dy", "refresh", "search --scope dy-updates"):
                self.assertEqual(watch.run(watch.cli().parse_args(cmd.split())), 0)
        self.assertEqual(douyin.location().read_bytes(), before)

    def test_no_background_or_file_share_resolution(self):
        viewer = server.Viewer()
        link = "https://v.douyin.com/example/"
        with patch.object(douyin, "resolve_share", return_value=NOTE) as expand:
            for payload in ({"manual": True, "text": link}, {"manual": True, "text": link, "resolveShares": "true"},
                            {"manual": True, "text": link, "resolveShares": True, "due": True}):
                with self.assertRaises(c.WatchError):
                    viewer.post("sync-dy", payload)
            with self.assertRaises(c.WatchError):
                watch.run(watch.cli().parse_args(["sync", "--source", "dy", "--resolve-shares", "--file", "list.txt"]))
            expand.assert_not_called()
            out = viewer.post("sync-dy", {"manual": True, "text": link, "resolveShares": True})
            self.assertEqual(out["ids"], [TWO])
            self.assertTrue(out["online"])
            with redirect_stdout(io.StringIO()):
                for cmd in ("status", "refresh", "updates --source dy"):
                    watch.run(watch.cli().parse_args(cmd.split()))
            expand.assert_called_once()
            self.assertNotIn("example", douyin.location().read_text(encoding="utf8"))

    def test_failed_short_link_does_not_import_other_links(self):
        douyin.sync(ONE)
        before = douyin.location().read_bytes(), c.INDEX.read_bytes()
        with patch.object(douyin, "resolve_share", side_effect=c.WatchError("unavailable")), self.assertRaises(c.WatchError):
            douyin.sync(NOTE + "\nhttps://v.douyin.com/demo/", resolve_shares=True)
        self.assertEqual((douyin.location().read_bytes(), c.INDEX.read_bytes()), before)

    def test_cli_explicit_file_and_stdin(self):
        selected = self.root / "清单.json"
        selected.write_text(json.dumps([int(ONE), NOTE]), encoding="utf-8-sig")
        for args, count in [(["--file", str(selected)], 2), (["--file", "-"], 1), ([ONE], 0)]:
            with patch("sys.stdin", io.StringIO(THREE)), redirect_stdout(io.StringIO()) as out:
                watch.run(watch.cli().parse_args(["sync", "--source", "dy", "--json", *args]))
                self.assertEqual(json.loads(out.getvalue())["added"], count)
        with self.assertRaises(c.WatchError):
            watch.run(watch.cli().parse_args(["sync", "--file", str(selected)]))

    def test_inbox_requires_one_file_and_explicit_command(self):
        c.INBOX.mkdir()
        with self.assertRaises(c.WatchError):
            douyin.from_file()
        (c.INBOX/"抖音收藏.txt").write_text(NOTE, encoding="utf8")
        catalog.snapshot(True)
        self.assertFalse(douyin.location().exists())
        with redirect_stdout(io.StringIO()):
            watch.run(watch.cli().parse_args(["sync", "--source", "dy"]))
        self.assertEqual(douyin.state()["updates"], [TWO])
        (c.INBOX/"抖音收藏.json").write_text("[]", encoding="utf8")
        with self.assertRaises(c.WatchError):
            douyin.from_file()


if __name__ == "__main__":
    unittest.main()
