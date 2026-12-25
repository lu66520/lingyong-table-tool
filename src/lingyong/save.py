# -*- coding: utf-8 -*-
"""存档读取、灵俑栏 / 牌面绑定编辑与基础数值修改。

只处理存档 game.db 中 slot 表的 jsonString，并且只改其中的目标字段：
  - 灵俑栏  : AllXcp / Xcp / LingYongSlotNum
  - 牌面绑定: WorkbenchPaiMianBindList（工作台牌面附着的牌灵 LingId / 宝牌 BaoId / 牌面分）
  - 数值字段: Coin、Hp、HpMax、Soul、SoulMax、SoulRestore（对局内）
              AccountGameData.currency.lowTokenCount / premiumTokenCount（局外：修为、精魄，默认锁定）
              以及「更多设置」里的商店倍率、刷新费用、金币倍率、供品栏上限等
  - 新增/替换/删除灵俑后，对应 Xcp 键会被清除，保证换上去的灵俑没有任何旧成长（游戏内即初始状态）

绝不修改游戏安装目录下的任何文件，也不改变灵俑 / 牌灵效果；JSON 采用「区间级」
替换而非整份重序列化 —— 存档里有高精度浮点数（如 MaxSumScore），整份重写
会被 Python 截断，污染无关字段。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import math
import os
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAVE_REL = Path("AppData") / "LocalLow" / "Boxed Lightning Games" / "Demonic Mahjong" / "game.db"
SUPPORTED_VERSIONS = {9}
BASE_MIN, BASE_MAX = 1, 999


# --------------------------------------------------------------------------
# 可编辑数值字段定义（v1.3.0）
#   group: run（对局内）/ meta（局外成长货币，默认锁定）/ advanced（更多设置）
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    path: tuple[str, ...]
    kind: str           # "int" | "float"
    group: str          # "run" | "meta" | "advanced"
    lo: float
    hi: float
    hint: str = ""
    color: str = "#C9B6FF"
    preset_label: str = ""
    preset_value: Any = None   # "full" 表示回满（取命上限 / 魂力上限）


FIELDS: dict[str, FieldSpec] = {
    # ---- 对局内 ----
    "coin": FieldSpec("coin", "金币", ("Coin",), "float", "run", 0, 9_999_999,
                      hint="当前这一局的金币，商店、事件花费都用它（存档里是浮点数）",
                      color="#F2C14E", preset_label="9999", preset_value=9999),
    "hp": FieldSpec("hp", "命", ("Hp",), "int", "run", 1, 9_999,
                    hint="当前这一局剩余的命；不能超过命上限",
                    color="#FF7B9C", preset_label="回满", preset_value="full"),
    "hp_max": FieldSpec("hp_max", "命上限", ("HpMax",), "int", "run", 1, 9_999,
                        hint="这一局的命上限；调低时命会自动压到新上限",
                        color="#FF9DB8", preset_label="9", preset_value=9),
    "soul": FieldSpec("soul", "魂力", ("Soul",), "int", "run", 0, 99_999,
                      hint="当前这一局的魂力（释放角色技能用）；不能超过魂力上限",
                      color="#74B3FF", preset_label="回满", preset_value="full"),
    "soul_max": FieldSpec("soul_max", "魂力上限", ("SoulMax",), "int", "run", 1, 99_999,
                          hint="这一局的魂力上限；调低时魂力会自动压到新上限",
                          color="#9CC6FF", preset_label="240", preset_value=240),
    "soul_restore": FieldSpec("soul_restore", "魂力回复", ("SoulRestore",), "int", "run", 0, 9_999,
                              hint="每回合恢复的魂力数值",
                              color="#9CC6FF", preset_label="999", preset_value=999),
    # ---- 局外成长货币（默认锁定，需开启「修改局外」） ----
    "xiulian": FieldSpec("xiulian", "修为", ("AccountGameData", "currency", "lowTokenCount"), "int", "meta", 0, 9_999_999,
                         hint="局外货币：点天赋科技树用；不影响当前对局，但影响局外养成进度",
                         color="#C9A7FF", preset_label="9999", preset_value=9999),
    "jingpo": FieldSpec("jingpo", "精魄", ("AccountGameData", "currency", "premiumTokenCount"), "int", "meta", 0, 99_999,
                        hint="局外货币：强化角色主动 / 被动技能用；影响局外养成进度",
                        color="#C9A7FF", preset_label="99", preset_value=99),
    # ---- 更多设置（高级） ----
    "shop_price": FieldSpec("shop_price", "商店价格倍率", ("ShopPriceMulti",), "float", "advanced", 0.01, 10.0,
                            hint="当前 1.3；调低（如 0.1）相当于商店折扣。进游戏后可能被难度重新计算",
                            color="#B9B0DA", preset_label="0.1", preset_value=0.1),
    "shop_refresh": FieldSpec("shop_refresh", "商店刷新费用", ("MapShopRefreshPrice",), "int", "advanced", 0, 9_999,
                              hint="当前 25；设为 0 相当于刷新不花钱。进游戏后可能被重新计算",
                              color="#B9B0DA", preset_label="0", preset_value=0),
    "shop_refresh_inc": FieldSpec("shop_refresh_inc", "刷新递加价", ("MapShopRefreshIncrementalPrice",), "int", "advanced", 0, 9_999,
                                  hint="当前 10：每刷新一次增加的费用；和「商店刷新费用」一起设为 0 更稳妥",
                                  color="#B9B0DA", preset_label="0", preset_value=0),
    "coins_mult_in": FieldSpec("coins_mult_in", "对局金币倍率", ("InGameCoinsMulti",), "float", "advanced", 0.1, 100.0,
                               hint="当前 1.0：对局内获得金币的倍率；进游戏后可能被重新计算",
                               color="#B9B0DA", preset_label="2", preset_value=2.0),
    "coins_mult_out": FieldSpec("coins_mult_out", "局外金币倍率", ("OutGameCoinsMulti",), "float", "advanced", 0.1, 100.0,
                                hint="当前 1.0：局外结算金币的倍率；进游戏后可能被重新计算",
                                color="#B9B0DA", preset_label="2", preset_value=2.0),
    "lingyong_slot": FieldSpec("lingyong_slot", "灵俑栏上限", ("LingYongSlotNum",), "int", "advanced", 1, 8,
                               hint="游戏内上限 8（游戏文案：灵俑槽 +1 上限为 8）；当前值见左侧；调大后灵俑栏会多出空位（保存后生效）；不能小于已拥有的灵俑数量",
                               color="#B9B0DA", preset_label="8", preset_value=8),
    "offering_slot": FieldSpec("offering_slot", "供品栏上限", ("OfferingSlot",), "int", "advanced", 1, 8,
                               hint="游戏内上限 8（游戏文案：祭品槽 +1 上限为 8）；当前值见左侧；超过 8 游戏内不生效",
                               color="#B9B0DA", preset_label="8", preset_value=8),
}

GROUP_LABELS = {"run": "对局内", "meta": "局外", "advanced": "更多设置"}
META_KEYS = tuple(k for k, s in FIELDS.items() if s.group == "meta")
ADV_KEYS = tuple(k for k, s in FIELDS.items() if s.group == "advanced")
RUN_KEYS = tuple(k for k, s in FIELDS.items() if s.group == "run")

# BaoLing/Individual/<id> 的本地化词条 ID（与数据库 baoling 类一致）
#   牌灵 21 个：10014–10038（缺 10029 / 10033 / 10034 / 10035）
#   宝牌 16 个：1–12、29、33、34、35、37、9999
PAI_LING_IDS = frozenset(set(range(10014, 10039)) - {10029, 10033, 10034, 10035})
BAO_PAI_IDS = frozenset(set(range(1, 13)) | {29, 33, 34, 35, 37, 9999})
BAO_LING_IDS = PAI_LING_IDS | BAO_PAI_IDS
BINDINGS_FIELD = "WorkbenchPaiMianBindList"

_CN_NUM = "一二三四五六七八九"
_HUA_SE = {1: "万", 2: "筒", 3: "索"}
_FENG = {1: "东", 2: "南", 3: "西", 4: "北"}
_JIAN = {1: "中", 2: "发", 3: "白"}


def pai_mian_key(pm: dict) -> str:
    """把 PaiMian 对象归一成稳定字符串键（只含 4 个游戏字段）。"""
    if not isinstance(pm, dict):
        return ""
    try:
        return "{}-{}-{}-{}".format(
            int(pm.get("huaSe") or 0), int(pm.get("number") or 0),
            int(pm.get("feng") or 0), int(pm.get("jian") or 0),
        )
    except (TypeError, ValueError):
        return ""


def parse_pai_mian_key(key: str) -> dict:
    """把 pai_mian_key 还原成 PaiMian 字典。"""
    parts = [int(x) for x in str(key).split("-")]
    if len(parts) != 4:
        raise SaveError(f"牌面标识格式错误：{key}")
    return dict(zip(("huaSe", "number", "feng", "jian"), parts))


def pai_mian_name(pm: dict) -> str:
    """牌面的中文显示名（附带原始花色编码，避免枚举方向歧义）。"""
    key = pai_mian_key(pm)
    if not isinstance(pm, dict):
        return key or "未知牌面"
    hs, num = int(pm.get("huaSe") or 0), int(pm.get("number") or 0)
    feng, jian = int(pm.get("feng") or 0), int(pm.get("jian") or 0)
    if hs in _HUA_SE and 1 <= num <= 9:
        return f"{_CN_NUM[num - 1]}{_HUA_SE[hs]}（{hs}-{num}）"
    if feng in _FENG:
        return f"{_FENG[feng]}风（{key}）"
    if jian in _JIAN:
        return f"{_JIAN[jian]}（{key}）"
    return key or "未知牌面"


def parse_bindings(doc: dict) -> tuple[list[dict], bool]:
    """只读解析 WorkbenchPaiMianBindList；返回 (条目列表, 格式是否正常)。"""
    raw = doc.get(BINDINGS_FIELD)
    if not isinstance(raw, list):
        return [], False
    out: list[dict] = []
    for e in raw:
        if not isinstance(e, dict) or not isinstance(e.get("PaiMian"), dict):
            return [], False
        pm = e["PaiMian"]
        key = pai_mian_key(pm)
        if not key or key == "0-0-0-0":
            return [], False
        try:
            ling = int(e.get("LingId") or 0)
            bao = int(e.get("BaoId") or 0)
        except (TypeError, ValueError):
            return [], False
        item = dict(e)
        item["PaiMian"] = parse_pai_mian_key(key)
        item["LingId"] = ling
        item["BaoId"] = bao
        out.append(item)
    return out, True


def fmt_stat(v) -> str:
    """数值显示格式：整数值的浮点不带 .0，其它保留足够精度。"""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return str(v)
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        return f"{v:.10g}"
    return str(v)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _dig(doc, path: tuple[str, ...]):
    cur = doc
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _coerce_stat(spec: FieldSpec, value):
    """把用户输入转成字段要求的数值类型并做范围校验。"""
    if isinstance(value, bool):
        raise SaveError(f"{spec.label} 需要填数字")
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        if not s:
            raise SaveError(f"{spec.label} 不能为空")
        try:
            if spec.kind == "int":
                v = int(s)
            else:
                v = float(s)
        except ValueError as exc:
            raise SaveError(f"{spec.label} 需要填{'整数' if spec.kind == 'int' else '数字'}：{value!r}") from exc
    elif _is_number(value):
        if spec.kind == "int":
            if isinstance(value, float):
                if not math.isfinite(value) or not value.is_integer():
                    raise SaveError(f"{spec.label} 需要填整数")
            v = int(value)
        else:
            v = float(value)
    else:
        raise SaveError(f"{spec.label} 需要填数字")
    if spec.kind == "float" and not math.isfinite(v):
        raise SaveError(f"{spec.label} 不是有效数字")
    if v < spec.lo or v > spec.hi:
        raise SaveError(f"{spec.label} 超出允许范围（{fmt_stat(spec.lo)} ~ {fmt_stat(spec.hi)}），当前填的是 {fmt_stat(v)}")
    return v


def _json_number(v) -> str:
    """输出合法 JSON 数字字面量，保持 int / float 类型（Coin 必须写成 9999.0 这类浮点）。"""
    if isinstance(v, bool):
        raise SaveError("数值类型异常")
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise SaveError("数值不是有限数，已中止")
        t = repr(v)
        if "e" in t or "E" in t:
            t = format(v, ".10f").rstrip("0")
            if t.endswith("."):
                t += "0"
        return t
    raise SaveError("数值类型异常")


class SaveError(Exception):
    """存档操作失败的统一异常（消息面向用户）。"""


class SaveStale(SaveError):
    """保存前发现存档已被外部（通常是游戏）改动。"""


class GameRunning(SaveError):
    """游戏正在运行，禁止写入。"""


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def find_save_db() -> Path | None:
    """定位 Epic 版存档 game.db。"""
    cands = []
    home = os.environ.get("USERPROFILE") or str(Path.home())
    cands.append(Path(home) / SAVE_REL)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(Path(local) / "LocalLow" / "Boxed Lightning Games" / "Demonic Mahjong" / "game.db")
    for c in cands:
        try:
            if c.exists():
                return c
        except OSError:
            pass
    return None


def is_game_running() -> bool:
    """检测《我在地府打麻将》是否在运行。"""
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, timeout=8,
        ).stdout
    except Exception:
        return False
    if not out:
        return False
    try:
        text = out.decode("gbk", errors="ignore")
    except Exception:
        text = out.decode("utf-8", errors="ignore")
    low = text.lower()
    return "demonic mahjong" in low or "demonicmahjong" in low


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.5)


# --------------------------------------------------------------------------
# JSON 顶层成员区间定位（用于区间级替换）
# --------------------------------------------------------------------------
def _skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i] in " \t\r\n":
        i += 1
    return i


def object_spans(raw: str, start: int, end: int | None = None) -> dict[str, tuple[int, int]]:
    """返回 raw[start:end] 这个 JSON 对象内每个键对应值的 [start, end) 绝对字符区间。"""
    if end is None:
        end = len(raw)
    dec = json.JSONDecoder()
    spans: dict[str, tuple[int, int]] = {}
    i = _skip_ws(raw, start)
    if i >= end or raw[i] != "{":
        raise SaveError("存档数据格式异常：根节点不是 JSON 对象")
    i += 1
    while True:
        i = _skip_ws(raw, i)
        if i >= end:
            raise SaveError("存档数据格式异常：JSON 意外结束")
        if raw[i] == "}":
            break
        try:
            key, j = dec.raw_decode(raw, i)
        except ValueError as exc:
            raise SaveError(f"存档数据格式异常：{exc}") from exc
        if not isinstance(key, str):
            raise SaveError("存档数据格式异常：键不是字符串")
        j = _skip_ws(raw, j)
        if j >= end or raw[j] != ":":
            raise SaveError("存档数据格式异常：缺少冒号")
        j = _skip_ws(raw, j + 1)
        try:
            _val, j2 = dec.raw_decode(raw, j)
        except ValueError as exc:
            raise SaveError(f"存档数据格式异常：{exc}") from exc
        spans[key] = (j, j2)
        i = _skip_ws(raw, j2)
        if i < end and raw[i] == ",":
            i += 1
            continue
        if i < end and raw[i] == "}":
            break
        raise SaveError("存档数据格式异常：对象成员分隔符异常")
    return spans


def top_level_spans(raw: str) -> dict[str, tuple[int, int]]:
    """返回顶层 JSON 对象每个键对应值的 [start, end) 字符区间。"""
    return object_spans(raw, 0, len(raw))


def _member_spans(raw: str, path: tuple[str, ...]) -> tuple[int, int]:
    """按嵌套路径定位某个成员的值的 [start, end) 区间，例如 ("AccountGameData","currency","lowTokenCount")。"""
    cur = top_level_spans(raw)
    s = e = None
    for i, key in enumerate(path):
        if key not in cur:
            raise SaveError(f"存档缺少字段 {'/'.join(path)}，已中止")
        s, e = cur[key]
        if i < len(path) - 1:
            cur = object_spans(raw, s, e)
    assert s is not None and e is not None
    return s, e


def rewrite_raw(raw: str, new_owned: list[int], new_xcp: dict,
                field_changes: dict[tuple[str, ...], Any] | None = None,
                bindings: list[dict] | None = None) -> str:
    """只替换目标字段的文本区间（AllXcp / Xcp / WorkbenchPaiMianBindList 及若干数值标量），其余字节原样保留。"""
    field_changes = dict(field_changes or {})
    top_keys = ["AllXcp", "Xcp"] + ([BINDINGS_FIELD] if bindings is not None else [])
    for p in field_changes:
        if any(p == (k,) for k in top_keys):
            raise SaveError("内部错误：字段与灵俑栏 / 牌面绑定冲突")
    spans = top_level_spans(raw)
    for key in top_keys:
        if key not in spans:
            raise SaveError(f"存档数据缺少 {key} 字段，已中止")

    old_texts: dict[tuple[str, ...], str] = {}
    new_texts: dict[tuple[str, ...], str] = {}
    for key in top_keys:
        s, e = spans[key]
        txt = raw[s:e]
        old_texts[(key,)] = txt
        # 守卫：原片段必须能用同一种紧凑格式无损还原，否则说明存档格式变化，拒绝编辑
        try:
            parsed = json.loads(txt)
        except ValueError as exc:
            raise SaveError(f"存档里的 {key} 片段无法解析：{exc}") from exc
        canon = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
        if canon != txt:
            raise SaveError(f"存档里的 {key} 文本格式与预期不一致，为避免改动无关字段已中止")

    new_texts[("AllXcp",)] = json.dumps(new_owned, ensure_ascii=False, separators=(",", ":"))
    new_texts[("Xcp",)] = json.dumps(new_xcp, ensure_ascii=False, separators=(",", ":"))
    if bindings is not None:
        new_texts[(BINDINGS_FIELD,)] = json.dumps(bindings, ensure_ascii=False, separators=(",", ":"))

    # 数值字段：原值必须是数字，写回时保持原字段的 int / float 类型
    for path, val in field_changes.items():
        s, e = _member_spans(raw, path)
        old_txt = raw[s:e]
        try:
            old_val = json.loads(old_txt)
        except ValueError as exc:
            raise SaveError(f"字段 {'/'.join(path)} 不是合法数值：{exc}") from exc
        if not _is_number(old_val):
            raise SaveError(f"字段 {'/'.join(path)} 的原始值不是数字，已中止")
        old_texts[path] = old_txt
        new_texts[path] = _json_number(val)

    new_raw = raw
    for path in sorted(new_texts, key=lambda p: _member_spans(raw, p)[0], reverse=True):
        s, e = _member_spans(raw, path)
        new_raw = new_raw[:s] + new_texts[path] + new_raw[e:]

    # 反向校验：把新文本的各段换回旧文本，必须逐字符还原出原始 raw
    rebuilt = new_raw
    for path in new_texts:
        s, e = _member_spans(rebuilt, path)
        rebuilt = rebuilt[:s] + old_texts[path] + rebuilt[e:]
    if rebuilt != raw:
        raise SaveError("内部校验失败：改动范围超出目标字段，已中止")

    # 结构校验
    try:
        doc_old = json.loads(raw)
        doc2 = json.loads(new_raw)
    except ValueError as exc:
        raise SaveError(f"改写后的存档不是合法 JSON：{exc}") from exc
    if list(doc2.keys()) != list(doc_old.keys()):
        raise SaveError("内部校验失败：顶层字段顺序发生变化，已中止")
    if doc2.get("AllXcp") != new_owned or doc2.get("Xcp") != new_xcp:
        raise SaveError("内部校验失败：改写结果与预期不一致，已中止")
    if bindings is not None and doc2.get(BINDINGS_FIELD) != bindings:
        raise SaveError("内部校验失败：牌面绑定改写结果与预期不一致，已中止")
    for path, val in field_changes.items():
        got = _dig(doc2, path)
        if not _is_number(got) or got != val:
            raise SaveError(f"内部校验失败：字段 {'/'.join(path)} 改写结果与预期不一致，已中止")
        if isinstance(val, float) != isinstance(got, float) or isinstance(val, int) != isinstance(got, int):
            raise SaveError(f"内部校验失败：字段 {'/'.join(path)} 的数值类型发生变化，已中止")
    return new_raw


# --------------------------------------------------------------------------
# 只读概览信息（v1.4.0）：当前角色 / 对局进度 / 战绩 / 收集进度 / 保存时间
# --------------------------------------------------------------------------
def _i(v) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float) and (not math.isfinite(v) or not v.is_integer()):
        return None
    return int(v)


def _f(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _len(v) -> int | None:
    return len(v) if isinstance(v, (list, dict)) else None


def extract_info(doc: dict) -> dict:
    """从存档 JSON 提取只读概览信息。

    所有字段都可能缺失（新号或版本变化），缺失记为 None，不影响编辑功能。
    这里的读取全部是纯查询，不参与写入与校验。
    """
    info: dict[str, Any] = {}
    ag = doc.get("AccountGameData")
    ach = ag.get("achievements") if isinstance(ag, dict) else None
    ach = ach if isinstance(ach, dict) else {}

    # 当前角色：LastUsedCharacterID，等级 / 技能从 PreTeamList 或 ownedRoleSet 取
    cid = _i(doc.get("LastUsedCharacterID"))
    team = doc.get("PreTeamList") if isinstance(doc.get("PreTeamList"), list) else []
    if cid is None and team and isinstance(team[0], dict):
        cid = _i(team[0].get("CharacterID"))
    info["character_id"] = cid
    owned_roles = ach.get("ownedRoleSet") if isinstance(ach.get("ownedRoleSet"), list) else []
    role = None
    if cid is not None:
        for r in list(team) + list(owned_roles):
            if isinstance(r, dict) and _i(r.get("CharacterID")) == cid:
                role = r
                break
    info["character_level"] = _i(role.get("level")) if role else None
    info["character_active_skill"] = _i(role.get("activeSkillLevel")) if role else None
    info["character_passive_skill"] = _i(role.get("passiveSkillLevel")) if role else None
    info["character_highest_diff"] = _i(role.get("highestDifficulty")) if role else None
    info["owned_roles"] = _len(ach.get("ownedRoleSet"))

    # 当前对局（进行中的那一局）
    in_game = doc.get("MapHasUncompletedGame")
    info["in_game"] = in_game if isinstance(in_game, bool) else None
    info["chapter"] = _i(doc.get("MapCurLevelNo"))
    info["section"] = _i(doc.get("MapCurSectionNo"))
    info["layer"] = _i(doc.get("MapCurLayerNo"))
    diff = _i(doc.get("CurDifficulty"))
    if diff is None:
        diff = _i(doc.get("LastSelectedDifficulty"))
    info["difficulty"] = diff

    # 战绩（AccountGameData.achievements）
    info["wins"] = _i(ach.get("winCountSum"))
    info["losses"] = _i(ach.get("loseCountSum"))
    info["cur_streak"] = _i(ach.get("curWinStreak"))
    info["max_streak"] = _i(ach.get("maxWinStreak"))
    diff_info = ach.get("_difficultyInfo")
    info["highest_diff"] = _i(diff_info.get("highestDifficulty")) if isinstance(diff_info, dict) else None
    info["max_fan"] = _i(ach.get("maxSumFan"))
    if info["max_fan"] is None:
        info["max_fan"] = _i(doc.get("MaxSumFan"))
    info["max_score"] = _f(ach.get("MaxSumScore"))
    info["cum_low_token"] = _i(ach.get("cumulativeLowToken"))
    info["cum_premium_token"] = _i(ach.get("cumulativePremiumToken"))

    # 收集 / 图鉴
    info["unlocked_lingyong"] = _len(doc.get("UnlockedLingYongList"))
    info["had_xiaochou"] = _len(doc.get("HadXiaoChouList"))
    info["had_relic"] = _len(doc.get("HadRelicList"))
    info["had_offering"] = _len(doc.get("HadOfferingList"))
    info["found_fans"] = _len(doc.get("PlayFanNewFound"))
    info["achievements"] = _len(doc.get("AchievementList"))
    info["discovered_bao"] = _len(doc.get("DiscoveredBaoPai"))
    info["discovered_pailing"] = _len(doc.get("DiscoveredPaiLing"))

    # 最后保存时间（Unix 秒）
    info["save_ts"] = _i(doc.get("LastSaveTimestamp"))
    return info


# --------------------------------------------------------------------------
# 读取
# --------------------------------------------------------------------------
@dataclass
class SaveData:
    db_path: Path
    row_id: int
    slot_index: int
    user_account: str
    raw: str
    raw_sha1: str
    version: int
    slot_num: int
    owned: list[int]
    xcp: dict
    xcp_keys: list[str]
    repository: list[int]
    unlocked: list[int]
    stats: dict = field(default_factory=dict)
    missing_stats: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    mtime: float = 0.0
    size: int = 0
    info: dict = field(default_factory=dict)
    bindings: list[dict] = field(default_factory=list)
    bindings_valid: bool = True

    @property
    def read_only(self) -> bool:
        return bool(self.problems)

    @property
    def empty_slots(self) -> int:
        return max(0, self.slot_num - len(self.owned))


def _read_slot_row(con: sqlite3.Connection):
    cfg_row = None
    try:
        cfg_row = con.execute("SELECT jsonString FROM config ORDER BY id LIMIT 1").fetchone()
    except sqlite3.Error:
        pass
    saver_slot = 0
    if cfg_row and cfg_row[0]:
        try:
            cfg = json.loads(cfg_row[0])
            if isinstance(cfg, dict):
                saver_slot = int(cfg.get("SaverSlotIndex", 0) or 0)
        except Exception:
            saver_slot = 0
    rows = con.execute(
        "SELECT id, slotIndex, userAccount, jsonString FROM slot ORDER BY slotIndex, id"
    ).fetchall()
    if not rows:
        raise SaveError("存档里没有找到对局记录（slot 表为空），无法读取")
    row = next((r for r in rows if int(r[1]) == saver_slot), rows[0])
    return int(row[0]), int(row[1]), (row[2] or ""), row[3]


def _fresh_raw(db_path: Path, row_id: int) -> str:
    try:
        con = _connect_ro(db_path)
    except sqlite3.Error as exc:
        raise SaveError(f"无法打开存档：{exc}") from exc
    try:
        row = con.execute("SELECT jsonString FROM slot WHERE id=?", (row_id,)).fetchone()
    except sqlite3.Error as exc:
        raise SaveError(f"读取存档失败：{exc}") from exc
    finally:
        con.close()
    if not row:
        raise SaveError("存档记录已不存在，请刷新存档")
    return row[0]


def load_save(db_path: Path) -> SaveData:
    """读取并校验存档；不合规的地方写入 problems（此时界面只读）。"""
    db_path = Path(db_path)
    if not db_path.exists():
        raise SaveError(f"找不到存档文件：{db_path}")
    try:
        con = _connect_ro(db_path)
    except sqlite3.Error as exc:
        raise SaveError(f"无法打开存档：{exc}") from exc
    try:
        row_id, slot_index, user_account, raw = _read_slot_row(con)
    except sqlite3.Error as exc:
        raise SaveError(f"读取存档失败：{exc}") from exc
    finally:
        con.close()

    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise SaveError(f"存档内容不是合法 JSON：{exc}") from exc
    if not isinstance(doc, dict):
        raise SaveError("存档内容格式异常：根节点不是对象")

    problems: list[str] = []
    version = doc.get("Version") if isinstance(doc.get("Version"), int) and not isinstance(doc.get("Version"), bool) else 0
    if version not in SUPPORTED_VERSIONS:
        problems.append(f"存档版本 v{version or '?'} 尚未适配（当前仅支持 v9），已锁定为只读")

    ax = doc.get("AllXcp")
    owned: list[int] = []
    if not isinstance(ax, list) or any((not isinstance(x, int)) or isinstance(x, bool) for x in ax):
        problems.append("AllXcp 字段缺失或格式异常")
    else:
        owned = list(ax)

    xc = doc.get("Xcp")
    xcp: dict = {}
    if not isinstance(xc, dict):
        problems.append("Xcp 字段缺失或格式异常")
    else:
        xcp = dict(xc)
        bad_keys = [k for k in xcp if not (isinstance(k, str) and k.isdigit())]
        if bad_keys:
            problems.append("Xcp 含无法识别的键：" + "、".join(map(str, bad_keys[:4])))

    sn = doc.get("LingYongSlotNum")
    if not isinstance(sn, int) or isinstance(sn, bool) or sn <= 0 or sn > 64:
        problems.append("LingYongSlotNum 字段缺失或异常")
        slot_num = len(owned)
    else:
        slot_num = sn

    if len(set(owned)) != len(owned):
        problems.append("灵俑栏里已有重复的灵俑 ID，已锁定为只读")
    if slot_num and len(owned) > slot_num:
        problems.append(f"拥有的灵俑数量（{len(owned)}）超过槽位上限（{slot_num}），已锁定为只读")
    if any((x < BASE_MIN or x > BASE_MAX) for x in owned):
        problems.append("灵俑栏里有不在基础段（1–999）的 ID，已锁定为只读")

    repo = doc.get("AllXcpRepository")
    unlocked = doc.get("UnlockedLingYongList")
    bindings, bindings_valid = parse_bindings(doc)
    stats: dict[str, Any] = {}
    missing_stats: list[str] = []
    for key, spec in FIELDS.items():
        v = _dig(doc, spec.path)
        if not _is_number(v) or (isinstance(v, float) and not math.isfinite(v)):
            missing_stats.append(key)
            continue
        if spec.kind == "int":
            if isinstance(v, float) and not v.is_integer():
                missing_stats.append(key)
                continue
            stats[key] = int(v)
        else:
            stats[key] = float(v)
    try:
        st = db_path.stat()
        mtime, size = st.st_mtime, st.st_size
    except OSError:
        mtime, size = 0.0, 0

    return SaveData(
        db_path=db_path,
        row_id=row_id,
        slot_index=slot_index,
        user_account=user_account,
        raw=raw,
        raw_sha1=_sha1(raw),
        version=version,
        slot_num=slot_num,
        owned=owned,
        xcp=xcp,
        xcp_keys=list(xcp.keys()),
        repository=[x for x in repo if isinstance(x, int)] if isinstance(repo, list) else [],
        unlocked=[x for x in unlocked if isinstance(x, int)] if isinstance(unlocked, list) else [],
        stats=stats,
        missing_stats=missing_stats,
        problems=problems,
        mtime=mtime,
        size=size,
        info=extract_info(doc),
        bindings=bindings,
        bindings_valid=bindings_valid,
    )


# --------------------------------------------------------------------------
# 草稿模型（所有编辑先进入草稿，统一保存）
# --------------------------------------------------------------------------
class Draft:
    """统一草稿：灵俑栏（owned / slot_num / xcp_deleted）+ 牌面绑定 + 数值字段（stats）。

    所有修改先进入草稿；保存时由 apply_draft 一次写入并只做一次备份。
    数值字段中 group == "meta"（修为 / 精魄）默认禁止修改，需要 allow_meta=True
    （界面上的「修改局外」开关）才允许，并且界面会在保存前做二次确认。
    """

    def __init__(self, data: SaveData, base_ids: set[int] | None = None, name_of=None,
                 allow_meta: bool = False, baoling_ids: set[int] | None = None):
        self.data = data
        self.base_ids = set(base_ids) if base_ids else None
        self.name_of = name_of or (lambda i: str(i))
        self.allow_meta = bool(allow_meta)
        self.baoling_ids = set(BAO_LING_IDS) if baoling_ids is None else set(baoling_ids)
        self.base = list(data.owned)
        self.owned = list(data.owned)
        self.slot_num = data.slot_num
        self.xcp_deleted: set[int] = set()
        self.changes: list[dict] = []
        self.stats_base: dict[str, Any] = dict(data.stats)
        self.stats: dict[str, Any] = dict(data.stats)
        self.stat_changes: list[dict] = []
        self.bindings_base: list[dict] = copy.deepcopy(data.bindings)
        self.bindings: list[dict] = copy.deepcopy(data.bindings)
        self.binding_changes: list[dict] = []
        self._undo: list[dict] = []

    # ---- 查询 ----
    @property
    def dirty(self) -> bool:
        return (
            self.owned != self.base
            or bool(self.xcp_cleared())
            or self.slot_num != self.data.slot_num
            or bool(self.stat_changes)
            or bool(self.binding_changes)
        )

    def xcp_cleared(self) -> list[int]:
        """确实存在于原存档 Xcp 中、且保存时会被清除的 id。"""
        return sorted(i for i in self.xcp_deleted if str(i) in self.data.xcp)

    def slot_state(self) -> list[int | None]:
        n = max(self.slot_num, len(self.owned))
        return [self.owned[i] if i < len(self.owned) else None for i in range(n)]

    def owned_map(self) -> dict[int, int]:
        """id -> 槽位号（1 起）。"""
        return {ident: i + 1 for i, ident in enumerate(self.owned)}

    def can_undo(self) -> bool:
        return bool(self._undo)

    def label(self, ident: int) -> str:
        return f"{ident} {self.name_of(ident)}".strip()

    @staticmethod
    def _stat_line(ch: dict) -> str:
        spec = FIELDS[ch["key"]]
        tag = "（局外）" if spec.group == "meta" else ("（高级）" if spec.group == "advanced" else "")
        return f"{spec.label}{tag}：{fmt_stat(ch['old'])} → {fmt_stat(ch['new'])}"

    def preview_lines(self) -> list[str]:
        out: list[str] = []
        for ch in self.changes:
            op = ch["op"]
            slot = ch["slot"] + 1
            cleared = ch.get("xcp_cleared") or []
            clear_txt = ("；清除旧成长记录：" + "、".join(self.label(i) for i in cleared)) if cleared else ""
            if op == "add":
                out.append(f"添加：{self.label(ch['new'])} → 槽位 {slot}{clear_txt}")
            elif op == "remove":
                out.append(f"删除：槽位 {slot} 的 {self.label(ch['old'])}{clear_txt}")
            elif op == "replace":
                out.append(f"替换：槽位 {slot} 的 {self.label(ch['old'])} → {self.label(ch['new'])}{clear_txt}")
        for ch in self.stat_changes:
            out.append(self._stat_line(ch))
        out.extend(self.binding_preview_lines())
        return out

    def binding_preview_lines(self) -> list[str]:
        out = []
        for ch in self.binding_changes:
            name = pai_mian_name(parse_pai_mian_key(ch["pm"]))
            if ch["op"] == "bind":
                out.append(f"牌面绑定：{name} → {ch['new']}")
            elif ch["op"] == "remove":
                out.append(f"移除牌面绑定：{name}（{ch['old']}）")
        return out

    def meta_changes(self) -> list[dict]:
        return [c for c in self.stat_changes if FIELDS[c["key"]].group == "meta"]

    def meta_preview_lines(self) -> list[str]:
        return [self._stat_line(c) for c in self.meta_changes()]

    # ---- 校验 ----
    def _check_new(self, new_id: int):
        if not isinstance(new_id, int) or isinstance(new_id, bool):
            raise SaveError("灵俑 ID 必须是整数")
        if new_id < BASE_MIN or new_id > BASE_MAX:
            raise SaveError(f"ID {new_id} 不在基础段（{BASE_MIN}–{BASE_MAX}）内，不能加入灵俑栏")
        if self.base_ids is not None and new_id not in self.base_ids:
            raise SaveError(f"ID {new_id} 不是已知的基础灵俑，不能加入灵俑栏")
        if new_id in self.owned:
            idx = self.owned.index(new_id)
            raise SaveError(f"{self.label(new_id)} 已在灵俑栏中（槽位 {idx + 1}），不能重复")

    def _push(self):
        self._undo.append({
            "owned": list(self.owned),
            "xcp_deleted": set(self.xcp_deleted),
            "changes": [dict(c) for c in self.changes],
            "slot_num": self.slot_num,
            "stats": dict(self.stats),
            "stat_changes": [dict(c) for c in self.stat_changes],
            "bindings": copy.deepcopy(self.bindings),
            "binding_changes": [dict(c) for c in self.binding_changes],
        })
        if len(self._undo) > 200:
            self._undo = self._undo[-200:]

    # ---- 灵俑栏编辑 ----
    def add(self, new_id: int):
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        self._check_new(new_id)
        if len(self.owned) >= self.slot_num:
            raise SaveError(f"灵俑槽已满（{len(self.owned)}/{self.slot_num}），请先删除、替换一个灵俑，或到「更多设置」调大灵俑栏上限")
        self._push()
        cleared = [new_id] if str(new_id) in self.data.xcp else []
        self.owned.append(new_id)
        self.xcp_deleted.add(new_id)
        self.changes.append({"op": "add", "new": new_id, "slot": len(self.owned) - 1, "xcp_cleared": cleared})

    def remove(self, old_id: int):
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        if old_id not in self.owned:
            raise SaveError(f"灵俑栏里没有 {self.label(old_id)}")
        self._push()
        idx = self.owned.index(old_id)
        cleared = [old_id] if str(old_id) in self.data.xcp else []
        self.owned.pop(idx)
        self.xcp_deleted.add(old_id)
        self.changes.append({"op": "remove", "old": old_id, "slot": idx, "xcp_cleared": cleared})

    def replace(self, old_id: int, new_id: int):
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        if old_id not in self.owned:
            raise SaveError(f"灵俑栏里没有 {self.label(old_id)}")
        if old_id == new_id:
            raise SaveError("新旧灵俑相同，无需替换")
        self._check_new(new_id)
        self._push()
        idx = self.owned.index(old_id)
        cleared = [i for i in (old_id, new_id) if str(i) in self.data.xcp]
        self.owned[idx] = new_id
        self.xcp_deleted.add(old_id)
        self.xcp_deleted.add(new_id)
        self.changes.append({"op": "replace", "old": old_id, "new": new_id, "slot": idx, "xcp_cleared": cleared})

    # ---- 牌面绑定（牌灵 / 宝牌 / 牌面分）编辑 ----
    def _binding_summary(self, entry: dict | None) -> str:
        if entry is None:
            return "无"
        ling, bao = int(entry.get("LingId") or 0), int(entry.get("BaoId") or 0)
        if ling:
            return f"牌灵 {ling}"
        if bao:
            return f"宝牌 {bao}"
        delta = entry.get("DeltaBaseScore")
        return f"牌面分 {delta}" if _is_number(delta) and delta != 0 else "无"

    def _check_baoling_id(self, ident: int, pailing: bool):
        if not isinstance(ident, int) or isinstance(ident, bool) or ident < 0:
            raise SaveError("牌灵 / 宝牌 ID 必须是非负整数")
        if ident == 0:
            return
        pool = (self.baoling_ids & PAI_LING_IDS) if pailing else (self.baoling_ids & BAO_PAI_IDS)
        if ident not in pool:
            raise SaveError(f"ID {ident} 不是已知的{'牌灵' if pailing else '宝牌'}，请先更新数据库后再试")

    def set_binding(self, pm: dict | str, ling_id: int = 0, bao_id: int = 0, base_score=None):
        """把某个牌面绑定到指定牌灵（或宝牌），进入草稿；不改动游戏里的效果本身。"""
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        if not self.data.bindings_valid:
            raise SaveError("当前存档没有可识别的牌面绑定字段，牌灵编辑已锁定")
        pm_dict = parse_pai_mian_key(pm) if isinstance(pm, str) else dict(pm or {})
        key = pai_mian_key(pm_dict)
        if not key or key == "0-0-0-0":
            raise SaveError("牌面标识无效")
        self._check_baoling_id(ling_id, pailing=True)
        self._check_baoling_id(bao_id, pailing=False)
        if ling_id and bao_id:
            raise SaveError("同一种牌面只能绑定一个牌灵或一个宝牌，不能同时绑定两者")
        idx = next((i for i, e in enumerate(self.bindings) if pai_mian_key(e.get("PaiMian")) == key), None)
        old = self.bindings[idx] if idx is not None else None
        entry = copy.deepcopy(old) if old is not None else {
            "PaiMian": pm_dict, "DeltaBaseScore": 0.0, "BaoId": 0, "LingId": 0,
        }
        entry["LingId"] = int(ling_id)
        entry["BaoId"] = int(bao_id)
        if base_score is not None:
            entry["DeltaBaseScore"] = float(base_score)
        if entry == old:
            return
        self._push()
        if idx is not None:
            self.bindings[idx] = entry
        else:
            self.bindings.append(entry)
        self.binding_changes.append({
            "op": "bind", "pm": key,
            "old": self._binding_summary(old), "new": self._binding_summary(entry),
        })

    def remove_binding(self, pm: dict | str):
        """移除某个牌面的绑定（整条从 WorkbenchPaiMianBindList 删除）。"""
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        if not self.data.bindings_valid:
            raise SaveError("当前存档没有可识别的牌面绑定字段，牌灵编辑已锁定")
        key = pm if isinstance(pm, str) else pai_mian_key(pm)
        idx = next((i for i, e in enumerate(self.bindings) if pai_mian_key(e.get("PaiMian")) == key), None)
        if idx is None:
            raise SaveError("这张牌面当前没有绑定")
        self._push()
        old = self.bindings.pop(idx)
        self.binding_changes.append({
            "op": "remove", "pm": key, "old": self._binding_summary(old), "new": "无",
        })

    # ---- 数值字段编辑 ----
    def _record_stat(self, key: str):
        base = self.stats_base[key]
        cur = self.stats[key]
        for c in self.stat_changes:
            if c["key"] == key:
                if cur == base:
                    self.stat_changes.remove(c)
                else:
                    c["new"] = cur
                return
        if cur != base:
            self.stat_changes.append({"key": key, "old": base, "new": cur})

    def _set_values(self, updates: dict[str, Any]):
        for key, val in updates.items():
            self.stats[key] = val
            if key == "lingyong_slot":
                self.slot_num = int(val)
            self._record_stat(key)

    def set_stat(self, key: str, value):
        """修改一个数值字段（进入草稿）。value 可为数字或字符串。"""
        if self.data.read_only:
            raise SaveError("当前存档为只读状态，不能编辑")
        if key not in FIELDS:
            raise SaveError(f"未知的数值字段：{key}（可用：{'、'.join(FIELDS)}）")
        spec = FIELDS[key]
        if spec.group == "meta" and not self.allow_meta:
            raise SaveError("修为 / 精魄属于局外成长数值，默认已锁定；请先点「修改局外」开启后再改")
        if key not in self.stats_base:
            raise SaveError(f"当前存档里没有「{spec.label}」字段（存档版本可能变化），无法修改")
        v = _coerce_stat(spec, value)
        updates: dict[str, Any] = {key: v}
        if key == "hp_max":
            hp = self.stats.get("hp")
            if hp is not None and hp > v:
                updates["hp"] = int(v)
        elif key == "hp":
            mx = self.stats.get("hp_max")
            if mx is not None and v > mx:
                raise SaveError(f"命不能超过命上限（当前命上限 {fmt_stat(mx)}）；要超过请先调高「命上限」")
        elif key == "soul_max":
            soul = self.stats.get("soul")
            if soul is not None and soul > v:
                updates["soul"] = int(v)
        elif key == "soul":
            mx = self.stats.get("soul_max")
            if mx is not None and v > mx:
                raise SaveError(f"魂力不能超过魂力上限（当前魂力上限 {fmt_stat(mx)}）；要超过请先调高「魂力上限」")
        elif key == "lingyong_slot":
            if v < len(self.owned):
                raise SaveError(f"当前灵俑栏有 {len(self.owned)} 只灵俑，槽位上限不能小于 {len(self.owned)}（可先删除灵俑再调低）")
        if all(self.stats.get(k) == val for k, val in updates.items()):
            return  # 未变化
        self._push()
        self._set_values(updates)

    def revert_meta(self):
        """放弃全部未保存的局外数值改动（修为 / 精魄）。"""
        if not self.meta_changes():
            return
        self._push()
        for key in META_KEYS:
            if key in self.stats_base:
                self.stats[key] = self.stats_base[key]
        self.stat_changes = [c for c in self.stat_changes if FIELDS[c["key"]].group != "meta"]

    def undo(self) -> bool:
        if not self._undo:
            return False
        snap = self._undo.pop()
        self.owned = snap["owned"]
        self.xcp_deleted = snap["xcp_deleted"]
        self.changes = snap["changes"]
        self.slot_num = snap["slot_num"]
        self.stats = snap["stats"]
        self.stat_changes = snap["stat_changes"]
        self.bindings = snap["bindings"]
        self.binding_changes = snap["binding_changes"]
        return True

    def discard(self):
        self.owned = list(self.base)
        self.xcp_deleted = set()
        self.changes = []
        self.slot_num = self.data.slot_num
        self.stats = dict(self.stats_base)
        self.stat_changes = []
        self.bindings = copy.deepcopy(self.bindings_base)
        self.binding_changes = []
        self._undo = []

    def _validate_final(self):
        if self.slot_num < 1 or self.slot_num > 64:
            raise SaveError("灵俑栏上限超出允许范围（1 ~ 64）")
        if self.slot_num < len(self.owned):
            raise SaveError(f"灵俑数量（{len(self.owned)}）超过槽位上限（{self.slot_num}）")
        for c in self.stat_changes:
            key = c["key"]
            spec = FIELDS[key]
            if spec.group == "meta" and not self.allow_meta:
                raise SaveError("保存内容包含局外数值，但「修改局外」未开启，已中止")
            v = self.stats.get(key)
            if not _is_number(v) or v < spec.lo or v > spec.hi:
                raise SaveError(f"{spec.label} 的值不在允许范围（{fmt_stat(spec.lo)} ~ {fmt_stat(spec.hi)}）内，已中止")
            if spec.kind == "int" and not isinstance(v, int):
                raise SaveError(f"{spec.label} 必须是整数，已中止")
            if spec.kind == "float" and isinstance(v, int):
                raise SaveError(f"{spec.label} 必须是浮点数，已中止")
        hp, hp_max = self.stats.get("hp"), self.stats.get("hp_max")
        if hp is not None and hp_max is not None and hp > hp_max:
            raise SaveError(f"命（{fmt_stat(hp)}）不能超过命上限（{fmt_stat(hp_max)}），已中止")
        soul, soul_max = self.stats.get("soul"), self.stats.get("soul_max")
        if soul is not None and soul_max is not None and soul > soul_max:
            raise SaveError(f"魂力（{fmt_stat(soul)}）不能超过魂力上限（{fmt_stat(soul_max)}），已中止")
        if self.binding_changes and not self.data.bindings_valid:
            raise SaveError("牌面绑定字段格式异常，已中止")
        keys = [pai_mian_key(e.get("PaiMian")) for e in self.bindings]
        if len(set(keys)) != len(keys):
            raise SaveError("牌面绑定里出现重复的牌面，已中止")
        for e in self.bindings:
            ling, bao = int(e.get("LingId") or 0), int(e.get("BaoId") or 0)
            if ling and bao:
                raise SaveError("同一牌面同时绑定了牌灵与宝牌，已中止")
            self._check_baoling_id(ling, pailing=True)
            self._check_baoling_id(bao, pailing=False)

    def stat_final(self) -> dict[str, Any]:
        return {c["key"]: self.stats[c["key"]] for c in self.stat_changes}

    def finalize_bindings(self) -> list[dict] | None:
        """有牌面绑定改动时返回新的绑定列表；否则返回 None（不触碰该字段）。"""
        return copy.deepcopy(self.bindings) if self.binding_changes else None

    def finalize(self) -> tuple[list[int], dict, int]:
        self._validate_final()
        new_xcp = {k: v for k, v in self.data.xcp.items() if not (k.isdigit() and int(k) in self.xcp_deleted)}
        return list(self.owned), new_xcp, int(self.slot_num)


# --------------------------------------------------------------------------
# 备份 / 还原
# --------------------------------------------------------------------------
def _backup_db(src_path: Path, dst_path: Path):
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src = _connect_ro(src_path)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _unique_backup_path(backup_dir: Path, tag: str = "game") -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    base = datetime.datetime.now().strftime(f"{tag}_%Y%m%d-%H%M%S")
    p = backup_dir / f"{base}.db"
    k = 2
    while p.exists():
        p = backup_dir / f"{base}_{k}.db"
        k += 1
    return p


def _manifest_path(backup_dir: Path) -> Path:
    return backup_dir / "manifest.json"


def load_manifest(backup_dir: Path) -> list[dict]:
    p = _manifest_path(backup_dir)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text("utf-8"))
        items = data.get("backups") if isinstance(data, dict) else data
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []
    except Exception:
        return []


def _append_manifest(backup_dir: Path, entry: dict):
    items = load_manifest(backup_dir)
    items.append(entry)
    try:
        _manifest_path(backup_dir).write_text(
            json.dumps({"tool": "LingYongTable", "backups": items}, ensure_ascii=False, indent=2),
            "utf-8",
        )
    except OSError:
        pass


def list_backups(backup_dir: Path) -> list[dict]:
    """返回备份列表（新的在前），附带文件大小与是否存在。"""
    out = []
    for e in load_manifest(backup_dir):
        f = backup_dir / str(e.get("file", ""))
        item = dict(e)
        item["exists"] = f.exists()
        try:
            item["size"] = f.stat().st_size if f.exists() else 0
        except OSError:
            item["size"] = 0
        out.append(item)
    out.sort(key=lambda x: str(x.get("time", "")), reverse=True)
    return out


# --------------------------------------------------------------------------
# 保存 / 还原
# --------------------------------------------------------------------------
def apply_draft(data: SaveData, draft: Draft, backup_dir: Path, check_process: bool = True, log=None) -> dict:
    """把草稿写入存档：快照比对 → 备份 → 事务写入 → 校验。"""
    def _log(msg):
        if log:
            log(msg)

    if data.read_only:
        raise SaveError("当前存档为只读状态，不能保存：" + "；".join(data.problems))
    if not draft.dirty:
        raise SaveError("没有需要保存的更改")

    db_path = data.db_path
    if not db_path.exists():
        raise SaveError(f"存档文件不存在：{db_path}")

    # 1) 快照比对：草稿加载后存档是否被外部改动
    try:
        cur_raw = _fresh_raw(db_path, data.row_id)
    except SaveError:
        raise
    if cur_raw != data.raw:
        raise SaveStale("存档在读取之后已被改动（可能是游戏写入或其它程序修改）。请点「刷新存档」后重新编辑。")

    # 2) 游戏进程检测
    if check_process and is_game_running():
        raise GameRunning("游戏正在运行，请先退出游戏再保存。")

    # 3) 计算并校验新内容
    new_owned, new_xcp, new_slot = draft.finalize()
    if len(new_owned) > new_slot:
        raise SaveError(f"新灵俑栏数量（{len(new_owned)}）超过槽位上限（{new_slot}）")
    if len(set(new_owned)) != len(new_owned):
        raise SaveError("新灵俑栏里出现重复的灵俑 ID")
    stats_final = draft.stat_final()
    field_changes: dict[tuple[str, ...], Any] = {}
    for key, val in stats_final.items():
        spec = FIELDS.get(key)
        if spec is None or key == "lingyong_slot":
            continue
        field_changes[spec.path] = val
    if new_slot != data.slot_num:
        field_changes[("LingYongSlotNum",)] = int(new_slot)
    new_bindings = draft.finalize_bindings()
    new_raw = rewrite_raw(data.raw, new_owned, new_xcp, field_changes, bindings=new_bindings)

    # 4) 备份
    backup_file = _unique_backup_path(backup_dir)
    try:
        _backup_db(db_path, backup_file)
    except Exception as exc:  # noqa: BLE001
        raise SaveError(f"备份失败，已中止写入：{exc}") from exc
    _log(f"已备份存档：{backup_file}")

    # 5) 事务写入
    backup_written = True
    try:
        con = sqlite3.connect(str(db_path), timeout=5)
        try:
            con.execute("BEGIN IMMEDIATE")
            cur = con.execute(
                "UPDATE slot SET jsonString=? WHERE id=? AND slotIndex=? AND userAccount=?",
                (new_raw, data.row_id, data.slot_index, data.user_account),
            )
            if cur.rowcount != 1:
                raise SaveError(f"写入失败：预期更新 1 行，实际 {cur.rowcount} 行")
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        if backup_written:
            try:
                _restore_file(db_path, backup_file)
                _log("写入失败，已自动从备份恢复")
            except Exception:
                pass
        if isinstance(exc, SaveError):
            raise
        raise SaveError(f"写入存档失败：{exc}") from exc

    # 6) 写后校验
    try:
        chk = sqlite3.connect(str(db_path), timeout=5)
        try:
            integrity = chk.execute("PRAGMA integrity_check").fetchone()
            got = chk.execute("SELECT jsonString FROM slot WHERE id=?", (data.row_id,)).fetchone()
        finally:
            chk.close()
        if not integrity or str(integrity[0]).lower() != "ok":
            raise SaveError(f"数据库完整性校验失败：{integrity}")
        if not got or got[0] != new_raw:
            raise SaveError("写回内容校验失败：数据库里的内容与预期不一致")
        doc2 = json.loads(got[0])
        if doc2.get("AllXcp") != new_owned or doc2.get("Xcp") != new_xcp:
            raise SaveError("写回内容校验失败：灵俑栏与预期不一致")
        for key, val in stats_final.items():
            spec = FIELDS[key]
            gv = _dig(doc2, spec.path)
            if not _is_number(gv) or gv != val:
                raise SaveError(f"写回内容校验失败：{spec.label} 与预期不一致")
        if doc2.get("LingYongSlotNum") != new_slot:
            raise SaveError("写回内容校验失败：灵俑栏上限与预期不一致")
        if new_bindings is not None and doc2.get(BINDINGS_FIELD) != new_bindings:
            raise SaveError("写回内容校验失败：牌面绑定与预期不一致")
    except Exception as exc:  # noqa: BLE001
        try:
            _restore_file(db_path, backup_file)
            _log("写后校验失败，已自动从备份恢复")
        except Exception:
            pass
        if isinstance(exc, SaveError):
            raise
        raise SaveError(f"写后校验失败：{exc}") from exc

    # 7) 记录清单
    entry = {
        "file": backup_file.name,
        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "action": "save",
        "summary": draft.preview_lines(),
        "stats": [dict(c) for c in draft.stat_changes],
        "slot_num": new_slot,
        "sha1_before": data.raw_sha1,
        "sha1_after": _sha1(new_raw),
        "size": backup_file.stat().st_size if backup_file.exists() else 0,
    }
    _append_manifest(backup_dir, entry)
    _log("已保存到存档：" + "；".join(entry["summary"]))
    return {
        "backup": str(backup_file),
        "summary": entry["summary"],
        "owned": new_owned,
        "xcp_keys": list(new_xcp.keys()),
        "slot_num": new_slot,
        "stats": {c["key"]: {"old": c["old"], "new": c["new"]} for c in draft.stat_changes},
    }


def _restore_file(db_path: Path, backup_file: Path):
    """把备份文件内容写回 db_path（SQLite 在线备份 API，覆盖全部页面）。"""
    src = _connect_ro(backup_file)
    try:
        dst = sqlite3.connect(str(db_path), timeout=5)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def restore_backup(db_path: Path, backup_file: Path, backup_dir: Path,
                   check_process: bool = True, log=None) -> dict:
    """把存档的 slot 行还原到某个备份点；只写该行，保留 config 等其它表。

    还原前会自动把当前状态完整备份一次；还原失败自动回滚。
    """
    def _log(msg):
        if log:
            log(msg)

    db_path = Path(db_path)
    backup_file = Path(backup_file)
    if not db_path.exists():
        raise SaveError(f"存档文件不存在：{db_path}")
    if not backup_file.exists():
        raise SaveError(f"备份文件不存在：{backup_file}")
    if check_process and is_game_running():
        raise GameRunning("游戏正在运行，请先退出游戏再还原存档。")

    # 校验备份：读出其中的 slot 行
    try:
        bdata = load_save(backup_file)
    except SaveError as exc:
        raise SaveError(f"备份文件不可用：{exc}") from exc
    backup_raw = bdata.raw
    try:
        json.loads(backup_raw)
    except ValueError as exc:
        raise SaveError(f"备份文件内容不是合法 JSON：{exc}") from exc

    # 读取当前存档的 slot 行（行 id 可能与备份不同）
    try:
        con = _connect_ro(db_path)
        try:
            row_id, slot_index, user_account, cur_raw = _read_slot_row(con)
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise SaveError(f"读取当前存档失败：{exc}") from exc
    if cur_raw == backup_raw:
        raise SaveError("当前存档与该备份内容一致，无需还原")

    # 先完整备份当前状态
    pre = _unique_backup_path(backup_dir, "pre-restore")
    try:
        _backup_db(db_path, pre)
    except Exception as exc:  # noqa: BLE001
        raise SaveError(f"还原前备份当前存档失败，已中止：{exc}") from exc
    _log(f"还原前已备份当前存档：{pre}")

    try:
        con = sqlite3.connect(str(db_path), timeout=5)
        try:
            con.execute("BEGIN IMMEDIATE")
            cur = con.execute(
                "UPDATE slot SET jsonString=? WHERE id=? AND slotIndex=? AND userAccount=?",
                (backup_raw, row_id, slot_index, user_account),
            )
            if cur.rowcount != 1:
                raise SaveError(f"还原失败：预期更新 1 行，实际 {cur.rowcount} 行")
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()
        chk = sqlite3.connect(str(db_path), timeout=5)
        try:
            integrity = chk.execute("PRAGMA integrity_check").fetchone()
            got = chk.execute("SELECT jsonString FROM slot WHERE id=?", (row_id,)).fetchone()
        finally:
            chk.close()
        if not integrity or str(integrity[0]).lower() != "ok":
            raise SaveError(f"还原后数据库完整性校验失败：{integrity}")
        if not got or got[0] != backup_raw:
            raise SaveError("还原后读回内容与备份不一致")
        after = load_save(db_path)
    except Exception as exc:  # noqa: BLE001
        try:
            _restore_file(db_path, pre)
        except Exception:
            pass
        if isinstance(exc, SaveError):
            raise
        raise SaveError(f"还原失败，已恢复还原前的状态：{exc}") from exc

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _append_manifest(backup_dir, {
        "file": pre.name,
        "time": now,
        "action": "pre-restore",
        "summary": [f"还原前自动备份（随后还原自 {backup_file.name}）"],
        "size": pre.stat().st_size if pre.exists() else 0,
    })
    _append_manifest(backup_dir, {
        "file": backup_file.name,
        "time": now,
        "action": "restore",
        "summary": [f"从备份还原：{backup_file.name}"],
        "pre_restore": pre.name,
        "sha1_after": after.raw_sha1,
    })
    _log(f"已还原存档：{backup_file.name}")
    return {"restored": str(backup_file), "pre_restore": str(pre), "owned": after.owned}


def describe_xcp(doc_xcp: dict, ident: int) -> str:
    """返回某灵俑的成长记录摘要（仅用于展示）。"""
    rec = doc_xcp.get(str(ident))
    if not isinstance(rec, dict):
        return ""
    bits = []
    for key, label in (
        ("roundCount", "回合"),
        ("permanentAddFan", "永久番"),
        ("permanentAddBaseScore", "永久底分"),
        ("accPermanentMultiIndependent", "累计倍率"),
        ("mark", "标记"),
    ):
        v = rec.get(key)
        if v not in (None, 0, 0.0):
            if isinstance(v, float):
                bits.append(f"{label} {v:g}")
            else:
                bits.append(f"{label} {v}")
    return "、".join(bits)
