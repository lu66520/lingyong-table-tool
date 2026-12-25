# -*- coding: utf-8 -*-
"""灵俑图标（v2.1.0）：从游戏 ui_icons 资源包里提取灵俑精灵图，缓存到 out/icons/。

- 运行期依赖 UnityPy（读 Addressables 资源包里的 Sprite）与 pypinyin（中文名→拼音兜底匹配）；
  依赖缺失、资源包缺失或读取失败时只返回警告，不影响数据库与存档功能。
- 图标文件 out/icons/<id>.png（最长边 128px），索引 out/icons/index.json。
- 覆盖范围：基础段（1–999）与等级变体（10000+）；其余 id 没有对应精灵。
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from . import core

DIRNAME = "icons"
INDEX_NAME = "index.json"
MAX_SIZE = 128
_ID_RE = re.compile(r"^ID(\d{4,6})(.*)$")
MATCH_KINDS = ("base", "lv")   # 只有基础段与等级变体在图标包里有精灵


def _clean_cn(name: str) -> str:
    s = core.LEVEL_RE.sub("", name or "")
    return re.sub(r"[^\u4e00-\u9fff]", "", s)


def pinyin_of(name_cn: str) -> str:
    """中文名转小写无声调拼音（去掉等级后缀与非汉字）。"""
    try:
        from pypinyin import lazy_pinyin
    except Exception:
        return ""
    s = _clean_cn(name_cn)
    if not s:
        return ""
    return "".join(lazy_pinyin(s)).lower()


def pick_icon_name(name_cn: str, ident: int, id_names: dict, plain_names: dict) -> str | None:
    """选择精灵名（纯函数，便于单测）。

    id_names: {id: 精灵名}（ID0001WanFuWaWa 这类）
    plain_names: {小写名: 原精灵名}（KuaiLeXiaoYao 这类纯拼音）
    """
    if ident in id_names:
        return id_names[ident]
    py = pinyin_of(name_cn)
    if not py:
        return None
    for cand in (py, py + "1"):
        if cand in plain_names:
            return plain_names[cand]
    hits = [plain_names[k] for k in plain_names if k.startswith(py)]
    if not hits:
        return None
    hits.sort(key=len)
    # 多个候选时只接受最短且唯一的一个，避免错配到别的灵俑
    if len(hits) == 1 or len(hits[0]) != len(hits[1]):
        return hits[0]
    return None


def find_bundle(game_dir: Path) -> Path | None:
    """定位 ui_icons 精灵资源包（可能在子目录里）。"""
    dd = core.validate_game_dir(Path(game_dir))
    aa = dd / "StreamingAssets" / "aa" / "StandaloneWindows64"
    if not aa.is_dir():
        return None
    cands = []
    for p in aa.rglob("*.bundle"):
        low = (p.name + "/" + p.parent.name).lower()
        if "ui_icons" in low:
            cands.append(p)
    if not cands:
        return None
    return max(cands, key=lambda p: p.stat().st_size)


def _write_index(out_dir: Path, mapping: dict, source: str = "") -> None:
    payload = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "count": len(mapping),
        "icons": mapping,
    }
    d = Path(out_dir) / DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / INDEX_NAME).write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        pass


def extract(game_dir: Path, out_dir: Path, lingyong_items: list[dict], log=None, progress=None) -> dict:
    """提取灵俑图标并写入 out/icons/。返回 {checked, count, total, warning}。"""
    out_dir = Path(out_dir)
    dest = out_dir / DIRNAME
    total = len(lingyong_items)
    summary = {"checked": True, "count": 0, "total": total, "warning": ""}

    def _log(msg):
        if log:
            log(msg)

    try:
        import UnityPy  # type: ignore
        _ = pinyin_of("测试") or None
        from pypinyin import lazy_pinyin  # type: ignore  # noqa: F401
        from PIL import Image  # type: ignore  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        summary["warning"] = f"未安装图标提取依赖（UnityPy / pypinyin），已跳过图标：{exc}"
        _write_index(out_dir, {})
        return summary

    try:
        bundle = find_bundle(Path(game_dir))
    except Exception as exc:  # noqa: BLE001
        bundle = None
        summary["warning"] = f"定位图标资源包失败，已跳过图标：{exc}"
    if bundle is None:
        if not summary["warning"]:
            summary["warning"] = "没有找到 ui_icons 资源包，已跳过图标提取"
        _write_index(out_dir, {})
        return summary

    if progress:
        progress(70, "读取图标资源包 …")
    try:
        env = UnityPy.load(str(bundle))
        sprites: dict[str, object] = {}
        for o in env.objects:
            if o.type.name != "Sprite":
                continue
            try:
                nm = o.read().m_Name
            except Exception:  # noqa: BLE001
                continue
            if nm:
                sprites[nm] = o
    except Exception as exc:  # noqa: BLE001
        summary["warning"] = f"读取图标资源包失败，已跳过图标：{exc}"
        _write_index(out_dir, {})
        return summary
    if not sprites:
        summary["warning"] = "图标资源包里没有精灵图，已跳过图标"
        _write_index(out_dir, {})
        return summary

    id_names: dict[int, str] = {}
    plain_names: dict[str, str] = {}
    for nm in sprites:
        m = _ID_RE.match(nm)
        if m:
            id_names.setdefault(int(m.group(1)), nm)
        else:
            plain_names[nm.lower()] = nm

    chosen: dict[int, str] = {}
    for it in lingyong_items:
        if it.get("category") not in MATCH_KINDS:
            continue
        ident = int(it["id"])
        nm = pick_icon_name(it.get("name_cn", ""), ident, id_names, plain_names)
        if nm and nm in sprites:
            chosen[ident] = nm

    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        summary["warning"] = f"无法创建图标目录：{exc}"
        _write_index(out_dir, {})
        return summary

    mapping: dict[str, str] = {}
    n = len(chosen)
    errors: list[str] = []
    for i, (ident, nm) in enumerate(sorted(chosen.items())):
        if progress and i % 25 == 0:
            progress(72 + int(22 * i / max(1, n)), f"导出图标 {i + 1}/{n} …")
        try:
            d = sprites[nm].read()
            img = d.image
            if img is None:
                continue
            img = img.convert("RGBA")
            if max(img.size) > MAX_SIZE:
                img.thumbnail((MAX_SIZE, MAX_SIZE))
            img.save(dest / f"{ident}.png", "PNG", optimize=True)
            mapping[str(ident)] = f"{ident}.png"
        except Exception as exc:  # noqa: BLE001  单张图标失败跳过，但保留原因便于排查
            if len(errors) < 3:
                errors.append(f"{ident}: {exc}")
            continue

    valid = set(mapping.values())
    for p in dest.glob("*.png"):
        if p.name not in valid:
            try:
                p.unlink()
            except OSError:
                pass
    _write_index(out_dir, mapping, source=bundle.name)
    summary["count"] = len(mapping)
    _log(f"图标：已提取 {len(mapping)}/{total} 个灵俑图标（{bundle.name}）")
    if not mapping:
        if errors:
            summary["warning"] = "图标导出失败（已跳过图标）：" + "；".join(errors[:2])
        else:
            summary["warning"] = "没有匹配到任何灵俑图标"
    return summary


def load_index(out_dir: Path) -> dict[int, str]:
    """读取图标索引：{id: 绝对路径}；只返回仍存在的文件。"""
    d = Path(out_dir) / DIRNAME
    p = d / INDEX_NAME
    try:
        payload = json.loads(p.read_text("utf-8"))
    except Exception:
        return {}
    out: dict[int, str] = {}
    for k, v in (payload.get("icons") or {}).items():
        if not str(k).isdigit():
            continue
        fp = d / str(v)
        if fp.exists():
            out[int(k)] = str(fp)
    return out
