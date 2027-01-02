"""Offline checks for time-focused, text-only handoffs."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import actions
from catalog import record
from search import Library


class Excerpts(unittest.TestCase):
    def setUp(self):
        key = "BV1TestFeed0"
        self.row = record(key, "模型对照", "bili", "公开夹")
        self.row.update(usable=True, label="字幕", subtitles=True, lines=[],
                        docs=[["使用笔记", "private.md"]],
                        segments=[[i, i+1, "对照说明" + str(i) + "字"*120, False] for i in range(81)])
        self.row["segments"][40][2] = "固定种子 2608"
        self.data = {"rows": {key: self.row}}

    def test_selected_search_hit_and_neighbors_survive_excerpt_budget(self):
        hit = Library(self.data).search("固定种子")["items"][0]["hit"]
        self.assertEqual(hit["start"], 40)
        text = actions.task([self.row["id"]], at=hit["start"], excerpts=self.data)
        self.assertIn("00:40 · 固定种子 2608", text)
        self.assertLess(text.index("说明39"), text.index("固定种子"))
        self.assertLess(text.index("固定种子"), text.index("说明41"))
        self.assertIn("省略", text)
        self.assertNotIn("private.md", text)

    def test_selected_time_beats_unrelated_facts_and_repeats(self):
        self.row["facts"] = [dict(time=i, text="背景信息"*100) for i in range(20)]
        self.row["facts"].append(dict(time=40, text="已复核种子"))
        self.row["segments"][39][2:] = ["重复文字", True]
        text = "\n".join(actions.excerpt_for_chat(self.row, 40.5, 5200))
        self.assertIn("固定种子 2608", text)
        self.assertIn("已复核种子", text)
        self.assertNotIn("重复文字", text)
        self.assertLessEqual(len(text), 5200)

    def test_zero_and_empty_window_and_restriction(self):
        self.row["segments"][0][2] = "从零开始"
        self.assertIn("从零开始", "\n".join(actions.excerpt_for_chat(self.row, 0, 5200)))
        empty = "\n".join(actions.excerpt_for_chat(self.row, 200, 5200))
        self.assertNotIn("固定种子", empty)
        self.assertIn("没有", empty)
        self.row["restricted"] = True
        self.assertNotIn("从零开始", "\n".join(actions.excerpt_for_chat(self.row, 0, 5200)))

    def test_long_warnings_cannot_displace_the_selected_line(self):
        self.row["warnings"] = ["很长的提示"*500]*4
        self.row["facts"] = [dict(time=40, text="第一行\n第二行")]
        text = actions.task([self.row["id"]], at=40, excerpts=self.data)
        self.assertIn("> 00:40 · 固定种子 2608", text)
        self.assertIn("\n> 第二行", text)
        lines = actions.excerpt_for_chat(self.row, 40, 5200)
        self.assertLessEqual(len("\n".join(lines)), 5200)


if __name__ == "__main__":
    unittest.main()
