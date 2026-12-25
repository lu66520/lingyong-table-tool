# -*- coding: utf-8 -*-
"""角色名表：从游戏数据读取 RoleAvatar/<id>_<拼音>/Name，附带本地缓存。

仅用于「存档管理」页的概览展示（把 LastUsedCharacterID 显示成中文名），
只读扫描，不写游戏目录。缓存文件：out/role_names.json。

数据特点（v1.3.0 存档实测，44 个 id / 54 条记录）：
  - 同一 id 可能有多条记录（如 40 同时有 ManTuLuo=曼荼罗 与 KaNiAo=占卜师·米拉，
    后者是 DLC 转职 / 占位的头像名，只有中文一栏）；
  - 选取规则：非空语言数最多的那条作为主名，其余不同的中文名记入 aliases。
"""
from __future__ import annotations

import datetime
import json
import mmap
import re
from pathlib import Path

from . import core

ROLE_RE = re.compile(rb"RoleAvatar/(\d{1,4})_([A-Za-z0-9]+)/Name")
CACHE_NAME = "role_names.json"


def scan_roles(game_dir: Path) -> dict:
    """扫描游戏数据文件，返回 {id: {"name","en","pinyin","aliases"}}。"""
    data_dir = core.validate_game_dir(Path(game_dir))
    # id -> pinyin -> values
    found: dict[int, dict[str, list[str]]] = {}
    for f in core._candidate_data_files(data_dir):
        try:
            with open(f, "rb") as fh:
                with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                    for m in ROLE_RE.finditer(mm):
                        o = m.start()
                        if o < 4 or core._u32(mm, o - 4) != len(m.group(0)):
                            continue
                        vals = core._parse_values(mm, m.end())
                        if not vals:
                            continue
                        found.setdefault(int(m.group(1)), {})[m.group(2).decode("ascii")] = vals
        except OSError:
            continue

    roles: dict[int, dict] = {}
    for rid, entries in found.items():
        if not entries:
            continue
        # 主名：非空语言数最多；并列时取先出现的
        pinyin, vals = max(entries.items(), key=lambda kv: sum(1 for v in kv[1] if v.strip()))
        norm = core._normalize_text(vals)
        name = (norm.get("cn") or "").strip()
        if not name:
            continue
        aliases: list[str] = []
        for _py, other in entries.items():
            cn = (core._normalize_text(other).get("cn") or "").strip()
            if cn and cn != name and cn not in aliases:
                aliases.append(cn)
        roles[rid] = {
            "name": name,
            "en": (norm.get("en") or "").strip(),
            "pinyin": pinyin,
            "aliases": aliases,
        }
    return roles


def scan_and_save(game_dir: Path, out_dir: Path) -> dict:
    """扫描并写入缓存文件，返回缓存 payload。"""
    roles = scan_roles(game_dir)
    mtime_max = core.current_data_mtime(Path(game_dir))
    payload = {
        "version": core.TOOL_VERSION,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source_mtime_max": mtime_max,
        "count": len(roles),
        "roles": {str(k): v for k, v in sorted(roles.items())},
    }
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / CACHE_NAME).write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        pass
    return payload


def load_role_names(out_dir: Path, game_dir: Path | None = None) -> dict[int, dict]:
    """读取角色名（优先本地缓存）；缓存缺失或早于游戏数据文件时重新扫描。

    读不到游戏目录又无缓存时返回 {}，调用方应回退显示「角色 #id」。
    """
    out_dir = Path(out_dir)
    cache = out_dir / CACHE_NAME
    payload: dict | None = None
    if cache.exists():
        try:
            data = json.loads(cache.read_text("utf-8"))
            if isinstance(data, dict) and isinstance(data.get("roles"), dict):
                payload = data
        except Exception:
            payload = None

    if game_dir is not None and Path(game_dir).is_dir():
        stale = True
        if payload is not None:
            stale, _why = core.cache_stale(payload, Path(game_dir))
        if stale:
            try:
                payload = scan_and_save(Path(game_dir), out_dir)
            except Exception:
                pass  # 扫描失败时保留旧缓存（若有）

    if not payload:
        return {}
    out: dict[int, dict] = {}
    for k, v in (payload.get("roles") or {}).items():
        if str(k).isdigit() and isinstance(v, dict) and v.get("name"):
            out[int(k)] = v
    return out
