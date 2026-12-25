# -*- coding: utf-8 -*-
"""图标匹配纯函数单测（不读取游戏资源包）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from lingyong import icons  # noqa: E402

try:
    import pypinyin  # noqa: F401
    HAS_PYPINYIN = True
except Exception:  # noqa: BLE001
    HAS_PYPINYIN = False


@unittest.skipUnless(HAS_PYPINYIN, "需要 pypinyin 才能计算中文拼音")
class IconPickTest(unittest.TestCase):
    def test_pinyin_of(self):
        self.assertEqual(icons.pinyin_of("貔貅"), "pixiu")
        self.assertEqual(icons.pinyin_of("万福娃娃 lv.2"), "wanfuwawa")
        self.assertEqual(icons.pinyin_of("马面·阿骐"), "mamianaqi")
        self.assertEqual(icons.pinyin_of(""), "")

    def test_pick_by_id_first(self):
        id_names = {1: "ID0001WanFuWaWa"}
        plain = {"wanfu": "WanFu"}
        self.assertEqual(icons.pick_icon_name("万福娃娃", 1, id_names, plain), "ID0001WanFuWaWa")

    def test_pick_by_pinyin_fallback(self):
        id_names = {999: "ID0999Other"}
        plain = {"kuailexiaoyao": "KuaiLeXiaoYao"}
        self.assertEqual(icons.pick_icon_name("快乐小妖", 5, id_names, plain), "KuaiLeXiaoYao")

    def test_pick_with_numeric_suffix(self):
        plain = {"pixiu1": "PiXiu1"}
        self.assertEqual(icons.pick_icon_name("貔貅", 112, {}, plain), "PiXiu1")

    def test_pick_unique_prefix_shortest(self):
        plain = {"pixiu": "PiXiu", "pixiu1": "PiXiu1", "pixiuzhang": "PiXiuZhang"}
        self.assertEqual(icons.pick_icon_name("貔貅", 112, {}, plain), "PiXiu")

    def test_pick_ambiguous_returns_none(self):
        orig = icons.pinyin_of
        icons.pinyin_of = lambda _name: "abc"
        try:
            self.assertIsNone(icons.pick_icon_name("任意", 1, {}, {"abcde": "X", "abcdf": "Y"}))
            self.assertEqual(icons.pick_icon_name("任意", 1, {}, {"abcde": "X"}), "X")
        finally:
            icons.pinyin_of = orig

    def test_pick_empty_name(self):
        self.assertIsNone(icons.pick_icon_name("", 5, {}, {"pixiu": "PiXiu"}))


if __name__ == "__main__":
    unittest.main()
