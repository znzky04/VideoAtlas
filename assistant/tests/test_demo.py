"""End-to-end regression using only two bundled, original subtitle files."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1]


class OfflineDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = APP / "_local" / "tmp"
        tmp.mkdir(exist_ok=True, parents=True)
        folder = tempfile.TemporaryDirectory(prefix="portable-", dir=tmp)
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name) / "临时 资料库"
        cls.app = cls.root / "assistant"
        cls.app.mkdir(parents=True)
        for name in ("common", "catalog", "watch", "online", "douyin", "dy_account", "dy_client",
                     "actions", "prepare", "search", "subtitles"):
            shutil.copyfile(APP / (name + ".py"), cls.app / (name + ".py"))
        cls.files = [APP.parent / "examples" / name for name in ("示例 · 比较模型.srt", "示例 · 玻璃布光.vtt")]
        # Old installations sometimes had data in an adjacent project. It must stay out.
        decoy = cls.root.parent / "dy-fav" / "manifest"
        decoy.mkdir(parents=True)
        (decoy / "collection.json").write_text(
            json.dumps({"items": [{"id": "7000000000000000001", "desc": "unrelated"}]}), encoding="utf8")

    def run_cli(self, *args):
        run = subprocess.run([sys.executable, "-B", "-S", "-X", "utf8", str(self.app / "watch.py"),
                              *map(str, args), "--json"], cwd=self.root, timeout=20,
                             encoding="utf8", capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_first_run_to_reuse(self):
        before = self.run_cli("status")
        self.assertEqual(before["counts"], {})
        self.assertEqual(self.run_cli("dy-status"), {"active": False, "needsScan": False, "needsSetup": True})
        self.assertFalse((self.app / "_local" / "douyin-runtime.json").exists())
        self.assertEqual(before["feed"], {"configured": False, "auto": False})
        first = self.run_cli("prepare", *self.files)
        self.assertTrue(all(not r["reused"] for r in first))
        self.assertTrue(all(r["reused"] for r in self.run_cli("prepare", *self.files)))
        self.assertEqual(self.run_cli("refresh")["counts"], {"local": 2})
        for term, index, second in [
            ("固定种子", 0, 4), ("2608", 0, 4), ("并排", 0, 9), ("随机种子", 0, 14),
            ("蓝色玻璃", 1, 0), ("柔光", 1, 4), ("高光过曝", 1, 9), ("相机位置", 1, 14),
        ]:
            with self.subTest(term=term):
                row = self.run_cli("search", term)["items"][0]
                self.assertEqual((row["id"], row["hit"]["start"]), (first[index]["id"], second))
        self.assertEqual(self.run_cli("search", "雷达遥测数据")["total"], 0)
        key = first[0]["id"]
        self.run_cli("note", key, "仅存在于测试笔记的文字")
        self.assertEqual(self.run_cli("search", "测试笔记")["items"][0]["id"], key)
        prompt = self.run_cli("task", key, "--excerpts")["prompt"]
        self.assertIn("2608", prompt)
        self.assertNotIn("测试笔记", prompt)
        self.assertNotIn(str(self.root), prompt)


if __name__ == "__main__":
    unittest.main()
