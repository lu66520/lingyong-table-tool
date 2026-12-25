# -*- coding: utf-8 -*-
"""底层扫描工具：定位游戏数据、读取长度前缀的多语言词条、清洗文本、存档覆盖统计。

v2.0.0：多类别数据库的扫描与构建在 db.py；本文件只保留各模块共用的小工具，
不再直接生成表格（ui.py / app.py 已改为调用 db.py）。
"""
from __future__ import annotations

import datetime
import json
import mmap
import os
import re
import sqlite3
from pathlib import Path

TOOL_VERSION = "2.1.0"

# 词条键：LingYong/Individual/<id>_<32位hex>/Name|Description
# 新版另有短命名空间 LingYong/<id>_<32位hex>/Name|Description（没有 Individual/），一并匹配
TERM_RE = re.compile(rb"LingYong/(?:Individual/)?(\d{1,6})_([0-9a-f]{32})/(Name|Description)")
LEVEL_RE = re.compile(r"\s*lv\.?\s*(\d+)\s*$", re.I)
LEVEL_ANY_RE = re.compile(r"\s*lv\.?\s*(\d+)", re.I)
# 效果描述里的富文本标签：<Term Default=11>底分</Term>、<textFormat=3>+15%</textFormat>
TAG_RE = re.compile(r"</?(?:term|textformat)\b[^<>]*>", re.I)
# 资源里偶有缺失左尖括号的残缺标签（如 "Term Default=37>副露牌"），一并清掉
TAG_BROKEN_RE = re.compile(r"(?<!<)/?term\s+[a-z]+\s*=\s*[^<>]*>", re.I)

CATEGORY_LABELS = {
    "base": "灵俑",
    "lv": "等级变体",
    "fake": "假灵俑",
    "other": "其他变体",
}

CSV_HEADERS = ["id", "中文名", "英文名", "繁体名", "日文名", "韩文名", "效果描述(中文)", "效果描述(英文)", "分类", "等级", "本地化key", "来源文件"]


def _align4(n: int) -> int:
    return (n + 3) & ~3


def _u32(buf, off: int) -> int:
    return int.from_bytes(buf[off:off + 4], "little")


def _parse_values(buf, end: int):
    """从词条键末尾解析长度前缀的翻译字符串数组；失败返回 None。"""
    total = len(buf)
    for q in (_align4(end), end):
        if q + 8 > total:
            continue
        a = _u32(buf, q)
        n = _u32(buf, q + 4)
        if a != 0 or not (1 <= n <= 16):
            continue
        p = q + 8
        vals = []
        ok = True
        for _ in range(n):
            if p + 4 > total:
                ok = False
                break
            length = _u32(buf, p)
            p += 4
            if length > 20000 or p + length > total:
                ok = False
                break
            vals.append(buf[p:p + length].decode("utf-8", "replace"))
            p = _align4(p + length)
        if ok:
            return vals
    return None


def _script_of(s: str) -> str:
    has_kana = has_hang = has_cjk = has_lat = False
    for c in s:
        o = ord(c)
        if 0x3040 <= o <= 0x30FF:
            has_kana = True
        elif 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            has_hang = True
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            has_cjk = True
        elif ("a" <= c.lower() <= "z"):
            has_lat = True
    if has_hang:
        return "ko"
    if has_kana:
        return "ja"
    if has_cjk:
        return "zh"
    if has_lat:
        return "en"
    return "other"


def _normalize_text(vals):
    """把翻译数组收敛为 cn/en/tw/ja/ko 五个字段（名称与描述共用）。

    不同资源表里语言槽位顺序并不一致（例如 sharedassets3 是 英/简/日/繁/… ，
    sharedassets0 是 简/英/日/繁/葡/韩/旧简），因此按文字种类识别而不是按固定下标。
    """
    texts = [(i, v.strip()) for i, v in enumerate(vals) if isinstance(v, str) and v.strip()]
    types = {i: _script_of(v) for i, v in texts}
    n = len(vals)

    en = next((v for i, v in texts if types[i] == "en"), "")
    ko = next((v for i, v in texts if types[i] == "ko"), "")
    ja, ja_idx = "", -1
    for i, v in texts:
        if types[i] == "ja":
            ja, ja_idx = v, i
            break
    if not ja and n > 2 and isinstance(vals[2], str) and vals[2].strip():
        # 纯汉字、不含假名的日文（如「大三元」）会被判成中文，按槽位回退，且不再当成繁体
        ja, ja_idx = vals[2].strip(), 2
    zh_vals = []
    for i, v in texts:
        if types[i] == "zh" and i != ja_idx and v not in zh_vals:
            zh_vals.append(v)
    cn = zh_vals[0] if zh_vals else ""
    tw = zh_vals[1] if len(zh_vals) > 1 else cn
    if not cn:
        cn = tw or en
    if not en:
        en = cn
    return {"en": en, "cn": cn, "tw": tw, "ja": ja, "ko": ko}


def _normalize(vals):
    return {f"name_{k}": v for k, v in _normalize_text(vals).items()}


def categorize(lingyong_id: int) -> str:
    if 1 <= lingyong_id <= 999:
        return "base"
    if 10000 <= lingyong_id < 20000:
        return "lv"
    if 20000 <= lingyong_id < 30000:
        return "fake"
    return "other"


def tidy_text(s: str) -> str:
    """把连续空白（含全角空格、换行）压成单个空格。"""
    return re.sub(r"[\s\u3000]+", " ", s or "").strip()


def _clean_name(s: str) -> str:
    """去掉等级后缀，并把名称里的换行/连续空白压成单个空格（避免 CSV 出现多行记录）。"""
    return tidy_text(LEVEL_RE.sub("", s or ""))


def _clean_desc(s: str) -> str:
    """效果描述转纯文本：<Term ...>词</Term> 只留“词”，<textFormat=3>+15%</textFormat> 只留“+15%”，换行压成空格。"""
    if not s:
        return ""
    s = TAG_RE.sub("", s)
    s = TAG_BROKEN_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return tidy_text(s)


# --------------------------------------------------------------------------
# 游戏目录
# --------------------------------------------------------------------------
def find_data_dir(game_dir: Path) -> Path:
    """找到 <游戏>_Data 目录。"""
    for child in game_dir.iterdir():
        if child.is_dir() and child.name.endswith("_Data") and (child / "sharedassets0.assets").exists():
            return child
    raise FileNotFoundError(f"在 {game_dir} 下没有找到 *_Data 目录，请确认选择的是游戏安装目录")


def _is_game_root(p: Path) -> bool:
    try:
        if not p or not p.is_dir():
            return False
        if (p / "GameAssembly.dll").exists():
            return True
        return any("demonic" in x.name.lower() for x in p.glob("*.exe"))
    except OSError:
        return False


def validate_game_dir(game_dir: Path) -> Path:
    """校验目录有效并返回 _Data 目录。"""
    if not game_dir or not game_dir.exists():
        raise FileNotFoundError(f"游戏目录不存在：{game_dir}")
    if not game_dir.is_dir():
        raise FileNotFoundError(f"请选择游戏安装文件夹（不是文件）：{game_dir}")
    if not _is_game_root(game_dir):
        for cand in (game_dir.parent, game_dir.parent.parent):
            if _is_game_root(cand):
                raise FileNotFoundError(f"选中的是子目录，请改选上一级安装目录：{cand}")
        raise FileNotFoundError(f"该目录不像《我在地府打麻将》的安装目录：{game_dir}")
    return find_data_dir(game_dir)


def _candidate_data_files(data_dir: Path):
    """数据文件优先级：sharedassets*.assets、level*、resources.assets、globalgamemanagers.assets。"""
    files = []
    seen = set()
    for pattern in ("sharedassets*.assets", "level*", "resources.assets", "globalgamemanagers.assets"):
        for p in sorted(data_dir.glob(pattern)):
            if p.is_file() and p not in seen and p.stat().st_size > 10_000:
                seen.add(p)
                files.append(p)
    return files


def _bundle_files(data_dir: Path):
    """StreamingAssets/aa 下的资源包；v2.0.0 起递归子目录（新版把共享资源拆成子包）。"""
    aa = data_dir / "StreamingAssets" / "aa" / "StandaloneWindows64"
    if not aa.is_dir():
        return []
    seen = set()
    out = []
    for p in sorted(aa.rglob("*.bundle")):
        try:
            if p.is_file() and p not in seen and p.stat().st_size > 10_000:
                seen.add(p)
                out.append(p)
        except OSError:
            continue
    return out


def current_data_mtime(game_dir: Path) -> float | None:
    """当前游戏数据文件（sharedassets 等）中最新的修改时间；读不到返回 None。"""
    try:
        data_dir = find_data_dir(Path(game_dir))
        files = _candidate_data_files(data_dir)
        vals = [f.stat().st_mtime for f in files]
        return max(vals) if vals else None
    except Exception:
        return None


def cache_stale(payload: dict, game_dir: Path) -> tuple[bool, str]:
    """判断缓存是否早于游戏数据文件：返回 (是否过期, 说明文字)。"""
    cur = current_data_mtime(game_dir)
    if cur is None:
        return False, ""
    cached = payload.get("source_mtime_max")
    if not isinstance(cached, (int, float)) or not cached:
        try:
            cached = datetime.datetime.strptime(str(payload.get("generated_at", "")), "%Y-%m-%d %H:%M:%S").timestamp()
        except Exception:
            return False, ""
    if cur > float(cached) + 2.0:
        when = datetime.datetime.fromtimestamp(cur).strftime("%m-%d %H:%M")
        return True, f"数据文件时间 {when}"
    return False, ""


# --------------------------------------------------------------------------
# 存档（只读统计；编辑逻辑在 save.py）
# --------------------------------------------------------------------------
def find_save_db() -> Path | None:
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    p = home / Path("AppData/LocalLow/Boxed Lightning Games/Demonic Mahjong/game.db")
    return p if p.exists() else None


def _save_groups(doc: dict):
    def clean(arr):
        return [x for x in (arr or []) if isinstance(x, int) and x > 0]

    return {
        "当前对局灵俑 (AllXcp)": clean(doc.get("AllXcp")),
        "灵俑仓库 (AllXcpRepository)": clean(doc.get("AllXcpRepository")),
        "已解锁灵俑 (UnlockedLingYongList)": clean(doc.get("UnlockedLingYongList")),
        "图鉴收藏 (HadXiaoChouList)": clean(doc.get("HadXiaoChouList")),
        "假灵俑 (AllFakeXcp)": clean(doc.get("AllFakeXcp")),
    }


def save_coverage(db_path: Path, name_by_id: dict):
    """只读打开存档，统计各灵俑列表在数据库里的覆盖情况。"""
    try:
        con = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
        try:
            row = con.execute("SELECT jsonString FROM slot WHERE slotIndex=0 ORDER BY id LIMIT 1").fetchone()
        finally:
            con.close()
        if not row:
            return None
        doc = json.loads(row[0])
    except Exception:
        return None

    groups = _save_groups(doc)
    result = {"db_path": str(db_path), "groups": [], "current_run": []}
    missing_all = set()
    for label, ids in groups.items():
        uniq = sorted(set(ids))
        missing = [i for i in uniq if i not in name_by_id]
        missing_all.update(missing)
        matched = len(uniq) - len(missing)
        result["groups"].append({
            "label": label, "count": len(uniq), "matched": matched, "missing": missing,
        })
    result["current_run"] = [
        {"id": i, "name": name_by_id.get(i, {}).get("name_cn", "")}
        for i in dict.fromkeys(groups["当前对局灵俑 (AllXcp)"])
    ]
    result["missing_total"] = len(missing_all)
    return result
