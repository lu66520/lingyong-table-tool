# -*- mode: python ; coding: utf-8 -*-
"""LingYongTable 精简打包配置（v2.1.0）。

相比 `--collect-all` + 默认 Qt hook 的产物，这里只做「过滤打包文件」：
保留 UnityPy 图标链路需要的包，去掉调试符号、未用 Qt 模块/插件与 OpenSSL。
不改任何运行期逻辑。
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)
SRC = ROOT / "src"

datas = [(str(SRC / "assets"), "assets")]
binaries = []
hiddenimports = []

# 图标提取链路需要的包：保留 collect_all 的 hiddenimports/binaries，随后过滤无用数据文件
# 注：fmod_toolkit / pyfmodex 在 UnityPy 导入期就会加载 fmod.dll，即使不导出音频也必须保留
for _pkg in (
    "UnityPy", "texture2ddecoder", "etcpak", "astc_encoder", "lz4", "brotli",
    "archspec", "fmod_toolkit", "pyfmodex",
):
    _d, _b, _h = collect_all(_pkg)
    datas += _d
    binaries += _b
    hiddenimports += _h

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 未使用的 Qt 模块（QtNetwork/QtSvg 只被 PySide6 默认 hook 带入）
        "PySide6.QtNetwork",
        "PySide6.QtSvg",
        # 未被任何代码使用、但会被传递引入的包
        "setuptools",
        "pkg_resources",
        "unittest",
        "pydoc",
        "pydoc_data",
        "doctest",
        # 无网络访问：去掉 OpenSSL（hashlib 回退内置 _sha1，见下方校验）
        "ssl",
        "_ssl",
        "_hashlib",
    ],
    noarchive=False,
    optimize=2,
)


def _n(entry):
    return entry[0].replace("\\", "/")


# 二进制过滤：只删确定不用的文件
_BIN_DROP_EXACT = {
    "PySide6/opengl32sw.dll",       # 20MB 软件 OpenGL，QWidget 不需要
    "PySide6/Qt6Network.dll",
    "PySide6/QtNetwork.pyd",
    "PySide6/Qt6Svg.dll",
    "PySide6/plugins/iconengines/qsvgicon.dll",
    "PySide6/plugins/imageformats/qsvg.dll",
    "PySide6/plugins/platforms/qdirect2d.dll",
    "PySide6/plugins/platforms/qoffscreen.dll",
    "PySide6/plugins/platforms/qminimal.dll",
    "PySide6/plugins/styles/qmodernwindowsstyle.dll",   # 强制 Fusion 样式，不加载系统样式插件
    "PySide6/plugins/imageformats/qtiff.dll",
    "PySide6/plugins/imageformats/qjpeg.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/imageformats/qicns.dll",
    "PySide6/plugins/imageformats/qtga.dll",
    "PySide6/plugins/imageformats/qwbmp.dll",
    "PySide6/plugins/imageformats/qgif.dll",
    # PIL 仅需 PNG 读写与缩略图：去掉 AVIF/WebP/FreeType/CMS/Tk 绑定
    "PIL/_avif.cp312-win_amd64.pyd",
    "PIL/_webp.cp312-win_amd64.pyd",
    "PIL/_imagingft.cp312-win_amd64.pyd",
    "PIL/_imagingcms.cp312-win_amd64.pyd",
    "PIL/_imagingtk.cp312-win_amd64.pyd",
    # OpenSSL（随 _ssl/_hashlib 一起不再需要）
    "libcrypto-3-x64.dll",
    "libcrypto-3.dll",
    "libssl-3-x64.dll",
    "libssl-3.dll",
}

a.binaries = [
    e for e in a.binaries
    if _n(e) not in _BIN_DROP_EXACT
    and "PySide6/plugins/tls/" not in _n(e)
    and "PySide6/plugins/networkinformation/" not in _n(e)
]


def _keep_data(name: str) -> bool:
    n = name.replace("\\", "/")
    # 调试符号 / 类型存根 / 元数据
    if n.endswith((".iobj", ".ipdb", ".pyi")):
        return False
    if "/" in n and n.split("/", 1)[0].endswith(".dist-info"):
        return False
    # Qt 自带翻译文件：界面全为中文且使用自绘弹窗，未安装 QTranslator
    if n.startswith("PySide6/translations/"):
        return False
    # collect_all 会把 .py 源文件同时作为数据重复打一份；模块本体已在 PYZ 中
    if n.endswith(".py"):
        return False
    return True


a.datas = [e for e in a.datas if _keep_data(_n(e))]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LingYongTable",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(SRC / "assets" / "app.ico")],
)
