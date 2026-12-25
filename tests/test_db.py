# -*- coding: utf-8 -*-
"""离线单测：数据库扫描 / 构建 / 缓存 / 护栏 / 输出文件（不依赖游戏安装目录）。"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from lingyong import core, db  # noqa: E402

HEX_A = "a" * 32
HEX_B = "b" * 32


def pack_entry(key: str, vals: list[str], *, bad_len: bool = False, bad_values: bool = False,
               bad_count: bool = False) -> bytes:
    """按游戏词条的二进制格式打包一条记录，便于离线构造测试文件。"""
    kb = key.encode("ascii")
    b = bytearray()
    b += (len(kb) + (7 if bad_len else 0)).to_bytes(4, "little") + kb
    while len(b) % 4:
        b.append(0)
    b += (1 if bad_values else 0).to_bytes(4, "little")
    b += (0 if bad_count else len(vals)).to_bytes(4, "little")
    for v in vals:
        raw = v.encode("utf-8")
        b += len(raw).to_bytes(4, "little") + raw
        while len(b) % 4:
            b.append(0)
    return bytes(b)


def sample_buffer() -> bytes:
    parts = [
        # 灵俑：同一 id 两个 slug（lv.2 应为主记录），走长命名空间
        pack_entry(f"LingYong/Individual/1_{HEX_A}/Name", ["万福娃娃", "Wan Fu Wa Wa"]),
        pack_entry(f"LingYong/Individual/1_{HEX_A}/Description", ["你每有1张万张，倍率+15%。", "+15% Value per Wan tile."]),
        pack_entry(f"LingYong/Individual/1_{HEX_B}/Name", ["万福娃娃 lv.2", "Wan Fu Wa Wa lv.2"]),
        pack_entry(f"LingYong/Individual/1_{HEX_B}/Description",
                   ["<Term Default=11>底分</Term> +15%", "Value +15%"]),
        # 灵俑：短命名空间（没有 Individual/）
        pack_entry(f"LingYong/30044_{HEX_A}/Name", ["回魂", "Soul Return"]),
        # 遗物 / 祭品（描述里带富文本标签）/ 番种 / 角色（两个 slug + 别名）/ 成就 / 天赋 / 术语
        pack_entry(f"Relic/Individual/2001_{HEX_A}/Name", ["竹餐篮", "Bamboo Basket"]),
        pack_entry(f"Relic/Individual/2001_{HEX_A}/Description", ["每场战斗后回复1点命。", "Heal 1 Hp after each battle."]),
        pack_entry(f"Offering/Individual/3001_{HEX_A}/Name", ["树莓", "Raspberry"]),
        pack_entry(f"Offering/Individual/3001_{HEX_A}/Description",
                   ["<textFormat=3>+15%</textFormat> 底分", "+15% Value"]),
        pack_entry("FanXing/101_dasixi/Name", ["大四喜", "Big Four Winds"]),
        pack_entry("FanXing/101_dasixi/Description", ["由4组风牌刻子组成。", "Four wind triplets."]),
        pack_entry("RoleAvatar/10_maMian/Name", ["马面·阿骐", "Ma Mian A Qi"]),
        pack_entry("RoleAvatar/10_alt/Name", ["别名阿骐"]),
        pack_entry("Achievement/1001/Name", ["修途·壹", "Path I"]),
        pack_entry("Achievement/1001/Description", ["完成1局游戏。", "Finish 1 game."]),
        pack_entry("Talent/5/Name", ["天赋五"]),
        pack_entry(f"ShuYu/1_{HEX_A}/Name", ["镇邪", "Ward"]),
        pack_entry(f"ShuYu/1_{HEX_A}/Description", ["克制邪祟。", "Repel evil."]),
        # 难度规则：Level0 有奖励+惩罚，Level1 只有奖励
        pack_entry("Difficulty/Level0/RewardDescription", ["修为获取量为100%"]),
        pack_entry("Difficulty/Level0/PunishmentDescription", ["初始携带祭品【枸杞】"]),
        pack_entry("Difficulty/Level1/RewardDescription", ["修为获取量为120%", "Merits acquisition is 120%"]),
        # 异常记录：前缀长度不对（应被忽略）、结构不符（应计入 failed）
        pack_entry(f"Relic/Individual/9001_{HEX_A}/Name", ["坏长度", "Bad Len"], bad_len=True),
        pack_entry(f"Relic/Individual/9002_{HEX_A}/Name", ["坏结构", "Bad Values"], bad_values=True),
        pack_entry(f"Relic/Individual/9003_{HEX_A}/Name", ["坏条数", "Bad Count"], bad_count=True),
    ]
    return b"".join(parts)


def merge_like_collect(records: list[tuple]) -> dict:
    merged: dict[tuple, tuple] = {}
    for cat, ident, slug, sub, vals, key_text, src in records:
        key = (cat, ident, slug, sub)
        score = sum(1 for v in vals if isinstance(v, str) and v.strip())
        prev = merged.get(key)
        if prev is None or score > prev[0]:
            merged[key] = (score, vals, key_text, src)
    return merged


class DbParseBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.bin_path = Path(cls.tmp.name) / "sharedassets0.assets"
        cls.bin_path.write_bytes(sample_buffer())
        cls.records, cls.failed = db.scan_file(cls.bin_path)
        cls.merged = merge_like_collect(cls.records)
        cls.built = db.build(cls.merged, Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_scan_counts_and_failures(self):
        by_cat = {}
        for rec in self.records:
            by_cat[rec[0]] = by_cat.get(rec[0], 0) + 1
        # 灵俑 5 条（长命名空间 4 + 短命名空间 1）、遗物 2、祭品 2、番种 2、角色 2、成就 2、天赋 1、术语 2、难度 3
        self.assertEqual(by_cat.get("lingyong"), 5)
        self.assertEqual(by_cat.get("relic"), 2)       # 前缀长度不对的 3 条不计入
        self.assertEqual(by_cat.get("offering"), 2)
        self.assertEqual(by_cat.get("fanzhong"), 2)
        self.assertEqual(by_cat.get("role"), 2)
        self.assertEqual(by_cat.get("achievement"), 2)
        self.assertEqual(by_cat.get("talent"), 1)
        self.assertEqual(by_cat.get("shuyu"), 2)
        self.assertEqual(by_cat.get("difficulty"), 3)
        self.assertEqual(self.failed.get("relic"), 2)  # bad_values + bad_count

    def test_short_namespace_lingyong_captured(self):
        ly = self.built["kinds"]["lingyong"]["items"]
        by_id = {it["id"]: it for it in ly}
        self.assertIn(30044, by_id)
        self.assertEqual(by_id[30044]["name_cn"], "回魂")
        self.assertEqual(by_id[30044]["category"], "other")

    def test_lingyong_primary_and_variants(self):
        ly = self.built["kinds"]["lingyong"]["items"]
        by_id = {it["id"]: it for it in ly}
        it = by_id[1]
        self.assertEqual(it["name_cn"], "万福娃娃")
        self.assertEqual(it["kind"], "lingyong")
        self.assertEqual(it["category"], "base")
        self.assertEqual(it["variants"], 2)
        self.assertEqual(it["level"], "2")              # lv.2 为主记录
        self.assertEqual(it["desc_cn"], "底分 +15%")     # 标签被清成纯文本
        self.assertTrue(it["has_desc"])
        prim = [v for v in it["variant_list"] if v["is_primary"]]
        self.assertEqual(len(prim), 1)
        self.assertEqual(prim[0]["level"], 2)

    def test_other_kinds_and_aliases(self):
        kinds = self.built["kinds"]
        relic = kinds["relic"]["items"][0]
        self.assertEqual((relic["kind"], relic["name_cn"], relic["desc_cn"]), ("relic", "竹餐篮", "每场战斗后回复1点命。"))
        off = kinds["offering"]["items"][0]
        self.assertEqual(off["desc_cn"], "+15% 底分")
        fz = kinds["fanzhong"]["items"][0]
        self.assertEqual(fz["name_cn"], "大四喜")
        role = kinds["role"]["items"][0]
        self.assertEqual(role["name_cn"], "马面·阿骐")
        self.assertIn("别名阿骐", role["aliases"])
        ach = kinds["achievement"]["items"][0]
        self.assertEqual(ach["name_cn"], "修途·壹")
        tal = kinds["talent"]["items"][0]
        self.assertEqual(tal["name_cn"], "天赋五")
        self.assertEqual(tal["desc_cn"], "")
        sy = kinds["shuyu"]["items"][0]
        self.assertEqual(sy["name_cn"], "镇邪")
        self.assertEqual(list(kinds.keys()), db.KIND_ORDER)
        self.assertEqual(self.built["counts"]["lingyong"], 2)

    def test_difficulty_rules(self):
        rules = self.built["difficulty_rules"]
        self.assertEqual(sorted(rules.keys()), ["0", "1"])
        self.assertEqual(rules["0"]["reward"], "修为获取量为100%")
        self.assertEqual(rules["0"]["punishment"], "初始携带祭品【枸杞】")
        self.assertEqual(rules["1"]["reward_en"], "Merits acquisition is 120%")
        self.assertEqual(rules["1"]["punishment"], "")

    def test_failed_empty_entries_ignored(self):
        # 空值数组（只有空白）不应生成条目，也不应让 build 崩溃
        bad = pack_entry("Talent/9/Name", ["   "])
        p = Path(self.tmp.name) / "extra.assets"
        p.write_bytes(bad)
        recs, failed = db.scan_file(p)
        self.assertEqual(recs, [])
        self.assertEqual(failed.get("talent"), 1)


class CacheAndGuardTest(unittest.TestCase):
    def _payload(self, counts=None):
        return {
            "schema": db.SCHEMA,
            "version": "test",
            "counts": counts or {"lingyong": 10, "relic": 5},
            "categories": {
                "lingyong": {"label": "灵俑", "items": [{
                    "id": 1, "kind": "lingyong", "kind_label": "灵俑", "name_cn": "万福娃娃",
                    "category": "base", "category_label": "灵俑", "has_desc": True,
                }]},
            },
            "difficulty_rules": {"0": {"reward": "r", "punishment": "p", "reward_en": "", "punishment_en": ""}},
            "generated_at": "2026-01-01 00:00:00",
            "game_dir": "G",
            "data_dir": "G/D",
        }

    def test_count_regressions(self):
        old = {"counts": {"lingyong": 494, "relic": 172, "offering": 84, "talent": 24}}
        # 少 94 条（<90%）→ 报警
        self.assertEqual(db.count_regressions(old, {"lingyong": 400, "relic": 172, "offering": 84, "talent": 24}),
                         [("lingyong", 494, 400)])
        # 少 2 条（不足 3 条）→ 不报警
        self.assertEqual(db.count_regressions(old, {"lingyong": 492, "relic": 172, "offering": 84, "talent": 24}), [])
        # 少 10%（未低于 90%）→ 不报警
        self.assertEqual(db.count_regressions(old, {"lingyong": 445, "relic": 172, "offering": 84, "talent": 24}), [])
        # 多个类别同时骤降
        drops = db.count_regressions(old, {"lingyong": 300, "relic": 100, "offering": 84, "talent": 10})
        self.assertEqual([d[0] for d in drops], ["lingyong", "relic", "talent"])

    def test_cache_regression_exception_message(self):
        exc = db.CacheRegression({"lingyong": 494}, {"lingyong": 100}, [("lingyong", 494, 100)])
        self.assertIn("灵俑 494 → 100", str(exc))
        self.assertEqual(exc.drops, [("lingyong", 494, 100)])

    def test_cache_roundtrip_and_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            self.assertIsNone(db.load_cache(out))           # 不存在
            payload = self._payload()
            written = db.write_outputs(payload, out)
            self.assertTrue(Path(written["json"]).exists())
            self.assertTrue(Path(written["csv"]).exists())
            self.assertTrue(Path(written["report"]).exists())
            # 旧版灵俑表缓存应被清理
            (out / "lingyong_id_name.json").write_text("{}", "utf-8")
            (out / "lingyong_id_name.csv").write_text("x", "utf-8")
            db.write_outputs(payload, out)
            self.assertFalse((out / "lingyong_id_name.json").exists())
            self.assertFalse((out / "lingyong_id_name.csv").exists())

            loaded = db.load_cache(out)
            self.assertIsNotNone(loaded)
            res = db.cached_to_result(loaded, out)
            self.assertTrue(res["from_cache"])
            self.assertEqual(res["counts"]["lingyong"], 1)
            self.assertEqual(res["items"][0]["name_cn"], "万福娃娃")
            self.assertEqual(res["difficulty_rules"]["0"]["reward"], "r")
            self.assertTrue(res["files"]["csv"].endswith("database.csv"))
            self.assertIsNone(res["coverage"])

            # CSV：表头 + 1 行
            with open(out / "database.csv", newline="", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0], db.CSV_HEADERS)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][0], "灵俑")
            self.assertEqual(rows[1][3], "万福娃娃")

            report = (out / "report.txt").read_text("utf-8")
            self.assertIn("数据库 · 生成报告", report)
            self.assertIn("难度规则", report)

            # 损坏 / 旧 schema / 空灵俑 → None
            (out / db.CACHE_NAME).write_text("{broken", "utf-8")
            self.assertIsNone(db.load_cache(out))
            (out / db.CACHE_NAME).write_text(json.dumps({"schema": 1, "categories": {}}), "utf-8")
            self.assertIsNone(db.load_cache(out))
            (out / db.CACHE_NAME).write_text(json.dumps({"schema": db.SCHEMA, "categories": {"lingyong": {"items": []}}}), "utf-8")
            self.assertIsNone(db.load_cache(out))


class BaoLingParseTest(unittest.TestCase):
    def test_baoling_kind_and_tag_cleaning(self):
        buf = b"".join([
            pack_entry("BaoLing/Individual/10019/Name", ["痴念", "Obsession"]),
            pack_entry("BaoLing/Individual/10019/Description",
                       ["<Term Default=4>倍率</Term><textFormat=3>×125%</textFormat>。", "Value x125%."]),
            pack_entry("BaoLing/Individual/11/Name", ["毒宝牌", "Poison Tile"]),
            pack_entry("BaoLing/Individual/11/Description", ["获得1层尸毒。", "Gain 1 Poison."]),
        ])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "baoling.assets"
            p.write_bytes(buf)
            recs, failed = db.scan_file(p)
            self.assertEqual(failed, {})
            self.assertEqual(len(recs), 4)
            res = db.build({(c, i, s, sub): (2, vals, key, p.name)
                            for c, i, s, sub, vals, key, _src in recs}, Path(td))
            items = res["kinds"]["baoling"]["items"]
            self.assertEqual(res["counts"]["baoling"], 2)
            self.assertIn("baoling", db.GUARDED_KINDS)
            by_id = {it["id"]: it for it in items}
            self.assertEqual(by_id[10019]["name_cn"], "痴念")
            self.assertEqual(by_id[10019]["desc_cn"], "倍率×125%。")
            self.assertEqual(by_id[11]["name_cn"], "毒宝牌")
            self.assertEqual(by_id[11]["desc_cn"], "获得1层尸毒。")


if __name__ == "__main__":
    unittest.main()
