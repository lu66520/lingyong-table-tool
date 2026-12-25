# -*- coding: utf-8 -*-
"""自动探测《我在地府打麻将》的游戏安装目录（Epic / Steam / 常见路径）。"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .core import validate_game_dir

SKIP_DIRS = {
    "windows", "$recycle.bin", "system volume information", "programdata", "users",
    "recovery", "perflogs", "msocache", "node_modules", ".git", "appdata", "intel",
    "amd", "nvidia", "documents and settings", "config.msi", "boot",
}


def _looks_like_game_dir(p: Path) -> bool:
    try:
        if not p.is_dir():
            return False
        if not (p / "GameAssembly.dll").exists():
            return False
        exes = [x for x in p.glob("*.exe") if "demonic" in x.name.lower()]
        if not exes:
            return False
        for child in p.iterdir():
            if child.is_dir() and child.name.endswith("_Data") and (child / "sharedassets0.assets").exists():
                return True
    except OSError:
        return False
    return False


def _from_epic_manifests():
    out = []
    manifests_dirs = [
        Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests"),
        Path(r"C:\ProgramData\Epic\Epic\Data\Manifests"),
    ]
    for d in manifests_dirs:
        if not d.is_dir():
            continue
        for item in d.glob("*.item"):
            try:
                data = json.loads(item.read_text("utf-8", errors="ignore"))
            except Exception:
                continue
            name = str(data.get("DisplayName", "")) + str(data.get("AppName", ""))
            loc = data.get("InstallLocation")
            if loc and ("demonic" in name.lower() or "地府" in name or "mahjong" in name.lower()):
                out.append(Path(loc))
    return out


def _from_steam():
    out = []
    try:
        import winreg  # type: ignore
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, r"Software\Valve\Steam") as k:
                    steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
            except OSError:
                continue
            vdfs = [steam / "steamapps" / "libraryfolders.vdf"]
            for extra in (steam / "steamapps" / "common"):
                pass
            for vdf in vdfs:
                if not vdf.exists():
                    continue
                for line in vdf.read_text("utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if line.startswith('"path"'):
                        parts = line.split('"')
                        if len(parts) >= 4:
                            lib = Path(parts[3].replace("\\\\", "\\"))
                            vdfs.append(lib / "steamapps" / "libraryfolders.vdf")
                            for cand in (lib / "steamapps" / "common").glob("*"):
                                if cand.is_dir() and ("demonic" in cand.name.lower() or "mahjong" in cand.name.lower() or "地府" in cand.name):
                                    out.append(cand)
    except Exception:
        pass
    return out


def _from_common_roots():
    out = []
    roots = [
        Path(r"C:\Program Files\Epic Games"), Path(r"C:\Program Files (x86)\Epic Games"),
        Path(r"D:\Program Files\Epic Games"), Path(r"D:\Epic Games"), Path(r"D:\Games"),
        Path(r"D:\Game"), Path(r"E:\Epic Games"), Path(r"E:\Games"),
    ]
    for r in roots[:6]:
        if r.is_dir():
            try:
                for cand in r.iterdir():
                    if cand.is_dir():
                        out.append(cand)
                        try:
                            for sub in cand.iterdir():
                                if sub.is_dir():
                                    out.append(sub)
                        except OSError:
                            pass
            except OSError:
                pass
    return out


def _scan_drives(max_depth=4, time_budget=6.0):
    """有限深度遍历固定磁盘，找 Demonic Mahjong.exe 所在目录。"""
    t0 = time.time()
    found = []
    if os.name != "nt":
        return found
    import string
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        if not root.exists():
            continue
        queue = [(root, 0)]
        while queue and time.time() - t0 < time_budget:
            cur, depth = queue.pop(0)
            try:
                entries = list(os.scandir(cur))
            except OSError:
                continue
            for e in entries:
                if time.time() - t0 > time_budget:
                    break
                if not e.is_dir(follow_symlinks=False):
                    continue
                nm = e.name.lower()
                if nm in SKIP_DIRS or nm.startswith("."):
                    continue
                p = Path(e.path)
                if "demonic" in nm or "mahjong" in nm or "地府" in e.name:
                    try:
                        for f in os.scandir(p):
                            if f.is_file() and f.name.lower().startswith("demonic") and f.name.lower().endswith(".exe"):
                                found.append(p)
                                break
                    except OSError:
                        pass
                if depth + 1 < max_depth:
                    queue.append((p, depth + 1))
    return found


def detect_game_dir(extra_candidates=None):
    """返回 (path, how) 或 (None, '')。"""
    seen = set()

    def try_cands(cands, how):
        for c in cands:
            try:
                c = Path(c)
                if c in seen:
                    continue
                seen.add(c)
                if _looks_like_game_dir(c):
                    validate_game_dir(c)
                    return c, how
            except Exception:
                continue
        return None, ""

    if extra_candidates:
        p, how = try_cands(extra_candidates, "config")
        if p:
            return p, how

    p, how = try_cands(_from_epic_manifests(), "Epic 清单")
    if p:
        return p, how

    p, how = try_cands(_from_steam(), "Steam 库")
    if p:
        return p, how

    p, how = try_cands(_from_common_roots(), "常见安装位置")
    if p:
        return p, how

    p, how = try_cands(_scan_drives(), "磁盘扫描")
    if p:
        return p, how
    return None, ""
