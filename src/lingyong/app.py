# -*- coding: utf-8 -*-
"""入口：图形界面 / 命令行两种模式。"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from . import core, db
from .paths import app_root


def _out(*args):
    """打包为窗口程序后 stdout 可能为 None，做一次保护。"""
    try:
        if sys.stdout is not None:
            print(*args)
            sys.stdout.flush()
    except Exception:
        pass


def cli_main(argv) -> int:
    from . import gamedir

    p = argparse.ArgumentParser(prog="LingYongTable", description="《我在地府打麻将》本地数据库（9 类词条 + 难度规则）+ 存档管理（只改存档）")
    p.add_argument("--game-dir", help="游戏安装目录；不填则自动探测")
    p.add_argument("--out", help="输出目录；默认 <工具目录>/out")
    p.add_argument("--deep", action="store_true", help="额外扫描 StreamingAssets/aa 下的资源包（数据搬家时使用）")
    p.add_argument("--force", action="store_true",
                   help="忽略「条目骤降」护栏，强制覆盖本地数据库缓存（仅在确认游戏更新改变了词条结构时使用）")
    p.add_argument("--no-icons", action="store_true", help="跳过灵俑图标提取（只更新数据库文本；图标提取需要 UnityPy / pypinyin）")
    p.add_argument("--save-db", help="指定存档 game.db 路径（默认自动定位）")
    p.add_argument("--save-backup-dir", help="备份目录；默认 <工具目录>/backups")
    p.add_argument("--save-list", action="store_true", help="只读列出存档灵俑栏情况")
    p.add_argument("--save-add", type=int, metavar="ID", help="向空位添加一只灵俑")
    p.add_argument("--save-del", type=int, metavar="ID", help="从灵俑栏删除一只灵俑")
    p.add_argument("--save-replace", nargs=2, type=int, metavar=("OLD", "NEW"), help="把 OLD 替换为 NEW")
    p.add_argument("--save-show", action="store_true", help="只读显示存档里的数值字段（对局内 / 局外 / 更多设置）")
    p.add_argument("--save-set", action="append", metavar="KEY=VALUE",
                   help="修改数值，可多次，例如 --save-set coin=9999 --save-set 魂力上限=240；"
                        "KEY 可用字段名（coin、hp…）或中文名（金币、命…）")
    p.add_argument("--allow-meta", action="store_true",
                   help="允许修改局外数值（修为 / 精魄）；不加此项时局外字段一律拒绝")
    p.add_argument("--save-dry-run", action="store_true", help="只预览不写入")
    p.add_argument("--save-restore", metavar="BACKUP_FILE", help="把存档还原到指定备份文件")
    args = p.parse_args(argv)

    save_flags = (
        args.save_list or args.save_add is not None or args.save_del is not None
        or args.save_replace or args.save_restore or args.save_show or args.save_set
    )
    if save_flags:
        return cli_save(args, out_dir=Path(args.out) if args.out else app_root() / "out")

    game_dir = args.game_dir
    if not game_dir:
        gp, how = gamedir.detect_game_dir()
        if not gp:
            _out("未找到游戏安装目录，请用 --game-dir 手动指定")
            return 2
        game_dir = str(gp)
        _out(f"已通过「{how}」定位游戏目录：{game_dir}")

    out_dir = Path(args.out) if args.out else app_root() / "out"
    try:
        res = db.generate(Path(game_dir), out_dir, log=_out, deep=args.deep,
                          force=args.force, with_icons=not args.no_icons)
    except db.CacheRegression as exc:
        _out(f"已中止写入（条目骤降护栏）：{exc}")
        _out("确认游戏确实更新后，可加 --force 强制覆盖本地数据库缓存。")
        return 3
    except Exception as exc:  # noqa: BLE001
        _out(f"更新数据库失败：{exc}")
        return 2

    counts = res["counts"]
    ly_items = res["items"]
    _out("")
    _out(f"数据库条目：{sum(counts.values())} 条（{len(counts)} 类）")
    for kind in res["kind_order"]:
        n = counts.get(kind, 0)
        extra = ""
        if kind == "lingyong":
            extra = f"（含描述 {sum(1 for it in ly_items if it.get('has_desc'))}/{n}；" + "、".join(
                f"{core.CATEGORY_LABELS.get(c, c)} {v}" for c, v in res["categories"].items()) + "）"
        _out(f"  - {db.KIND_LABELS[kind]}：{n}{extra}")
    rules = res.get("difficulty_rules") or {}
    if rules:
        _out(f"难度规则：{len(rules)} 个难度（Level 0–{max(int(k) for k in rules if str(k).isdigit())}）")
    cov = res.get("coverage")
    if cov:
        m = sum(g["matched"] for g in cov["groups"])
        t = sum(g["count"] for g in cov["groups"])
        _out(f"存档覆盖：{m}/{t}")
    ic = res.get("icons") or {}
    if ic.get("checked"):
        _out(f"灵俑图标：{ic.get('count', 0)}/{ic.get('total', 0)} → {out_dir / 'icons'}")
    for wmsg in res.get("warnings") or []:
        _out(f"警告：{wmsg}")
    _out(f"CSV  ：{res['files']['csv']}")
    _out(f"JSON ：{res['files']['json']}")
    _out(f"报告 ：{res['files']['report']}")
    return 0


def _print_stats(data) -> None:
    from . import save

    groups = (
        ("对局内", save.RUN_KEYS),
        ("局外（默认锁定，修改需加 --allow-meta）", save.META_KEYS),
        ("更多设置", save.ADV_KEYS),
    )
    for title, keys in groups:
        _out(f"[{title}]")
        for k in keys:
            spec = save.FIELDS[k]
            if k in data.stats:
                _out(f"  {spec.label}（{k}）= {save.fmt_stat(data.stats[k])}    范围 {save.fmt_stat(spec.lo)} ~ {save.fmt_stat(spec.hi)}")
            else:
                _out(f"  {spec.label}（{k}）= 存档中无此字段")
        _out("")


def _resolve_stat_key(name: str) -> str:
    from . import save

    raw = name.strip()
    if raw in save.FIELDS:
        return raw
    low = raw.lower()
    if low in save.FIELDS:
        return low
    for key, spec in save.FIELDS.items():
        if raw == spec.label:
            return key
    raise save.SaveError(
        f"未知的数值字段：{name!r}；可用：{'、'.join(k for k in save.FIELDS)} 或中文名（如 金币、魂力上限、修为）"
    )


def _parse_set(item: str) -> tuple[str, str]:
    from . import save

    if "=" not in item:
        raise save.SaveError(f"--save-set 需要写成 KEY=VALUE，例如 coin=9999（收到 {item!r}）")
    key, val = item.split("=", 1)
    return _resolve_stat_key(key), val.strip()


def _load_base_info(out_dir: Path) -> tuple[set[int] | None, dict[int, str]]:
    """从数据库缓存读取基础段（1–999）灵俑 id 集合与名称；读不到时返回 (None, {})。"""
    try:
        payload = db.load_cache(out_dir)
        if payload is not None:
            items = ((payload.get("categories") or {}).get("lingyong") or {}).get("items") or []
            ids = {
                int(it["id"]) for it in items
                if it.get("category") == "base" and 1 <= int(it["id"]) <= 999
            }
            names = {int(it["id"]): str(it.get("name_cn") or "") for it in items}
            if ids:
                return ids, names
    except Exception:
        pass
    return None, {}


def _print_overview(data, out_dir: Path):
    """打印存档概览（当前角色 / 当前对局 / 最后保存）；不再打印战绩与收集。"""
    info = data.info or {}
    if not info:
        return
    from . import roles

    _out("概览：")
    cid = info.get("character_id")
    if cid is None:
        _out("  当前角色：—")
    else:
        name = (roles.load_role_names(out_dir, None).get(cid) or {}).get("name") or f"角色 #{cid}"
        bits = [f"ID {cid}"]
        if info.get("character_level") is not None:
            bits.append(f"等级 {info['character_level']}")
        a, p = info.get("character_active_skill"), info.get("character_passive_skill")
        if a is not None and p is not None:
            bits.append(f"技能 {a}/{p}")
        _out(f"  当前角色：{name}（{' · '.join(bits)}）")
    d = info.get("difficulty")
    if info.get("in_game"):
        parts = [f"第 {info['chapter']} 章" if info.get("chapter") is not None else "",
                 f"第 {info['section']} 节" if info.get("section") is not None else "",
                 f"第 {info['layer']} 层" if info.get("layer") is not None else ""]
        _out("  当前对局：" + " · ".join(x for x in parts if x) + (f"（难度 {d} · 进行中）" if d is not None else "（进行中）"))
    else:
        _out("  当前对局：无进行中的对局" + (f"（当前难度 {d}）" if d is not None else ""))
    ts = info.get("save_ts")
    if ts:
        try:
            _out("  最后保存：" + datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S"))
        except (OverflowError, OSError, ValueError):
            pass


def cli_save(args, out_dir: Path) -> int:
    from . import save

    db = Path(args.save_db) if args.save_db else save.find_save_db()
    if db is None or not db.exists():
        _out("未找到存档 game.db，请用 --save-db 指定路径")
        return 2
    backup_dir = Path(args.save_backup_dir) if args.save_backup_dir else app_root() / "backups"

    try:
        if args.save_restore:
            res = save.restore_backup(db, Path(args.save_restore), backup_dir)
            _out(f"已还原存档：{args.save_restore}")
            _out(f"还原前已备份：{res['pre_restore']}")
            _out("当前灵俑栏：" + ", ".join(map(str, res["owned"])))
            return 0

        data = save.load_save(db)
        _out(f"存档：{db}")
        _out(f"版本：v{data.version} · 槽位上限 {data.slot_num} · 已拥有 {len(data.owned)} · 空位 {data.empty_slots}")
        owned_map = {i: k + 1 for k, i in enumerate(data.owned)}
        for i in data.owned:
            x = save.describe_xcp(data.xcp, i)
            _out(f"  槽位 {owned_map[i]}: {i}" + (f"（含成长：{x}，保存时清除）" if x else ""))
        _out("Xcp 键：" + (", ".join(data.xcp_keys) or "无"))
        _out("仓库：" + (", ".join(map(str, data.repository)) or "无") + " · 已解锁：" + str(len(data.unlocked)))
        if data.problems:
            _out("只读原因：" + "；".join(data.problems))
        if args.save_show:
            _out("")
            _print_overview(data, out_dir)
            _out("")
            _print_stats(data)
        want_edit = (
            args.save_add is not None or args.save_del is not None or args.save_replace or bool(args.save_set)
        )
        if not want_edit:
            return 0

        if data.read_only:
            _out("当前存档为只读，不能编辑")
            return 2

        base_ids, names = _load_base_info(out_dir)
        draft = save.Draft(data, base_ids=base_ids, name_of=names.get, allow_meta=bool(args.allow_meta))
        if args.save_replace:
            draft.replace(args.save_replace[0], args.save_replace[1])
        if args.save_add is not None:
            draft.add(args.save_add)
        if args.save_del is not None:
            draft.remove(args.save_del)
        for item in (args.save_set or []):
            key, val = _parse_set(item)
            draft.set_stat(key, val)
        if not draft.dirty:
            _out("没有需要保存的更改")
            return 0
        _out("待保存的更改：")
        for line in draft.preview_lines():
            _out("  · " + line)
        if draft.meta_changes() and not args.allow_meta:
            _out("（包含局外数值但未允许，已中止）")
            return 2
        if draft.xcp_cleared():
            _out("将清除的成长记录：" + ", ".join(map(str, draft.xcp_cleared())))
        if args.save_dry_run:
            _out("（dry-run，未写入）")
            return 0
        res = save.apply_draft(data, draft, backup_dir)
        _out("已保存到存档：" + "；".join(res["summary"]))
        _out("备份：" + res["backup"])
        _out("当前灵俑栏：" + ", ".join(map(str, res["owned"])))
        return 0
    except save.SaveError as exc:
        _out(f"操作失败：{exc}")
        return 2


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if "--version" in argv:
        _out(f"LingYongTable {core.TOOL_VERSION}")
        return 0

    if "--cli" in argv:
        rest = [a for a in argv if a != "--cli"]
        return cli_main(rest)

    # 图形界面
    start_dir = None
    screenshot = None
    screenshot_page = "save"
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--game-dir" and i + 1 < len(argv):
            start_dir = argv[i + 1]
            i += 2
            continue
        if a == "--screenshot" and i + 1 < len(argv):
            screenshot = argv[i + 1]
            i += 2
            continue
        if a == "--screenshot-page" and i + 1 < len(argv):
            screenshot_page = argv[i + 1]
            i += 2
            continue
        if a in ("-h", "--help"):
            _out("用法：LingYongTable [--game-dir 路径] 打开图形界面（存档管理 / 数据库）")
            _out("命令行：LingYongTable --cli [--game-dir 路径] [--out 路径] [--deep] [--force] [--no-icons] 更新数据库")
            _out("        （数据库缓存在 out/database.json，界面启动直接读缓存；游戏更新后手动更新）")
            _out("        （--force 忽略条目骤降护栏强制覆盖；--no-icons 跳过灵俑图标提取）")
            _out("存档：  LingYongTable --cli --save-list | --save-show [--save-db 路径]")
            _out("        LingYongTable --cli --save-add ID | --save-del ID | --save-replace OLD NEW [--save-dry-run]")
            _out("        LingYongTable --cli --save-set coin=9999 --save-set 魂力上限=240 [--save-dry-run]")
            _out("        （修改修为 / 精魄需额外加 --allow-meta；可与灵俑改动一起保存）")
            _out("        LingYongTable --cli --save-restore 备份文件")
            return 0
        i += 1

    from .ui import run_gui
    return run_gui(start_dir=start_dir, screenshot_path=screenshot, screenshot_page=screenshot_page)
