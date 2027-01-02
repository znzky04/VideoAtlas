"""Offline contract checks using only disposable public-folder fixtures."""
from contextlib import ExitStack
from datetime import datetime, timedelta
import io
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import actions
import catalog
import common as c
import online
import prepare
import public_sample
import server
import watch
from search import Library

CFG = dict(owner="678", fid="12345")
LINK = online.folder_link(CFG)
NOW = "2026-12-27T09:00:00"
A,B,C,D,E,F = ("BV1TestFeed"+str(i) for i in range(6))


def capture(*keys, total=None):
    return dict(**CFG, title="我的测试夹", total=total or len(keys),
                rows=[dict(id=key,title="视频 "+key) for key in keys])


def prior():
    return online.merge(CFG, {}, capture(A,B,C,D), NOW, True, {C,D})


class Inputs(unittest.TestCase):
    def test_folder_normalizes_and_drops_tracking(self):
        self.assertEqual(online.folder_id(LINK + "&from=profile"), CFG)
        self.assertEqual(online.folder_id(f"[个人收藏]({LINK})"), CFG)
        self.assertNotIn("from", online.folder_link(online.folder_id(LINK + "&from=profile")))

    def test_rejects_unknown_or_ambiguous_destinations(self):
        for link in [LINK.replace(".com/", ".com.example/"), LINK+"&fid=99", LINK.replace("678", "abc"),
                     LINK.replace("https:", "http:"), LINK.replace("create","collect"),
                     "https://b23.tv/abc", "file:///tmp", "https://www.douyin.com/user/home", None]:
            with self.subTest(link=link), self.assertRaises(c.WatchError):
                online.folder_id(link)

    def test_keywords(self):
        self.assertEqual(online.keyword("  提示词   工作流 "), "提示词 工作流")
        for text in ("", ".", "/", "https://example.invalid/", "abc@example.invalid",
                     "本机/私人文件", "两行\n内容", "a"*91, "authorization: test"):
            with self.assertRaises(c.WatchError):
                online.keyword(text)

    def test_new_against_previous_snapshot(self):
        value=prior()
        self.assertEqual(value["updates"],[A,B])
        self.assertEqual(value["current"],[A,B,C,D])
        self.assertEqual(online.merge(CFG,{},capture(A,B,C,D),NOW,True,set())["updates"],[])

    def test_recheck_keeps_last_batch(self):
        old=prior()
        same=online.merge(CFG,old,capture(A,B,C,total=4),NOW,False,{C,D})
        self.assertEqual((same["added"],same["updates"],same["mode"]),(0,[A,B],"head"))
        self.assertEqual(same["current"],old["current"])

    def test_increment_overlapping_prefix(self):
        old=prior()
        new=online.merge(CFG,old,capture(E,F,A,B,C,total=6),NOW,False,{C,D})
        self.assertEqual(new["updates"],[E,F])
        self.assertEqual(new["current"],[E,F,A,B,C,D])
        self.assertEqual(old["current"],[A,B,C,D])

    def test_changed_order_or_total_triggers_recheck(self):
        for batch in (capture(A,C,B,total=4),capture(A,B,C,total=8),capture(C,D,E,total=4)):
            self.assertIsNone(online.merge(CFG,prior(),batch,NOW,False,set()))

    def test_unknown_owner_empty_partial_and_total(self):
        for batch in (dict(capture(A,B), owner="222"),capture(A,B,total=4),capture(),capture(A,B,total=1)):
            with self.assertRaises(c.WatchError):
                online.merge(CFG,prior(),batch,NOW,True,set())

    def test_full_read_requires_a_reason_for_the_gap(self):
        incomplete = dict(capture(A, B, total=12), rendered=2, skipped=0, endSeen=False)
        for batch in (incomplete, dict(incomplete, rendered=12, skipped=1),
                      dict(incomplete, endSeen="false")):
            with self.subTest(batch=batch), self.assertRaises(c.WatchError):
                online.merge(CFG, {}, batch, NOW, True, set())
        for batch in (dict(incomplete, endSeen=True), dict(incomplete, rendered=12, skipped=10)):
            full = online.merge(CFG, {}, batch, NOW, True, set())
            self.assertEqual((full["current"], full["total"]), ([A, B], 12))
        # A stable unreadable tail is normal, including when new readable cards arrive.
        new = online.merge(CFG, full, capture(C, A, B, total=13), NOW, True, set())
        self.assertEqual((new["updates"], new["previousMissing"]), ([C], 0))
        for batch in (capture(C, A, B, total=14), capture(C, D, B, total=13)):
            with self.assertRaises(c.WatchError):
                online.merge(CFG, new, batch, NOW, True, set())

    def test_disappeared_stays_in_history_and_does_not_duplicate(self):
        old=prior()
        fewer=online.merge(CFG,old,capture(A,C,D),NOW,True,{C,D})
        self.assertNotIn(B,fewer["current"])
        self.assertIn(B,fewer["entries"])
        self.assertEqual(fewer["previousMissing"],1)
        restored=online.merge(CFG,fewer,capture(B,A,C,D),NOW,True,{C,D})
        self.assertEqual(restored["added"],0)

    def test_public_fields_only(self):
        items=online.normalize([{"id":A,"title":"测试 https://example.invalid/a?b=2","unneeded":"omit"},
                                {"id":A,"title":"重复"}, {"id":"not-a-video"}],"bili",8)
        self.assertEqual(list(items),[A])
        self.assertEqual(items[A]["title"],"测试")
        self.assertNotIn("omit",str(items))
        self.assertNotIn("example",str(items))

    def test_sample_boundary(self):
        with self.assertRaises(c.WatchError):
            public_sample.check_range({"start":0,"end":35,"duration":60})
        with self.assertRaises(c.WatchError):
            public_sample.check_range({"start":0,"end":24,"duration":21})


class PublicWorkflow(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        tmp=c.STORE/"tmp"
        tmp.mkdir(parents=True,exist_ok=True)
        root=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=tmp,prefix="public-check-")))
        self.root=root
        db=root/"db"
        for mod in (c,catalog,actions,prepare):
            for attr,obj in dict(STORE=db,INDEX=db/"catalog.json",NOTES=root/"notes",INBOX=root/"inbox").items():
                if hasattr(mod,attr):stack.enter_context(patch.object(mod,attr,obj))
        for attr in ("ROOT","DY","BRIDGE","ART"):
            stack.enter_context(patch.object(catalog, attr, root/attr))
        stack.enter_context(patch.object(online,"baseline",return_value={C,D}))
        c.dump(online.feed_file(),prior())
        catalog.snapshot(True)

    def test_offline_views_ignore_legacy_auto_flag(self):
        feed = online.state()
        feed.update(auto=True, checked="2001-01-01T00:00:00")
        c.dump(online.feed_file(), feed)
        before = online.feed_file().read_bytes()
        with patch.object(online, "read_public", side_effect=AssertionError), patch("sys.stdout", new_callable=io.StringIO):
            self.assertFalse(online.summary(online.state())["auto"])
            self.assertNotIn("interval", online.summary(feed))
            for cmd in ("status", "updates", "refresh", "search --scope updates"):
                self.assertEqual(watch.run(watch.cli().parse_args(cmd.split())), 0)
            self.assertIn("不更新收藏夹", online.feed_request())
            self.assertEqual(before, online.feed_file().read_bytes())

    def test_scheduled_and_unmarked_requests_are_rejected(self):
        with patch.object(online, "read_public", side_effect=AssertionError), patch.object(server, "INDEX", c.INDEX):
            viewer = server.Viewer()
            for action, payload in [("auto", {"enabled": True}), ("sync", {}), ("sync", {"due": True}),
                                    ("sync", {"manual": True, "due": True}), ("sync", {"manual": "true"})]:
                with self.subTest(payload=payload), self.assertRaises(c.WatchError):
                    viewer.post(action, payload)
            with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
                watch.cli().parse_args(["sync", "--due"])

    def test_new_source_and_explicit_cli_check_stay_manual(self):
        self.assertFalse(online.summary({})["auto"])
        self.assertFalse(prior()["auto"])
        with patch.object(online, "read_public", return_value=capture(E,A,B,C,D)) as fetch, \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(watch.run(watch.cli().parse_args(["sync", "--full"])), 0)
            fetch.assert_called_once()
        self.assertEqual(online.state()["updates"], [E])
        self.assertFalse(online.state()["auto"])

    def test_failure_preserves_last_good_copy(self):
        before=online.feed_file().read_bytes(), c.INDEX.read_bytes()
        with patch.object(online,"read_public",side_effect=c.WatchError("offline")), self.assertRaises(c.WatchError):
            online.sync()
        self.assertEqual((online.feed_file().read_bytes(),c.INDEX.read_bytes()),before)
        with patch.object(online,"read_public",return_value=capture(E,A,B,C,D)), \
                patch.object(catalog,"snapshot",side_effect=c.WatchError("disk")), self.assertRaises(c.WatchError):
            online.sync(full=True)
        self.assertEqual((online.feed_file().read_bytes(),c.INDEX.read_bytes()),before)

    def test_unfinished_scroll_cannot_replace_a_known_tail(self):
        before = online.feed_file().read_bytes(), c.INDEX.read_bytes()
        for keys in ((E,A,B,C), (F,E,A,B,C)):
            raw = dict(capture(*keys, total=len(keys)+1), rendered=len(keys), skipped=0, endSeen=False)
            with self.subTest(keys=keys), patch.object(online, "read_public", return_value=raw) as fetch:
                with self.assertRaises(c.WatchError):
                    online.sync(full=True)
                fetch.assert_called_once()
                self.assertEqual((online.feed_file().read_bytes(), c.INDEX.read_bytes()), before)

    def test_retry_repairs_interrupted_catalog_without_new_discoveries(self):
        before = c.INDEX.read_bytes()
        with patch.object(online, "read_public", return_value=capture(E,A,B,C,D)) as fetch:
            first = online.sync(full=True)
            c.atomic(c.INDEX, before)  # process stopped after public.json, before catalog.json
            retry = online.sync(full=True)
            self.assertEqual((retry["changed"], retry["added"], retry["ids"]), (True, 0, []))
            self.assertEqual(retry["lastChange"], first["lastChange"])
            self.assertEqual([row["id"] for row in online.updates()], [E])
            rows = Library(catalog.snapshot()).search(scope="updates")["items"]
            self.assertEqual([row["id"] for row in rows], [E])
            with patch.object(catalog, "build", side_effect=AssertionError("unnecessary rebuild")):
                self.assertFalse(online.sync(full=True)["changed"])
            self.assertEqual(fetch.call_count, 3)

    def test_same_second_discoveries_preserve_both_batch_links(self):
        feed = online.merge(CFG, online.state(), capture(E,A,B,C,D), NOW, True, {C,D})
        c.dump(online.feed_file(), feed)
        catalog.snapshot(True)
        self.assertEqual([row["id"] for row in online.updates(batch=NOW)], [A,B])
        self.assertEqual([row["id"] for row in online.updates()], [E])
        self.assertEqual([row["id"] for row in online.updates(since=NOW[:10])], [E,A,B])
        self.assertIn("updates --batch " + feed["lastChange"], online.feed_request())
        self.assertEqual(feed["entries"][E]["first"], feed["lastChange"])

    def test_explicit_source_only(self):
        with patch.object(online,"read_public",side_effect=AssertionError), self.assertRaises(c.WatchError):
            online.sync(LINK.replace("12345","23456"))

    def test_literal_in_queue(self):
        actions.change_queue([F],title="工作流 <b>示例</b>",author="演示")
        self.assertIn("<b>",catalog.snapshot(True)["rows"][F]["title"])
        actions.change_queue([F],remove=True)
        self.assertNotIn(F,catalog.snapshot()["rows"])

    def test_public_results_are_transient_and_can_partially_fail(self):
        a=c.INDEX.read_bytes()
        with patch.object(online,"read_public",side_effect=[
                {"rows":[dict(id=E,title="工作流讲解"),dict(id=F,title="跑题")]},c.WatchError("受限")]):
            result=online.discover("工作流","all")
        self.assertEqual([r["id"] for r in result["results"][0]["items"]],[E])
        self.assertTrue(result["results"][1]["error"])
        self.assertEqual(a,c.INDEX.read_bytes())

    def test_index_order_and_dedup(self):
        with patch.object(online,"read_public",return_value=capture(E,A,B,C,D)):
            self.assertEqual(online.sync(full=True)["added"],1)
            self.assertEqual(online.sync(full=True)["added"],0)
        lib=Library(catalog.snapshot())
        self.assertEqual([r["id"] for r in lib.search(scope="public")["items"]],[E,A,B,C,D])
        self.assertEqual([r["id"] for r in lib.search(scope="updates")["items"]],[E])
        self.assertEqual(lib.search(scope="queue")["total"],0)

    def test_sample_offset_reuse_and_local_subtitle_precedence(self):
        data=dict(id=A, start=.5, end=25.9, duration=100, title="测试",text="测试简介")
        speech=dict(segments=[dict(start=1,end=2,text="画面演示"),dict(start=24,end=27,text="越界")])
        public_sample.save_sample(A,data,speech,NOW)
        d=catalog.snapshot(True)
        self.assertEqual(d["rows"][A]["segments"],[[1.5,2.5,"画面演示",False]])
        self.assertIn("只检查了公开开头",actions.packet(d["rows"][A]))
        with patch.object(public_sample,"read_public",side_effect=AssertionError):
            self.assertTrue(public_sample.sample(A)["reused"])
        sub=self.root/(A+".srt")
        sub.write_text("1\n00:00:31,000 --> 00:00:35,000\n本地完整字幕\n",encoding="utf8")
        self.assertFalse(prepare.prepare_subtitle(d,sub,A)["reused"])
        row=catalog.snapshot(True)["rows"][A]
        self.assertNotIn("sample",row)
        self.assertEqual(row["segments"][0][2],"本地完整字幕")
        self.assertTrue(row["subtitles"])

    def test_restrict_sample_to_feed_or_queue(self):
        with patch.object(public_sample,"read_public",side_effect=AssertionError), self.assertRaises(c.WatchError):
            public_sample.sample(F)
        with self.assertRaises(c.WatchError):
            public_sample.save_sample(A,dict(id=B,start=0,end=9,duration=20),{},NOW)

    def test_status_separates_last_check_from_discovery(self):
        with patch.object(online, "read_public", return_value=capture(A,B,C,D)):
            self.assertEqual(online.sync(full=True)["added"], 0)
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            watch.run(watch.cli().parse_args(["status"]))
        self.assertIn("当次新增 0 项", output.getvalue())
        self.assertIn(f"发现于 {NOW}，共 2 项", output.getvalue())

    def test_batch_clock_and_copy_prompt(self):
        feed=online.state()
        first=feed["lastChange"]
        self.assertIn("updates --batch "+first, online.feed_request())
        later=(datetime.fromisoformat(first)+timedelta(days=2)).isoformat()
        feed=online.merge(CFG,feed,capture(E,A,B,C,D),later,True,{C,D})
        c.dump(online.feed_file(),feed)
        catalog.snapshot(True)
        self.assertEqual([x["id"] for x in online.updates(batch=first)],[A,B])
        self.assertEqual([x["id"] for x in online.updates(since=first[:10])],[E,A,B])
        self.assertEqual([x["id"] for x in online.updates()],[E])
        with self.assertRaises(c.WatchError):
            online.updates(since="invalid")
        with self.assertRaises(c.WatchError):
            online.updates(batch="not-a-batch")

    def test_original_video_gets_own_frames_and_speech(self):
        public_sample.save_sample(A,dict(id=A,start=.2,end=3.6,duration=4),
                                  dict(segments=[dict(start=.2,end=.9,text="短片")]),NOW)
        d=catalog.snapshot(True)
        movie=self.root/(A+".mp4")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                        "testsrc2=size=160x90:rate=5:duration=4","-f","lavfi","-i",
                        "anullsrc=r=16000:cl=mono","-t","4","-c:v","libx264","-c:a","aac",
                        str(movie)],check=True,timeout=25,creationflags=c.CREATE_FLAGS)
        with patch.object(prepare,"speech",return_value={"segments":[dict(start=2,end=3,text="完整录音")]}) as worker:
            prepare.prepare(d,movie)
            self.assertTrue(worker.called)
        row=catalog.snapshot(True)["rows"][A]
        self.assertNotIn("sample",row)
        self.assertEqual(row["segments"][0][2],"完整录音")
        self.assertTrue(row["video"] and row["frames"])
        self.assertTrue((c.STORE/"public_samples"/A/"sample.json").is_file())

    def test_explicit_check_and_rollover(self):
        feed=online.state()
        feed.update(auto=True, checked=(datetime.now()-timedelta(minutes=6)).isoformat(),
                    fullAt=(datetime.now()-timedelta(minutes=12)).isoformat())
        c.dump(online.feed_file(),feed)
        with patch.object(online,"read_public",side_effect=[capture(C,B,A,total=4),capture(C,B,A,D)]) as calls:
            self.assertEqual(online.sync()["added"],0)
            self.assertEqual([v.args[0]["full"] for v in calls.call_args_list],[False,True])
        self.assertEqual(online.state()["current"],[C,B,A,D])
        self.assertFalse(online.state()["auto"])

    def test_damaged_feed_fails_closed(self):
        previous=c.INDEX.read_bytes()
        c.atomic(online.feed_file(),"{")
        with self.assertRaises(c.WatchError):
            online.state()
        with self.assertRaises(c.WatchError):
            catalog.snapshot(True)
        self.assertEqual(previous,c.INDEX.read_bytes())


if __name__=="__main__":
    unittest.main()
