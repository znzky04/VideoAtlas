"""Run from assistant with py -3.13 -B -X utf8 -m unittest discover -s tests -v."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common as c
import actions
import catalog as cat
import prepare as prep
import search
import subtitles
import watch

BV = "BV1a2345678B"
DY = "7000000000000000001"
SRT = "1\n00:00:00,100 --> 00:00:00,800\n蓝色<b>玻璃</b>\n\n2\n00:00:01,000 --> 00:00:01,900\n高光不要过曝\n"


class KeysAndText(unittest.TestCase):
    def test_ids_and_page(self):
        for raw, key in [(BV, BV), (BV+"-p1",BV), (BV+" P2",BV+"-p2"),
                         ("https://www.bilibili.com/video/"+BV+"/?p=2&t=8",BV+"-p2"),
                         ("分享 https://www.douyin.com/note/"+DY+"?share=1",DY),
                         ("https://www.douyin.com/user/home?modal_id="+DY,DY)]:
            self.assertEqual(c.identity(raw),key)
            self.assertEqual(c.identity(c.public_url(key)),key)

    def test_unresolved(self):
        for raw in ("https://b23.tv/abc","https://v.douyin.com/demo/","https://invalid.test/video/"+BV,
                    BV+"-p0","https://www.bilibili.com/video/"+BV+"/?p=2&p=3"):
            self.assertIsNone(c.identity(raw))
            with self.assertRaises(c.WatchError):
                search.require_key(raw)

    def test_filename(self):
        self.assertEqual(prep.filename_key(Path(BV+"-p2 课程.mp4")),BV+"-p2")
        self.assertEqual(prep.filename_key(Path(DY+"-示例.mp4")),DY)
        self.assertIsNone(prep.filename_key(Path("自制课程.mp4")))
        with self.assertRaises(c.WatchError):
            prep.filename_key(Path(BV+"-p0.mp4"))

    def test_time(self):
        self.assertEqual(c.parse_time("1:02:03.25"),3723.25)
        self.assertEqual(c.timestamp(72),"01:12")
        self.assertEqual(c.timestamp(69.25),"01:09.25")
        for bad in ["","-1", "2:60", "nan", "inf", "a:b"]:
            with self.assertRaises(c.WatchError): c.parse_time(bad)

    def test_reject_outside_or_invalid_segments(self):
        r = cat.record(BV, "标题", "bili", "收藏", duration=10)
        raw = [{"start":0,"end":1,"text":"正常"},{"start":1,"end":2,"text":"正常"},
               {"start":8,"end":11,"text":"尾部越界"},{"start":10,"end":11,"text":"片外"},
               {"start":6,"end":4,"text":"逆序"},{"start":4,"end":None,"text":"单点"},None]
        cat.validate(r,raw)
        self.assertEqual(len(r["dropped"]),4)
        self.assertEqual(r["segments"][1][-1],True)
        self.assertEqual(r["segments"][-1],[4,None,"单点",False])
        self.assertNotIn("片外",str(r["segments"]))

    def test_vtt(self):
        text = "WEBVTT\r\n\r\nNOTE one\r\n\r\n00:01.300 --> 00:02.900 align:start\r\n你 &amp; 我"
        self.assertEqual(subtitles.parse(text)[0],dict(start=1.3,end=2.9,text="你 & 我"))
        with self.assertRaises(c.WatchError): subtitles.parse("00:00:03,000 --> 00:00:02,000\n逆序")

    def test_task_is_local_and_deduplicated(self):
        text = actions.task([BV,BV,DY],"draw","雨夜车站")
        self.assertEqual(text.count(BV),1)
        self.assertIn(DY,text)
        self.assertIn("ComfyUI",text)
        self.assertNotIn("https://",text)
        self.assertIn("雨夜车站",text)

    def test_imported_text_is_data(self):
        self.assertEqual(cat.clean("说明 https://example.invalid/watch?signed=1 结语"),"说明 结语")
        self.assertEqual(cat.clean("authorization: 示例字段"),"")
        self.assertEqual(cat.clean("<b>示例</b>"),"<b>示例</b>")

    def test_cross_segment(self):
        row=cat.record(BV,"教学","bili","收藏")
        row.update(segments=[[0,1,"一段微蓝",False],[1,2,"色玻璃",False]],lines=[],label="有片段",usable=True,noted=False)
        lib=search.Library({"rows":{BV:row}})
        result=lib.search("微蓝色玻璃")
        self.assertEqual(result["items"][0]["hit"]["kind"],"连续转写")

    def test_parameter_boundaries(self):
        cases = [
            ("分辨率 1024×1024", ["1024", "1024 1024", "1024x1024", "1024 X 1024"], ["10241024", "024"]),
            ("分辨率 1024 x 768", ["1024×768", "768", "1024*768", "768 1024"],
             ["1024 1024", "1024×1024", "768×1024", "768 X 1024"]),
            ("竖图 768 乘以 1024", ["768×1024", "768x1024"], ["1024×768"]),
            ("宽为 1024，另一个例子是 768", ["1024 768"], ["1024×768"]),
            ("步数 20，CFG 7", ["20 7", "步数 20 CFG 7"], ["207", "20 8"]),
            ("步数 20，7 秒", ["20 7", "7秒"], ["207", "7帧"]),
            ("显存 ６．５ ＧＢ，时长 1.5 秒", ["6.5GB", "显存6点5GB", "1.5秒"],
             ["5GB", "5秒", "6", "5", "1.5分钟", "6.5MB"]),
            ("ComfyUI v2.1.3 需要 5 GB", ["v2.1.3", "comfy 5GB"], ["v2.1", "v2.1.30", "3GB", "5GB 5"]),
        ]
        for text, matches, misses in cases:
            row = cat.record(BV, "教学", "bili", "收藏")
            row.update(segments=[[4, 6, text, False]], lines=[], usable=True)
            lib = search.Library({"rows": {BV: row}})
            for q in matches + misses:
                with self.subTest(text=text, q=q):
                    result = lib.search(q)
                    self.assertEqual(result["total"], int(q in matches))
                    if q in matches:
                        self.assertEqual(result["items"][0]["hit"]["start"], 4)

    def test_numbers_must_match_the_same_passage(self):
        row = cat.record(BV, "教学", "bili", "收藏")
        row.update(segments=[[0, 2, "显存 6.5GB", False], [10, 11, "显存 5 GB", False],
                             [11, 12, "步数为 20", False], [55, 57, "CFG 7", False]],
                   lines=[], usable=True)
        lib = search.Library({"rows": {BV: row}})
        self.assertEqual(lib.search("显存 5GB")["items"][0]["hit"]["start"], 10)
        self.assertEqual(lib.search("5GB 20")["items"][0]["hit"]["start"], 10)
        self.assertEqual(lib.search("20 7")["total"], 0)


class LocalWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        c.guard(60_000_000)
        folder = c.STORE / "tmp"
        folder.mkdir(exist_ok=True,parents=True)
        cls.all = tempfile.TemporaryDirectory(prefix="test-material-",dir=folder)
        cls.addClassCleanup(cls.all.cleanup)
        cls.base=Path(cls.all.name)
        cls.video=cls.base/"原视频.mp4"
        cls.second=cls.base/"另一版.mp4"
        cls.image=cls.base/"原图.jpg"
        cls.sound=cls.base/"仅音频.mp4"
        for file,args in [(cls.video,["-i","testsrc2=size=480x270:rate=10:duration=4","-c:v","libx264"]),
                          (cls.second,["-i","color=green:s=480x270:r=10:d=2","-c:v","libx264"]),
                          (cls.image,["-i","color=red:s=130x230","-frames:v","1"]),
                          (cls.sound,["-i","anullsrc=r=16000:cl=mono","-t","2","-c:a","aac"])]:
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi",*args,str(file)],
                           creationflags=c.CREATE_FLAGS,check=True,timeout=30)

    def setUp(self):
        self.sandbox=self.base/self._testMethodName
        self.sandbox.mkdir()
        self.db=self.sandbox/"store"
        self.notes=self.sandbox/"notes"
        self.inbox=self.sandbox/"inbox"
        self.inbox.mkdir()
        self.index=self.db/"catalog.json"
        mapping = dict(STORE=self.db, NOTES=self.notes, INBOX=self.inbox, INDEX=self.index)
        stack=ExitStack()
        self.addCleanup(stack.close)
        for mod in (c,cat,prep,actions,watch):
            for name,value in mapping.items():
                if hasattr(mod,name):stack.enter_context(patch.object(mod,name,value))
        for n in ("ROOT","DY","ART","BRIDGE"):stack.enter_context(patch.object(cat,n,self.sandbox/n))
        self.empty=cat.snapshot()
        self.assertEqual(self.empty["rows"],{})

    def process(self, *items, **kwargs):
        results=watch.process(items,lambda s: None,**kwargs)
        self.assertTrue(all("error" not in r for r in results),results)
        return results[0]

    def test_immutable_media_reimport_and_seek(self):
        before=c.digest(self.video)
        first=self.process(self.video)
        key=first["id"]
        self.assertTrue(self.process(self.video)["reused"])
        at=self.process(key,at=2.13)
        self.assertAlmostEqual(at["added"][0]["pts"],2.2)
        self.assertTrue(self.process(key,at=2.13)["reused"])
        self.assertEqual(len(cat.snapshot()["rows"][key]["frames"]),2)
        self.assertEqual(c.digest(self.video),before)
        with self.assertRaises(c.WatchError):prep.prepare(cat.snapshot(),key,at=4.1)

    def test_inbox_and_file_move(self):
        original = self.inbox/"含 空格的文件.mp4"
        shutil.copyfile(self.video,original)
        key=self.process(*prep.inbox_files())["id"]
        moved=self.inbox/"新位置.mp4"
        original.rename(moved)
        self.assertEqual(self.process(moved)["id"],key)
        self.assertEqual(cat.snapshot()["rows"][key]["video"],str(moved))
        with moved.open("ab") as f: f.write(b"changed")
        stale=cat.snapshot(True)["rows"][key]
        self.assertFalse(stale["usable"])
        self.assertIn("版本",str(stale["warnings"]))

    def test_nonempty_readable_only(self):
        p=self.inbox/"空文件.mp4"
        p.write_bytes(b"")
        with self.assertRaises(c.WatchError):prep.prepare(self.empty,p)
        p.write_bytes(b"not video")
        with self.assertRaises(c.WatchError):prep.prepare(self.empty,p)
        self.assertFalse((self.db/"prepared").exists())

    def test_protect_number_and_page(self):
        self.process(self.video,explicit=BV)
        self.process(self.second,explicit=BV+"-p2")
        with self.assertRaises(c.WatchError):prep.prepare(cat.snapshot(),self.second,explicit=BV)
        self.assertEqual(cat.snapshot()["rows"][BV]["duration"],4)
        self.assertEqual(cat.snapshot()["rows"][BV+"-p2"]["duration"],2)

    def test_queue_rebuild_and_remove(self):
        url="https://www.douyin.com/note/"+DY+"?share=example"
        actions.change_queue([BV,BV+"-p1",url])
        self.assertEqual(cat.snapshot(True)["info"]["queued"],2)
        self.assertEqual(cat.snapshot()["rows"][DY]["kind"],"note")
        self.assertNotIn("share",(self.db/"queue.json").read_text())
        self.process(self.video,explicit=BV)
        actions.change_queue([BV,DY],remove=True)
        self.assertIn(BV,cat.snapshot()["rows"])
        self.assertNotIn(DY,cat.snapshot()["rows"])
        self.assertEqual(cat.snapshot(True)["info"]["queued"],0)

    def test_group_photos(self):
        folder=self.inbox/DY
        folder.mkdir()
        for file in ("01.jpg","11.jpg","2.jpg"):shutil.copyfile(self.image,folder/file)
        self.assertEqual(self.process(*prep.inbox_files())["pictures"],3)
        self.assertTrue(self.process(folder)["reused"])
        row=cat.snapshot()["rows"][DY]
        self.assertEqual(row["label"],"本地图文")
        self.assertEqual([t for t,_ in row["frames"]],[None,None,None])
        self.assertIn("/note/",search.brief(row)["url"])

    def test_audio_track(self):
        key=self.process(self.sound,visuals_only=True)["id"]
        r=cat.snapshot()["rows"][key]
        self.assertEqual(r["label"],"本地音频")
        self.assertFalse(r["video"])
        with self.assertRaises(c.WatchError):prep.prepare(cat.snapshot(),key,at=0)

    def test_subtitles_only_and_pair(self):
        p=self.inbox/(BV+".srt")
        p.write_text(SRT,encoding="utf-8-sig")
        self.process(p)
        r=cat.snapshot()["rows"][BV]
        self.assertEqual(r["label"],"本地字幕")
        self.assertEqual(r["segments"][0][2],"蓝色玻璃")
        self.assertIn("导入字幕",actions.packet(r))
        q=self.inbox/(BV+".mp4")
        shutil.copyfile(self.video,q)
        self.process(p,q)
        r=cat.snapshot()["rows"][BV]
        self.assertTrue(r["video"])
        self.assertTrue(r["subtitles"])
        self.assertEqual(len(r["segments"]),2)
        self.assertTrue(self.process(q,p)["reused"])

    def test_subtitles_bypass_asr(self):
        media=self.inbox/"课程.mp4"
        sub=self.inbox/"课程.vtt"
        shutil.copyfile(self.sound,media)
        sub.write_text("WEBVTT\n\n"+SRT.replace(",","."),encoding="utf8")
        with patch.object(prep,"speech",side_effect=AssertionError):
            self.process(media,sub)
        row=next(iter(cat.snapshot()["rows"].values()))
        self.assertEqual(len(row["segments"]),2)
        self.assertEqual(row["label"],"本地音频")
        self.assertTrue(row["subtitles"])

    def test_failure_resumes_speech(self):
        done={"language":"zh","segments":[{"start":0,"end":.9,"text":"示范"}]}
        tail={"language":"zh","segments":[{"start":1,"end":1.9,"text":"续接"}]}
        with patch.object(prep,"CHUNK",1):
            with patch.object(prep,"speech",side_effect=[done,c.WatchError("中断测试")]):
                record=watch.process([self.sound],lambda s:None)[0]
            self.assertIn("中断",record["error"])
            failed=next(iter(cat.snapshot()["rows"].values()))
            self.assertIn("中断",str(failed["warnings"]))
            with patch.object(prep,"speech",return_value=tail) as worker:
                self.process(self.sound)
            self.assertEqual(worker.call_count,1)
            self.assertEqual(worker.call_args.args[1],1)
        r=next(iter(cat.snapshot()["rows"].values()))
        self.assertEqual(len(r["segments"]),2)
        self.assertNotIn("中断",str(r["warnings"]))

    def test_new_notes_searchable_and_versioned(self):
        key=self.process(self.video)["id"]
        first=actions.save_note(key,"蓝色车站",1.5)
        second=actions.save_note(key,"雨后的长椅")
        self.assertNotEqual(first,second)
        self.assertIn("蓝色车站",first.read_text(encoding="utf8"))
        lib=search.Library(cat.snapshot(True))
        self.assertEqual(lib.search("雨后的长椅",scope="notes")["items"][0]["id"],key)
        self.assertEqual(len(lib.rows[key]["docs"]),2)
        with self.assertRaises(c.WatchError):actions.save_note(key,"越界",99)
        with self.assertRaises(c.WatchError):actions.save_note(key,"")
        with self.assertRaises(c.WatchError):actions.save_note(key,"authorization: 不保存")

    def test_storage_and_rollback(self):
        before=self.index.read_bytes()
        with self.assertRaises(c.WatchError):c.atomic(self.sandbox/"not_allowed.md","x")
        with patch.object(c,"LIMIT",1):
            with self.assertRaises(c.WatchError):c.atomic(self.index,b"x")
        self.assertEqual(before,self.index.read_bytes())
        self.assertFalse(c.confined(self.db/".."/"old",self.db))

    def test_invalid_data_does_not_destroy_previous_snapshot(self):
        self.process(self.video)
        raw=self.index.read_bytes()
        with patch.object(cat,"attach_local",return_value=None):
            with self.assertRaises(c.WatchError):cat.build()
        self.assertEqual(raw,self.index.read_bytes())

    def test_task_batch_partial_failure(self):
        r=watch.process([self.inbox/"找不到.mp4", self.video],lambda s:None)
        self.assertIn("error",r[0])
        self.assertIn(r[1]["id"],cat.snapshot()["rows"])

    def test_locked_file_limit(self):
        with actions.writer():
            with self.assertRaises(c.WatchError):
                with actions.writer(timeout=0): pass


if __name__ == "__main__":
    unittest.main()
