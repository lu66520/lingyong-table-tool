# -*- coding: utf-8 -*-
"""存档草稿 / 写盘 / 还原单测：全部在真实存档的临时副本上操作，真实存档只读且校验哈希不变。"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from lingyong import core, save  # noqa: E402


def sha1_of(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def slot_doc(db_path: Path) -> dict:
    con = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        row = con.execute("SELECT jsonString FROM slot WHERE slotIndex=0 ORDER BY id LIMIT 1").fetchone()
    finally:
        con.close()
    return json.loads(row[0])


def normalize_copy(db_path: Path) -> None:
    """把副本存档重置成固定初始状态，让测试不依赖本机存档当前内容。"""
    con = sqlite3.connect(db_path)
    try:
        row = con.execute(
            "SELECT id, jsonString FROM slot WHERE slotIndex=0 ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            raise unittest.SkipTest("副本存档里没有 slot 行")
        doc = json.loads(row[1])
        doc["AllXcp"] = []
        doc["Xcp"] = {}
        doc["LingYongSlotNum"] = 5
        doc["OfferingSlot"] = 5
        doc["Coin"] = 35.0
        doc["Hp"] = 1
        doc["HpMax"] = 4
        doc["Soul"] = 40
        doc["SoulMax"] = 120
        doc["SoulRestore"] = 35
        doc["ShopPriceMulti"] = 1.3
        doc["MapShopRefreshPrice"] = 25
        doc["MapShopRefreshIncrementalPrice"] = 10
        doc["InGameCoinsMulti"] = 1.0
        doc["OutGameCoinsMulti"] = 1.0
        doc["WorkbenchPaiMianBindList"] = []
        con.execute(
            "UPDATE slot SET jsonString=? WHERE id=?",
            (json.dumps(doc, ensure_ascii=False, separators=(",", ":")), row[0]),
        )
        con.commit()
    finally:
        con.close()


class FieldSpecTest(unittest.TestCase):
    def test_slot_caps_follow_official_text(self):
        for key in ("lingyong_slot", "offering_slot"):
            spec = save.FIELDS[key]
            self.assertEqual((spec.lo, spec.hi), (1, 8), key)
        self.assertEqual(save.FIELDS["lingyong_slot"].preset_value, 8)


class SaveDraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_db = core.find_save_db()
        if cls.real_db is None:
            raise unittest.SkipTest("本机没有存档 game.db，跳过存档写盘测试")
        cls.real_sha1 = sha1_of(cls.real_db)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.work = Path(cls.tmp.name)
        cls.db_path = cls.work / "game.db"
        cls.backups = cls.work / "backups"

    @classmethod
    def tearDownClass(cls):
        # 关键约束：整个测试过程只读真实存档
        try:
            assert sha1_of(cls.real_db) == cls.real_sha1, "真实存档被改动了！"
        finally:
            cls.tmp.cleanup()

    def setUp(self):
        shutil.copy2(self.real_db, self.db_path)
        normalize_copy(self.db_path)
        self.data = save.load_save(self.db_path)
        self.assertEqual(self.data.owned, [], "测试副本应处于固定的初始状态")
        self.name_of = lambda i: f"灵俑{i}"

    def _new_draft(self, base_ids=None, allow_meta=False):
        return save.Draft(self.data, base_ids=base_ids, name_of=self.name_of, allow_meta=allow_meta)

    def test_add_replace_remove_and_apply(self):
        draft = self._new_draft(base_ids={1, 2, 3, 4, 5, 6})
        self.assertFalse(draft.dirty)
        draft.add(1)
        draft.add(6)
        self.assertEqual(draft.owned, [1, 6])
        draft.replace(1, 2)
        self.assertEqual(draft.owned, [2, 6])
        draft.remove(6)
        self.assertEqual(draft.owned, [2])
        with self.assertRaises(save.SaveError):
            draft.add(2)                       # 重复添加
        with self.assertRaises(save.SaveError):
            draft.add(10000)                   # 非基础段
        self.assertTrue(draft.dirty)
        self.assertEqual(draft.slot_state(), [2, None, None, None, None])

        coin0 = self.data.stats["coin"]
        draft.set_stat("coin", 12345)
        draft.set_stat("lingyong_slot", 8)
        self.assertTrue(any("金币" in line for line in draft.preview_lines()))
        before = slot_doc(self.db_path)
        res = save.apply_draft(self.data, draft, self.backups, check_process=False)
        self.assertEqual(res["owned"], [2])
        self.assertEqual(res["slot_num"], 8)
        self.assertTrue(Path(res["backup"]).exists())

        after = slot_doc(self.db_path)
        self.assertEqual(after["AllXcp"], [2])
        self.assertEqual(after["LingYongSlotNum"], 8)
        self.assertEqual(after["Coin"], 12345)
        self.assertEqual(after["UnlockedLingYongList"], before["UnlockedLingYongList"])
        self.assertEqual(after["Xcp"], {})
        # 局外数值没有被碰
        self.assertEqual(
            after["AccountGameData"]["currency"]["lowTokenCount"],
            before["AccountGameData"]["currency"]["lowTokenCount"],
        )
        d2 = save.load_save(self.db_path)
        self.assertEqual(d2.owned, [2])
        self.assertEqual(d2.slot_num, 8)
        self.assertEqual(d2.stats["coin"], 12345)
        self.assertNotEqual(d2.stats["coin"], coin0)
        self.assertTrue(save.load_manifest(self.backups))

    def test_restore_backup_roundtrip(self):
        draft = self._new_draft(base_ids={1, 2})
        draft.add(1)
        draft.set_stat("coin", 7777)
        res = save.apply_draft(self.data, draft, self.backups, check_process=False)
        self.assertEqual(save.load_save(self.db_path).owned, [1])
        res2 = save.restore_backup(self.db_path, Path(res["backup"]), self.backups, check_process=False)
        self.assertTrue(Path(res2["pre_restore"]).exists())
        d = save.load_save(self.db_path)
        self.assertEqual(d.owned, [])
        self.assertEqual(d.stats["coin"], self.data.stats["coin"])

    def test_slot_cap_and_full_slots(self):
        draft = self._new_draft(base_ids={1, 2, 3, 4, 5, 6})
        # 槽位上限范围 1–8
        with self.assertRaises(save.SaveError):
            draft.set_stat("lingyong_slot", 9)
        with self.assertRaises(save.SaveError):
            draft.set_stat("lingyong_slot", 0)
        for i in (1, 2, 3, 4, 5):
            draft.add(i)
        with self.assertRaises(save.SaveError):
            draft.add(6)                       # 槽已满（5/5）
        with self.assertRaises(save.SaveError):
            draft.set_stat("lingyong_slot", 3)  # 不能小于已拥有数量
        draft.set_stat("lingyong_slot", 6)
        draft.add(6)
        self.assertEqual(draft.owned, [1, 2, 3, 4, 5, 6])

    def test_meta_locked_by_default(self):
        draft = self._new_draft()
        with self.assertRaises(save.SaveError):
            draft.set_stat("xiulian", 100)
        self.assertFalse(draft.dirty)
        self.assertEqual(draft.meta_changes(), [])

    def test_meta_requires_flag_and_can_revert(self):
        draft = self._new_draft(allow_meta=True)
        old = self.data.stats["xiulian"]
        draft.set_stat("xiulian", old + 10)
        self.assertEqual(len(draft.meta_changes()), 1)
        self.assertTrue(any("局外" in line for line in draft.meta_preview_lines()))
        draft.revert_meta()
        self.assertEqual(draft.meta_changes(), [])
        self.assertFalse(draft.dirty)

    def test_undo_and_discard(self):
        draft = self._new_draft(base_ids={1, 2})
        draft.add(1)
        draft.set_stat("coin", 500)
        self.assertTrue(draft.can_undo())
        self.assertTrue(draft.undo())
        self.assertEqual(draft.owned, [1])
        self.assertFalse(any(c["key"] == "coin" for c in draft.stat_changes))
        draft.add(2)
        self.assertEqual(draft.owned, [1, 2])
        draft.discard()
        self.assertEqual(draft.owned, [])
        self.assertFalse(draft.dirty)


class BindingDraftTest(unittest.TestCase):
    """牌面绑定（牌灵 / 宝牌）草稿、写盘与还原：真实存档只读，全部在临时副本上操作。"""

    @classmethod
    def setUpClass(cls):
        cls.real_db = core.find_save_db()
        if cls.real_db is None:
            raise unittest.SkipTest("本机没有存档 game.db，跳过存档写盘测试")
        cls.real_sha1 = sha1_of(cls.real_db)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.work = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        try:
            assert sha1_of(cls.real_db) == cls.real_sha1, "真实存档被改动了！"
        finally:
            cls.tmp.cleanup()

    def setUp(self):
        self.db_path = self.work / "bind_game.db"
        shutil.copy2(self.real_db, self.db_path)
        normalize_copy(self.db_path)
        self.backups = self.work / "bind_backups"
        self.data = save.load_save(self.db_path)
        self.assertTrue(self.data.bindings_valid)

    def test_binding_edit_apply_and_restore(self):
        # 先添加一条确定的绑定作为后续替换 / 移除的基线（不依赖本机存档里原本有哪些绑定）
        draft = save.Draft(self.data)
        draft.set_binding({"huaSe": 1, "number": 5, "feng": 0, "jian": 0}, ling_id=10014)
        save.apply_draft(self.data, draft, self.backups, check_process=False)
        base = save.load_save(self.db_path)
        self.assertEqual(len(base.bindings), 1)

        draft = save.Draft(base)
        self.assertFalse(draft.dirty)
        old_entry = next(e for e in base.bindings if e.get("LingId"))
        key = save.pai_mian_key(old_entry["PaiMian"])
        old_id = old_entry["LingId"]
        new_id = 10015 if old_id != 10015 else 10016

        draft.set_binding(key, ling_id=new_id)
        self.assertTrue(draft.dirty)
        self.assertIn("牌面绑定", "".join(draft.preview_lines()))
        self.assertEqual(draft.finalize_bindings()[0]["LingId"], new_id)

        # 校验非法 ID / 同时绑定牌灵和宝牌
        with self.assertRaises(save.SaveError):
            draft.set_binding(key, ling_id=77777)
        with self.assertRaises(save.SaveError):
            draft.set_binding(key, ling_id=new_id, bao_id=11)
        self.assertTrue(draft.undo())
        self.assertFalse(draft.dirty)
        self.assertIsNone(draft.finalize_bindings())

        draft.set_binding(key, ling_id=new_id)
        res = save.apply_draft(base, draft, self.backups, check_process=False)
        after = save.load_save(self.db_path)
        o, n = json.loads(base.raw), json.loads(after.raw)
        self.assertEqual([k for k in set(o) | set(n) if o.get(k) != n.get(k)], [save.BINDINGS_FIELD])
        got = next(e for e in after.bindings if save.pai_mian_key(e["PaiMian"]) == key)
        self.assertEqual(got["LingId"], new_id)

        # 添加一条新牌面绑定 + 移除一条，再还原到替换前的基线
        d2 = save.Draft(after)
        unused = next(pm for pm in ({"huaSe": h, "number": num, "feng": 0, "jian": 0}
                                    for h in (1, 2, 3) for num in range(1, 10))
                      if save.pai_mian_key(pm) not in {save.pai_mian_key(e["PaiMian"]) for e in after.bindings})
        d2.set_binding(unused, bao_id=11)
        d2.remove_binding(key)
        self.assertEqual(len(d2.preview_lines()), 2)
        save.apply_draft(after, d2, self.backups, check_process=False)
        save.restore_backup(self.db_path, Path(res["backup"]), self.backups, check_process=False)
        restored = save.load_save(self.db_path)
        self.assertEqual(restored.raw, base.raw)


if __name__ == "__main__":
    unittest.main()
