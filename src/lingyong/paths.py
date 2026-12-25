# -*- coding: utf-8 -*-
"""路径工具：打包/源码两种运行方式下的根目录与资源定位。"""
from __future__ import annotations

import sys
from pathlib import Path


def app_root() -> Path:
    """工具根目录：打包后为 exe 所在目录（dist/LingYongTable），源码运行时为项目根。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def res_path(rel: str) -> Path:
    """资源文件路径（assets/...）。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / rel
