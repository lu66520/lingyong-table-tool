# -*- coding: utf-8 -*-
"""数据库（v2.1.0）：只读扫描游戏资源，构建多类别本地化数据库。

类别（KIND_ORDER）：
  灵俑 lingyong / 遗物 relic / 祭品 offering / 番种 fanzhong /
  角色 role / 成就 achievement / 天赋 talent / 术语 shuyu
另附「难度规则」difficulty（0–9 难度的奖励 / 惩罚文案，只读展示用，不占标签页）。

所有内容都来自游戏本地化词条（键 + 长度前缀的多语言数组），只读扫描、不写游戏目录。
结果缓存在 out/database.json，启动直接载入；游戏版本更新后由用户手动点「更新数据库」。
写入缓存前会与旧缓存对比：主要类别条目骤降（>10%）时拒绝覆盖并报错（可用 force 强制）。
"""
from __future__ import annotations

import csv
import datetime
import json
import mmap
import os
import re
import time
from pathlib import Path

from . import core

SCHEMA = 2
CACHE_NAME = "database.json"

KINDS = (
    ("lingyong", "灵俑"),
    ("relic", "遗物"),
    ("offering", "祭品"),
    ("fanzhong", "番种"),
    ("role", "角色"),
    ("achievement", "成就"),
    ("talent", "天赋"),
    ("shuyu", "术语"),
    ("baoling", "宝牌与牌灵"),
)
KIND_LABELS = dict(KINDS)
KIND_ORDER = [k for k, _ in KINDS]
# 参与「骤降护栏」与「空类别告警」的类别（天赋只有名称，单独处理）
GUARDED_KINDS = ("lingyong", "relic", "offering", "fanzhong", "role", "achievement", "shuyu", "baoling")

# 各类别的词条键格式（一次正则扫描全部命中）
#   LingYong/Individual/<id>_<hex>/(Name|Description)  以及短命名空间 LingYong/<id>_<hex>/...
#   Relic/Offering/ShuYu 同理；FanXing/RoleAvatar 用拼音段；Achievement/Talent/Difficulty 用纯数字/关卡号
#   BaoLing/Individual/<id>/(Name|Description) 宝牌(1–37/9999) 与牌灵(10014–10038) 共用该命名空间
KEY_RE = re.compile(
    rb"(?:"
    rb"LingYong/(?:Individual/)?(?P<ly_id>\d{1,6})_(?P<ly_slug>[0-9a-f]{32})/(?P<ly_kind>Name|Description)"
    rb"|Relic/Individual/(?P<re_id>\d{1,6})_(?P<re_slug>[0-9a-f]{32})/(?P<re_kind>Name|Description)"
    rb"|Offering/Individual/(?P<of_id>\d{1,6})_(?P<of_slug>[0-9a-f]{32})/(?P<of_kind>Name|Description)"
    rb"|FanXing/(?P<fz_id>\d{1,6})_(?P<fz_slug>[A-Za-z0-9]+)/(?P<fz_kind>Name|Description)"
    rb"|ShuYu/(?P<sy_id>\d{1,6})_(?P<sy_slug>[0-9a-f]{32})/(?P<sy_kind>Name|Description)"
    rb"|RoleAvatar/(?P<ro_id>\d{1,4})_(?P<ro_slug>[A-Za-z0-9]+)/(?P<ro_kind>Name|Description)"
    rb"|Achievement/(?P<ac_id>\d{1,7})/(?P<ac_kind>Name|Description)"
    rb"|Talent/(?P<ta_id>\d{1,5})/Name"
    rb"|Difficulty/Level(?P<di_id>\d{1,2})/(?P<di_kind>RewardDescription|PunishmentDescription)"
    rb"|BaoLing/Individual/(?P<bl_id>\d{1,6})/(?P<bl_kind>Name|Description)"
    rb")"
)
GROUP_PREFIX = {
    "lingyong": "ly", "relic": "re", "offering": "of", "fanzhong": "fz",
    "shuyu": "sy", "role": "ro", "achievement": "ac", "talent": "ta",
    "difficulty": "di", "baoling": "bl",
}

CSV_HEADERS = ["类别", "ID", "子类", "中文名", "英文名", "繁体名", "日文名", "韩文名",
               "描述(中文)", "描述(英文)", "等级", "变体数", "本地化key", "来源文件"]


class CacheRegression(Exception):
    """新读取结果比本地缓存骤降：拒绝覆盖，交由调用方确认是否强制写入。"""

    def __init__(self, old_counts: dict, new_counts: dict, drops: list[tuple[str, int, int]]):
        self.old_counts = dict(old_counts)
        self.new_counts = dict(new_counts)
        self.drops = list(drops)
        bits = "、".join(f"{KIND_LABELS.get(k, k)} {o} → {n}" for k, o, n in drops)
        super().__init__(
            f"这次读取的条目比本地缓存少了很多（{bits}）。可能是游戏更新改变了词条格式，"
            "或数据文件不完整；为避免覆盖掉完好的旧缓存，已中止写入。确认无误后可强制覆盖。"
        )


# --------------------------------------------------------------------------
# 扫描
# --------------------------------------------------------------------------
def scan_file(path: Path) -> tuple[list[tuple], dict[str, int]]:
    """只读扫描单个文件，返回 (records, failed_by_kind)。

    record = (kind, id, slug, sub, vals, full_key, source_name)
    sub 为 Name / Description / RewardDescription / PunishmentDescription。
    """
    records: list[tuple] = []
    failed: dict[str, int] = {}
    name = path.name
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            for m in KEY_RE.finditer(mm):
                o = m.start()
                if o < 4 or core._u32(mm, o - 4) != len(m.group(0)):
                    continue
                gd = m.groupdict()
                cat = None
                for k, pre in GROUP_PREFIX.items():
                    if gd.get(pre + "_id") is not None:
                        cat = k
                        break
                if cat is None:
                    continue
                pre = GROUP_PREFIX[cat]
                ident = int(gd[pre + "_id"])
                slug = (gd.get(pre + "_slug") or b"").decode("ascii", "replace")
                sub = (gd.get(pre + "_kind") or b"Name").decode("ascii", "replace")
                vals = core._parse_values(mm, m.end())
                if vals is None or not any(isinstance(v, str) and v.strip() for v in vals):
                    failed[cat] = failed.get(cat, 0) + 1
                    continue
                key_text = m.group(0).decode("ascii", "replace")
                records.append((cat, ident, slug, sub, vals, key_text, name))
    return records, failed


def collect(data_dir: Path, log=None, progress=None, deep: bool = False) -> dict:
    """扫描全部候选文件并合并记录（同一 (类别, id, 词条, 子键) 取语言最完整的一条）。"""
    files = core._candidate_data_files(data_dir)
    if not files or deep:
        files = list(files) + core._bundle_files(data_dir)

    merged: dict[tuple, tuple] = {}
    scanned = []
    failed_by_kind: dict[str, int] = {}
    skipped: list[str] = []
    total = len(files)
    for i, f in enumerate(files):
        if progress:
            progress(8 + int(42 * i / max(1, total)), f"扫描 {f.name} …")
        try:
            recs, failed = scan_file(f)
        except Exception as exc:  # noqa: BLE001  单个文件读失败不影响整体，但会记录到警告
            skipped.append(f"{f.name}：{exc}")
            if log:
                log(f"  ! 跳过 {f.name}：{exc}")
            continue
        for k, n in failed.items():
            failed_by_kind[k] = failed_by_kind.get(k, 0) + n
        try:
            st = f.stat()
        except OSError:
            continue
        per_kind: dict[str, int] = {}
        for cat, ident, slug, sub, vals, key_text, src in recs:
            per_kind[cat] = per_kind.get(cat, 0) + 1
            key = (cat, ident, slug, sub)
            score = sum(1 for v in vals if isinstance(v, str) and v.strip())
            prev = merged.get(key)
            if prev is None or score > prev[0]:
                merged[key] = (score, vals, key_text, src)
        scanned.append({
            "name": f.name, "size": st.st_size,
            "mtime": round(st.st_mtime, 3),
            "entries": len(recs),
            "by_kind": dict(sorted(per_kind.items())),
        })
        if log and recs:
            bits = "、".join(f"{KIND_LABELS.get(k, k)} {n}" for k, n in sorted(per_kind.items()))
            log(f"  · {f.name}  {st.st_size / 1048576:.1f} MB → {len(recs)} 条（{bits}）")
    return {
        "merged": merged, "scanned": scanned,
        "failed_by_kind": failed_by_kind, "skipped": skipped,
    }


# --------------------------------------------------------------------------
# 构建
# --------------------------------------------------------------------------
def _lv_of(text: str) -> int:
    m = core.LEVEL_RE.search(text or "")
    return int(m.group(1)) if m else 0


def _nonempty(c: dict) -> int:
    """有效语言数：去重后的非空文本个数（避免「繁体缺省=中文简体」把单语词条算成多语）。"""
    vals = [c.get(k) for k in ("cn", "en", "tw", "ja", "ko") if c.get(k)]
    return len(set(vals))


def _build_items(cat: str, box: dict) -> list[dict]:
    """box: {id: {"Name": {slug: rec}, "Description": {slug: rec}}} → 条目列表。"""
    label = KIND_LABELS[cat]
    items: list[dict] = []
    for ident in sorted(box):
        names: dict = box[ident].get("Name") or {}
        descs: dict = box[ident].get("Description") or {}
        if not names:
            continue
        if cat == "lingyong":
            # 主记录：等级最高、语言最全；同分时按 slug 稳定排序
            best_slug, best = max(
                sorted(names.items()),
                key=lambda kv: (_lv_of(kv[1]["c"]["cn"]) or _lv_of(kv[1]["c"]["en"]), _nonempty(kv[1]["c"])),
            )
        else:
            best_slug, best = max(
                sorted(names.items()),
                key=lambda kv: _nonempty(kv[1]["c"]),
            )
        if best_slug in descs:
            desc = descs[best_slug]
        elif len(descs) == 1:
            desc = next(iter(descs.values()))
        elif cat == "lingyong" and descs:
            desc = descs[sorted(descs)[0]]
        else:
            desc = None
        dc = desc["c"] if desc else None

        def tidy(s: str, is_lingyong: bool) -> str:
            return core._clean_name(s) if is_lingyong else core.tidy_text(s)

        is_ly = cat == "lingyong"
        levels = sorted({_lv_of(v["c"]["cn"]) or _lv_of(v["c"]["en"]) for v in names.values()} - {0})
        variant_list = []
        for slug, v in sorted(names.items()):
            c = v["c"]
            dd = descs.get(slug)
            dd_c = dd["c"] if dd else None
            variant_list.append({
                "hex": slug,
                "level": (_lv_of(c["cn"]) or _lv_of(c["en"])) if is_ly else 0,
                "name_cn": tidy(c["cn"], is_ly),
                "name_en": tidy(c["en"], is_ly),
                "desc_cn": core._clean_desc(dd_c["cn"]) if dd_c else "",
                "desc_en": core._clean_desc(dd_c["en"]) if dd_c else "",
                "is_primary": slug == best_slug,
            })

        if is_ly:
            sub = core.categorize(ident)
            cat_field, cat_label = sub, core.CATEGORY_LABELS.get(sub, "其他")
        else:
            cat_field, cat_label = cat, label

        item = {
            "id": ident,
            "kind": cat,
            "kind_label": label,
            "name_cn": tidy(best["c"]["cn"], is_ly),
            "name_en": tidy(best["c"]["en"], is_ly),
            "name_tw": tidy(best["c"]["tw"], is_ly),
            "name_ja": tidy(best["c"]["ja"], is_ly),
            "name_ko": tidy(best["c"]["ko"], is_ly),
            "desc_cn": core._clean_desc(dc["cn"]) if dc else "",
            "desc_en": core._clean_desc(dc["en"]) if dc else "",
            "desc_tw": core._clean_desc(dc["tw"]) if dc else "",
            "desc_ja": core._clean_desc(dc["ja"]) if dc else "",
            "desc_ko": core._clean_desc(dc["ko"]) if dc else "",
            "has_desc": bool(dc and (dc.get("cn") or dc.get("en"))),
            "category": cat_field,
            "category_label": cat_label,
            "level": (f"{levels[0]}–{levels[-1]}" if len(levels) > 1 else (str(levels[0]) if levels else "")),
            "variants": len(names),
            "variant_list": variant_list,
            "key": best.get("key", ""),
            "desc_key": desc.get("key", "") if desc else "",
            "source": best.get("src", ""),
        }
        if cat == "role":
            aliases: list[str] = []
            for _slug, v in sorted(names.items()):
                cn = core.tidy_text(v["c"]["cn"])
                if cn and cn != item["name_cn"] and cn not in aliases:
                    aliases.append(cn)
            item["aliases"] = aliases
        items.append(item)
    return items


def _build_difficulty(records: list[tuple]) -> dict:
    """把 Difficulty/LevelN 的词条整理成 {level: {reward, punishment, reward_en, punishment_en}}。"""
    box: dict[int, dict] = {}
    for cat, ident, _slug, sub, vals, _key, _src in records:
        if cat != "difficulty":
            continue
        c = core._normalize_text(vals)
        box.setdefault(ident, {})[sub] = c
    rules: dict[str, dict] = {}
    for lvl in sorted(box):
        r = box[lvl].get("RewardDescription") or {}
        p = box[lvl].get("PunishmentDescription") or {}
        rules[str(lvl)] = {
            "reward": core._clean_desc(r.get("cn", "")),
            "punishment": core._clean_desc(p.get("cn", "")),
            "reward_en": core._clean_desc(r.get("en", "")),
            "punishment_en": core._clean_desc(p.get("en", "")),
        }
    return rules


def build(merged: dict, data_dir: Path | str) -> dict:
    """把合并后的记录整理为分类条目。"""
    boxes: dict[str, dict] = {}
    diff_records: list[tuple] = []
    for (cat, ident, slug, sub), (_score, vals, key_text, src) in merged.items():
        if cat == "difficulty":
            diff_records.append((cat, ident, slug, sub, vals, key_text, src))
            continue
        rec = {"key": key_text, "src": src, "c": core._normalize_text(vals)}
        box = boxes.setdefault(cat, {}).setdefault(ident, {"Name": {}, "Description": {}})
        box.setdefault(sub, {})[slug] = rec
    kinds: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for kind in KIND_ORDER:
        items = _build_items(kind, boxes.get(kind, {}))
        kinds[kind] = {"label": KIND_LABELS[kind], "items": items}
        counts[kind] = len(items)
    return {
        "kinds": kinds,
        "counts": counts,
        "difficulty_rules": _build_difficulty(diff_records),
        "data_dir": str(data_dir),
    }


def count_regressions(old_payload: dict, new_counts: dict) -> list[tuple[str, int, int]]:
    """对比旧缓存的各类别条目数：新值低于旧值的 90% 且至少少 3 条即视为异常。"""
    old_counts = old_payload.get("counts") or {}
    drops = []
    for kind in GUARDED_KINDS + ("talent",):
        old_n = int(old_counts.get(kind) or 0)
        new_n = int(new_counts.get(kind) or 0)
        if old_n > 0 and new_n < old_n * 0.9 and (old_n - new_n) >= 3:
            drops.append((kind, old_n, new_n))
    return drops


# --------------------------------------------------------------------------
# 缓存与结果适配
# --------------------------------------------------------------------------
def cache_path(out_dir: Path) -> Path:
    return Path(out_dir) / CACHE_NAME


def _lingyong_sub_counts(items: list[dict]) -> dict[str, int]:
    cats: dict[str, int] = {}
    for it in items:
        c = it.get("category", "other")
        cats[c] = cats.get(c, 0) + 1
    return dict(sorted(cats.items(), key=lambda kv: kv[1], reverse=True))


def payload_to_result(payload: dict, out_dir: Path, from_cache: bool, elapsed: float = 0.0) -> dict:
    """把缓存 payload 适配成界面 / CLI 使用的 result 结构。"""
    out_dir = Path(out_dir)
    cats = payload.get("categories") or {}
    kinds: dict[str, dict] = {}
    for kind in KIND_ORDER:
        c = cats.get(kind) or {}
        kinds[kind] = {"label": c.get("label") or KIND_LABELS[kind], "items": c.get("items") or []}
    ly_items = kinds["lingyong"]["items"]
    cov = payload.get("save_coverage")
    files = {
        "csv": str(out_dir / "database.csv"),
        "json": str(out_dir / CACHE_NAME),
        "report": str(out_dir / "report.txt"),
    }
    return {
        "from_cache": from_cache,
        "elapsed": elapsed,
        "kinds": kinds,
        "kind_order": list(KIND_ORDER),
        "counts": {k: len(v["items"]) for k, v in kinds.items()},
        "items": ly_items,
        "categories": _lingyong_sub_counts(ly_items),
        "difficulty_rules": payload.get("difficulty_rules") or {},
        "coverage": cov if isinstance(cov, dict) and cov.get("groups") is not None else None,
        "generated_at": str(payload.get("generated_at") or ""),
        "game_dir": str(payload.get("game_dir") or ""),
        "scanned": payload.get("scanned") or [],
        "source_mtime_max": payload.get("source_mtime_max"),
        "warnings": list(payload.get("warnings") or []),
        "icons": payload.get("icons") or {},
        "failed": payload.get("failed", 0),
        "failed_by_kind": payload.get("failed_by_kind") or {},
        "files": files,
    }


def load_cache(out_dir: Path) -> dict | None:
    """读取本地数据库缓存；不存在、损坏或旧版结构时返回 None。"""
    p = cache_path(out_dir)
    try:
        if not p.exists():
            return None
        payload = json.loads(p.read_text("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA:
        return None
    cats = payload.get("categories")
    if not isinstance(cats, dict):
        return None
    ly = cats.get("lingyong")
    if not isinstance(ly, dict) or not isinstance(ly.get("items"), list) or not ly["items"]:
        return None
    return payload


def cached_to_result(payload: dict, out_dir: Path) -> dict:
    return payload_to_result(payload, out_dir, from_cache=True)


# --------------------------------------------------------------------------
# 输出文件
# --------------------------------------------------------------------------
def _atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def write_outputs(payload: dict, out_dir: Path, log=None) -> dict:
    """写出 database.json（缓存）/ database.csv / report.txt，并清理旧版灵俑表缓存。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cats = payload["categories"]

    json_path = out_dir / CACHE_NAME
    _atomic_write_text(json_path, json.dumps(payload, ensure_ascii=False, indent=1))

    csv_path = out_dir / "database.csv"
    tmp = csv_path.with_name(csv_path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADERS)
        for kind in KIND_ORDER:
            for it in (cats.get(kind) or {}).get("items", []):
                w.writerow([
                    KIND_LABELS[kind], it["id"],
                    it.get("category_label", "") if kind == "lingyong" else "",
                    it.get("name_cn", ""), it.get("name_en", ""), it.get("name_tw", ""),
                    it.get("name_ja", ""), it.get("name_ko", ""),
                    it.get("desc_cn", ""), it.get("desc_en", ""),
                    it.get("level", ""), it.get("variants", ""), it.get("key", ""), it.get("source", ""),
                ])
    os.replace(tmp, csv_path)

    report_path = out_dir / "report.txt"
    lines: list[str] = []
    lines.append("数据库 · 生成报告")
    lines.append("=" * 44)
    lines.append(f"工具版本 : {payload['version']}")
    lines.append(f"生成时间 : {payload['generated_at']}")
    lines.append(f"游戏目录 : {payload['game_dir']}")
    lines.append("")
    lines.append(f"条目总数 : {sum(payload['counts'].values())}（{len(KIND_ORDER)} 类）")
    for kind in KIND_ORDER:
        items = (cats.get(kind) or {}).get("items", [])
        desc_n = sum(1 for it in items if it.get("has_desc"))
        extra = ""
        if kind == "lingyong":
            extra = "  [" + "、".join(f"{core.CATEGORY_LABELS.get(k, k)} {v}" for k, v in _lingyong_sub_counts(items).items()) + "]"
        lines.append(f"  - {KIND_LABELS[kind]} : {len(items)} 条（带描述 {desc_n}）{extra}")
    rules = payload.get("difficulty_rules") or {}
    lines.append(f"难度规则 : {len(rules)} 个难度（Level 0–{max((int(k) for k in rules), default=0)}）")
    lines.append("")
    lines.append("扫描文件 :")
    for s in payload.get("scanned", []):
        bk = "、".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in (s.get("by_kind") or {}).items())
        lines.append(f"  - {s['name']}  ({s['size'] / 1048576:.1f} MB)  命中 {s['entries']}" + (f"（{bk}）" if bk else ""))
    fb = payload.get("failed_by_kind") or {}
    if fb:
        bits = "、".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in fb.items())
        lines.append(f"结构不符跳过 : {payload.get('failed', 0)} 条（{bits}；通常是空词条或元数据表，属正常）")
    else:
        lines.append("结构不符跳过 : 0 条")
    lines.append("")
    lines.append("抽样校验 :")
    samples = (("lingyong", "麒麟"), ("lingyong", "貔貅"), ("relic", "竹餐篮"), ("offering", "树莓"),
               ("fanzhong", "大四喜"), ("role", "马面·阿骐"), ("shuyu", "镇邪"), ("achievement", "修途·壹"))
    for kind, nm in samples:
        items = (cats.get(kind) or {}).get("items", [])
        hit = next((it for it in items if it.get("name_cn") == nm), None)
        if hit:
            d = hit.get("desc_cn", "")
            lines.append(f"  [{KIND_LABELS[kind]}] {nm} → id={hit['id']} / {hit['name_en']}"
                         + (f"  ｜ {d[:52]}{'…' if len(d) > 52 else ''}" if d else "  ｜ （无描述）"))
        else:
            lines.append(f"  [{KIND_LABELS[kind]}] {nm} → 未找到")
    cov = payload.get("save_coverage")
    lines.append("")
    if cov:
        lines.append(f"存档覆盖 : {cov['db_path']}")
        for g in cov["groups"]:
            tail = f"  缺 {g['missing']}" if g["missing"] else ""
            lines.append(f"  - {g['label']} : {g['matched']}/{g['count']}{tail}")
        if cov["current_run"]:
            lines.append("  当前对局 : " + "、".join(f"{x['id']} {x['name']}" for x in cov["current_run"]))
        if cov["missing_total"]:
            lines.append(f"  ⚠ 存档中有 {cov['missing_total']} 个 id 在数据库里没有名称")
    else:
        lines.append("存档覆盖 : 未读取到存档（跳过）")
    icons = payload.get("icons") or {}
    if icons.get("checked"):
        lines.append("")
        lines.append(f"图标 : 已提取 {icons.get('count', 0)}/{icons.get('total', 0)} 个灵俑图标 → out/icons/")
    warns = payload.get("warnings") or []
    if warns:
        lines.append("")
        lines.append("警告 :")
        for wmsg in warns:
            lines.append(f"  - {wmsg}")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 清理 v1.x 的旧表输出（新缓存为 database.json，避免两份数据并存误导）
    for legacy in ("lingyong_id_name.json", "lingyong_id_name.csv"):
        lp = out_dir / legacy
        try:
            if lp.exists():
                lp.unlink()
                if log:
                    log(f"已移除旧版缓存文件：{legacy}")
        except OSError:
            pass
    return {"csv": str(csv_path), "json": str(json_path), "report": str(report_path)}


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def generate(game_dir: Path, out_dir: Path, log=None, progress=None, deep: bool = False,
             force: bool = False, with_icons: bool = True) -> dict:
    """完整流程：扫描 → 构建 → 护栏 → 图标 → 写出数据库缓存与导出文件。"""
    def _log(msg):
        if log:
            log(msg)

    def _prog(v, m=""):
        if progress:
            progress(v, m)

    t0 = time.time()
    game_dir = Path(game_dir)
    out_dir = Path(out_dir)
    _log(f"游戏目录：{game_dir}")
    _prog(4, "校验游戏目录 …")
    data_dir = core.validate_game_dir(game_dir)
    _log(f"数据目录：{data_dir}")

    old = load_cache(out_dir)
    collected = collect(data_dir, log=log, progress=progress, deep=deep)
    _prog(56, "整理各类别条目 …")
    built = build(collected["merged"], data_dir)
    counts = built["counts"]
    kinds = built["kinds"]

    if old is not None and not force:
        drops = count_regressions(old, counts)
        if drops:
            raise CacheRegression(old.get("counts") or {}, counts, drops)

    ly_items = kinds["lingyong"]["items"]
    warnings: list[str] = []
    for s in collected["skipped"]:
        warnings.append(f"扫描时跳过文件 {s}")
    for kind in GUARDED_KINDS + ("talent",):
        if counts.get(kind, 0) == 0:
            warnings.append(f"没有提取到任何「{KIND_LABELS[kind]}」词条（游戏更新后词条格式可能改变）")
    for kind, n in (collected["failed_by_kind"] or {}).items():
        kind_hits = 0
        for s in collected["scanned"]:
            kind_hits += int((s.get("by_kind") or {}).get(kind, 0))
        if kind_hits and n > max(20, kind_hits * 2):
            warnings.append(f"「{KIND_LABELS.get(kind, kind)}」有 {n} 条词条结构不符已跳过")

    _prog(62, "读取存档覆盖情况 …")
    cov = None
    db = core.find_save_db()
    if ly_items and db:
        cov = core.save_coverage(db, {it["id"]: it for it in ly_items})
        if cov is None:
            warnings.append("找到了 game.db 但读取失败，已跳过存档覆盖统计")
    elif not db:
        warnings.append("未找到存档 game.db，已跳过存档覆盖统计")

    icon_summary = {"checked": False, "count": 0, "total": len(ly_items), "warning": ""}
    if with_icons and ly_items:
        _prog(68, "提取灵俑图标 …")
        try:
            from . import icons as _icons
            icon_summary = _icons.extract(game_dir, out_dir, ly_items, log=log, progress=progress)
            icon_summary["checked"] = True
            if icon_summary.get("warning"):
                warnings.append(icon_summary["warning"])
        except Exception as exc:  # noqa: BLE001  图标失败不影响数据库
            warnings.append(f"图标提取失败（数据库仍可用）：{exc}")
    else:
        icon_summary["warning"] = "未请求提取图标" if not with_icons else ""

    scanned = collected["scanned"]
    payload = {
        "tool": "LingYongTable",
        "schema": SCHEMA,
        "version": core.TOOL_VERSION,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": str(game_dir),
        "data_dir": str(data_dir),
        "scanned": scanned,
        "source_mtime_max": max((float(s.get("mtime") or 0) for s in scanned), default=0.0),
        "failed": sum((collected["failed_by_kind"] or {}).values()),
        "failed_by_kind": collected["failed_by_kind"] or {},
        "slow_scan_skipped": [],
        "counts": counts,
        "categories": kinds,
        "difficulty_rules": built["difficulty_rules"],
        "save_coverage": (
            {k: cov[k] for k in ("db_path", "groups", "current_run", "missing_total")}
            if cov else None
        ),
        "icons": {"checked": bool(icon_summary.get("checked")), "count": icon_summary.get("count", 0),
                  "total": icon_summary.get("total", len(ly_items))},
        "warnings": list(warnings),
    }
    _prog(94, "写出数据库缓存与报告 …")
    files = write_outputs(payload, out_dir, log=log)
    result = payload_to_result(payload, out_dir, from_cache=False, elapsed=round(time.time() - t0, 2))
    result["files"] = files
    _log(f"完成：{sum(counts.values())} 条（{len(KIND_ORDER)} 类），用时 {result['elapsed']} 秒")
    _log(f"输出目录：{out_dir}")
    _prog(100, "完成")
    return result
