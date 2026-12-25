# -*- coding: utf-8 -*-
"""数据库 + 存档管理 · 桌面界面（PySide6）。

v2.1.0：
  - 顶部导航顺序为「存档管理」（默认首页）→「数据库」；
  - 「数据库」页由 9 类本地化词条（灵俑 / 遗物 / 祭品 / 番种 / 角色 / 成就 / 天赋 / 术语 / 宝牌与牌灵）
    + 第 10 个只读标签「难度规则」组成，灵俑页带子类筛选与图标；
  - 数据库只在首次 / 手动点「更新数据库」时扫描游戏，其余时间直接读 out/database.json 缓存；
  - 读取结果比旧缓存骤降时（db.CacheRegression）弹窗询问是否强制覆盖，不静默丢数据。
"""
from __future__ import annotations

import html
import json
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl, QRectF
from PySide6.QtGui import QIcon, QFont, QColor, QDesktopServices, QPixmap, QPainter
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QProgressBar, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QPlainTextEdit, QTextBrowser, QFileDialog, QCheckBox,
    QStackedWidget, QScrollArea, QSizePolicy,
)

from . import core, gamedir, db, icons, dialogs
from .paths import app_root, res_path

APP_TITLE = "数据库与存档管理 · 我在地府打麻将"
APP_NAME = "灵俑数据库"
# 界面样式表与配色 token 集中在 theme.py（做外观美化时优先改那个文件）
from .theme import QSS, PALETTE as P  # noqa: E402

ACCENT = P["accent"]
C_TEXT, C_MUTED, C_FAINT = P["text"], P["muted"], P["faint"]
C_ACCENT, C_ACCENT_SOFT = P["accent"], P["accent_soft"]
SEARCH_ROLE = int(Qt.ItemDataRole.UserRole) + 1

CAT_COLORS = {
    "base": P["accent"],
    "lv": P["muted"],
    "fake": P["muted"],
    "other": P["faint"],
}
CAT_BG = {
    "base": P["accent_soft"],
    "lv": P["row_line"],
    "fake": P["row_line"],
    "other": P["row_line"],
}
# 灵俑子类在界面上更直观的叫法（筛选按钮 / 表格「分类」列 / 详情徽标共用）
SUB_LABELS = {"base": "基础段", "lv": "等级变体", "fake": "假灵俑", "other": "其他变体"}
SUB_ORDER = ("base", "lv", "fake", "other")
# 非灵俑类别的徽标配色（单一强调色 + 中性灰阶派生）
KIND_COLORS = {
    "relic": P["text"], "offering": P["muted"], "fanzhong": P["muted"], "role": P["text"],
    "achievement": P["accent"], "talent": P["muted"], "shuyu": P["muted"], "difficulty": P["accent"],
    "baoling": P["accent"],
}
KIND_BG = {
    "relic": P["row_line"], "offering": P["row_line"], "fanzhong": P["row_line"], "role": P["row_line"],
    "achievement": P["accent_soft"], "talent": P["row_line"], "shuyu": P["row_line"],
    "difficulty": P["accent_soft"], "baoling": P["accent_soft"],
}
KIND_TABS = list(db.KINDS) + [("difficulty", "难度规则")]


def _cat_style(it: dict) -> tuple[str, str]:
    """条目的徽标（前景色, 背景色）。"""
    if it.get("kind") == "lingyong":
        cat = it.get("category", "other")
        return CAT_COLORS.get(cat, P["faint"]), CAT_BG.get(cat, P["row_line"])
    k = it.get("kind", "")
    return KIND_COLORS.get(k, P["faint"]), KIND_BG.get(k, P["row_line"])


def _cat_label(it: dict) -> str:
    if it.get("kind") == "lingyong":
        return SUB_LABELS.get(it.get("category", "other"), it.get("category_label") or "其他变体")
    return it.get("kind_label") or it.get("kind", "")


class Worker(QThread):
    log = Signal(str)
    progress = Signal(int, str)
    done = Signal(object)
    failed = Signal(str)
    regressed = Signal(object)

    def __init__(self, game_dir: Path, out_dir: Path, deep: bool = False, force: bool = False, with_icons: bool = True):
        super().__init__()
        self.game_dir = game_dir
        self.out_dir = out_dir
        self.deep = deep
        self.force = force
        self.with_icons = with_icons

    def run(self):
        try:
            res = db.generate(
                self.game_dir, self.out_dir,
                log=lambda m: self.log.emit(m),
                progress=lambda v, m: self.progress.emit(v, m),
                deep=self.deep, force=self.force, with_icons=self.with_icons,
            )
            self.done.emit(res)
        except db.CacheRegression as exc:
            self.regressed.emit(exc)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    def __init__(self, start_dir: str | None = None, screenshot_path: str | None = None):
        super().__init__()
        self.root = app_root()
        self.config_path = self.root / "config.json"
        self.out_dir = self.root / "out"
        self.worker: Worker | None = None
        self.result: dict | None = None
        self.by_id: dict = {}
        self.icons: dict[int, str] = {}
        self._icon_cache: dict[tuple[int, int], QIcon] = {}
        self._pix_cache: dict[tuple[int, int], QPixmap] = {}
        self._populating = False
        self._log_visible = False
        self._cache_payload: dict | None = None
        self._cache_stale = False
        self.kind = "lingyong"
        self.sub_filter = "all"
        self.cur_items: list[dict] = []
        self.cur_by_id: dict[int, dict] = {}
        self.kind_btns: dict[str, QPushButton] = {}
        self.sub_btns: dict[str, QPushButton] = {}
        self.screenshot_path = screenshot_path

        self.setWindowTitle(APP_TITLE)
        ico = res_path("assets/app.ico")
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))
        self._fit_screen()
        self.setMinimumSize(920, 640)
        self.setAcceptDrops(True)

        self._build_ui()
        self._load_config(start_dir)

    def _fit_screen(self):
        """默认 1120×900；小屏（如 1080p@125%）自动收缩到可用区域内。"""
        scr = QApplication.primaryScreen()
        if scr is not None:
            av = scr.availableGeometry()
            self.resize(max(940, min(1120, av.width() - 32)), max(660, min(900, av.height() - 24)))
        else:
            self.resize(1120, 880)

    # ---------------- 图标 ----------------
    def icon(self, ident, size: int = 26) -> QIcon | None:
        """取灵俑图标的 QIcon（带缓存）；没有图标返回 None。"""
        try:
            ident = int(ident)
        except (TypeError, ValueError):
            return None
        path = self.icons.get(ident)
        if not path:
            return None
        key = (ident, size)
        ic = self._icon_cache.get(key)
        if ic is None:
            pm = self.icon_pixmap(ident, size)
            if pm is None:
                return None
            ic = QIcon(pm)
            self._icon_cache[key] = ic
        return ic

    def icon_pixmap(self, ident, size: int = 26) -> QPixmap | None:
        """取灵俑图标的 QPixmap（带缓存）；没有图标返回 None。"""
        try:
            ident = int(ident)
        except (TypeError, ValueError):
            return None
        path = self.icons.get(ident)
        if not path:
            return None
        key = (ident, size)
        pm = self._pix_cache.get(key)
        if pm is None:
            raw = QPixmap(path)
            if raw.isNull():
                return None
            pm = raw.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self._pix_cache[key] = pm
        return pm

    # ---------------- UI 构建 ----------------
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(28, 20, 28, 24)
        lay.setSpacing(12)

        # 牌印小标：白瓷牌面 + 青玉牌芯（纯 QPainter 绘制，无外部资源依赖）
        mark = QLabel()
        mark.setObjectName("TitleMark")
        pm = QPixmap(52, 64)
        pm.fill(Qt.GlobalColor.transparent)
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.setPen(QColor(P["accent_line"]))
        qp.setBrush(QColor("#FFFFFF"))
        qp.drawRoundedRect(QRectF(1, 1, 50, 62), 10, 10)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(P["accent"]))
        qp.drawRoundedRect(QRectF(15, 14, 22, 22), 4, 4)
        qp.setBrush(QColor(P["accent_line"]))
        qp.drawRoundedRect(QRectF(15, 44, 22, 5), 2, 2)
        qp.end()
        mark.setPixmap(pm)
        mark.setFixedSize(22, 28)
        mark.setScaledContents(True)

        # 头部第 1 行：牌印小标 + 标题 …… 右侧版本状态小签
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title = QLabel(APP_NAME)
        self.title.setObjectName("Title")
        head.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        self.pill = QLabel(f"v{core.TOOL_VERSION} · 存档管理")
        self.pill.setObjectName("Pill")
        head.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(head)

        # 头部第 2 行：顶部横排导航（存档管理 / 数据库）+ 右侧副标题
        nav_bar = QFrame()
        nav_bar.setObjectName("NavBar")
        nav = QHBoxLayout(nav_bar)
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(24)
        self.nav_save = QPushButton("存档管理")
        self.nav_db = QPushButton("数据库")
        for b in (self.nav_save, self.nav_db):
            b.setObjectName("NavTab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_save.setChecked(True)
        self.nav_save.clicked.connect(lambda: self._switch_page(0))
        self.nav_db.clicked.connect(lambda: self._switch_page(1))
        nav.addWidget(self.nav_save)
        nav.addWidget(self.nav_db)
        self.subtitle = QLabel("我在地府打麻将 · Demonic Mahjong · 本地数据库（9 类词条 + 难度规则）与存档管理（只改存档）")
        self.subtitle.setObjectName("Subtitle")
        self.subtitle.setWordWrap(True)
        self.subtitle.setMinimumWidth(0)
        self.subtitle.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        nav.addWidget(self.subtitle, 1)
        lay.addWidget(nav_bar)
        lay.addSpacing(4)

        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # 第 0 页：存档管理（save_ui.SavePage）
        from .save_ui import SavePage
        self.save_page = SavePage(self)
        self.stack.addWidget(self.save_page)

        # 第 1 页：数据库（外层滚动，窄窗口 / 小高度不裁切）
        self.page_db = QWidget()
        self.page_db.setObjectName("PageTable")
        db_scroll = QScrollArea()
        db_scroll.setObjectName("SlotScroll")
        db_scroll.setWidgetResizable(True)
        db_scroll.setFrameShape(QFrame.Shape.NoFrame)
        db_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        db_host = QWidget()
        db_host.setObjectName("SlotHost")
        tl = QVBoxLayout(db_host)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(16)
        db_scroll.setWidget(db_host)
        outer = QVBoxLayout(self.page_db)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(db_scroll)
        self.stack.addWidget(self.page_db)
        lay = tl  # 以下全部放进「数据库」页

        # 游戏目录（无框分区，直接落在台面上）
        card_dir = QFrame()
        card_dir.setObjectName("Card")
        card_dir.setProperty("tone", "plain")
        cd = QVBoxLayout(card_dir)
        cd.setContentsMargins(0, 0, 0, 8)
        cd.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("游戏目录"), 0, Qt.AlignmentFlag.AlignVCenter)
        self.path_edit = QLineEdit()
        self.path_edit.setObjectName("PathEdit")
        self.path_edit.setFixedHeight(40)
        self.path_edit.setPlaceholderText("选择《我在地府打麻将》的安装目录，例如 D:\\Game\\Epic\\DemonicMahjong…")
        self.path_edit.setClearButtonEnabled(True)
        self.path_edit.textChanged.connect(self._on_path_changed)
        row.addWidget(self.path_edit, 1)
        self.btn_detect = QPushButton("自动检测")
        self.btn_detect.setObjectName("Ghost")
        self.btn_detect.setFixedHeight(40)
        self.btn_detect.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detect.clicked.connect(self._on_detect)
        row.addWidget(self.btn_detect, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_browse = QPushButton("浏览…")
        self.btn_browse.setObjectName("Ghost")
        self.btn_browse.setFixedHeight(40)
        self.btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_browse.clicked.connect(self._on_browse)
        row.addWidget(self.btn_browse, 0, Qt.AlignmentFlag.AlignVCenter)
        cd.addLayout(row)
        self.dir_state = QLabel("")
        self.dir_state.setObjectName("DirState")
        cd.addWidget(self.dir_state)
        lay.addWidget(card_dir)

        # 操作条（无框分区）
        act_card = QFrame()
        act_card.setObjectName("Card")
        act_card.setProperty("tone", "plain")
        av = QVBoxLayout(act_card)
        av.setContentsMargins(0, 0, 0, 4)
        av.setSpacing(8)
        arow = QHBoxLayout()
        arow.setSpacing(12)
        self.btn_generate = QPushButton("更新数据库")
        self.btn_generate.setObjectName("Primary")
        self.btn_generate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_generate.setEnabled(False)
        self.btn_generate.setToolTip("重新扫描游戏资源，更新本地数据库缓存（只在游戏版本更新后需要）")
        self.btn_generate.clicked.connect(lambda: self._on_generate())
        arow.addWidget(self.btn_generate)
        self.cache_hint = QLabel("")
        self.cache_hint.setObjectName("CacheHint")
        self.cache_hint.setWordWrap(True)
        self.cache_hint.setMinimumWidth(80)
        arow.addWidget(self.cache_hint, 1)
        self.btn_csv = QPushButton("导出 CSV")
        self.btn_csv.setObjectName("Ghost")
        self.btn_csv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_csv.setEnabled(False)
        self.btn_csv.clicked.connect(lambda: self._export("csv"))
        arow.addWidget(self.btn_csv)
        self.btn_json = QPushButton("导出 JSON")
        self.btn_json.setObjectName("Ghost")
        self.btn_json.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_json.setEnabled(False)
        self.btn_json.clicked.connect(lambda: self._export("json"))
        arow.addWidget(self.btn_json)
        self.deep_check = QCheckBox("深度扫描（数据搬家时使用）")
        self.deep_check.setToolTip("额外扫描 StreamingAssets/aa 下的资源包；通常不需要勾选，游戏大幅更新后可尝试")
        arow.addWidget(self.deep_check)
        av.addLayout(arow)

        prow = QHBoxLayout()
        prow.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setObjectName("Progress")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setFixedWidth(260)
        self.progress.setVisible(False)   # 仅在实际更新数据库时显示，避免常驻满格绿条
        prow.addWidget(self.progress)
        self.status = QLabel("就绪")
        self.status.setObjectName("Status")
        prow.addWidget(self.status, 1)
        av.addLayout(prow)
        lay.addWidget(act_card)

        # 统计读数带（4 格合并为一条面板，内部 1px 竖分隔线）
        stat_band = QFrame()
        stat_band.setObjectName("StatBand")
        sb = QHBoxLayout(stat_band)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.setSpacing(0)
        self.stat_total = self._make_stat("—", "数据库条目")
        self.stat_desc = self._make_stat("—", "含描述")
        self.stat_cats = self._make_stat("—", "类别")
        self.stat_cov = self._make_stat("—", "存档覆盖")
        for w in (self.stat_total, self.stat_desc, self.stat_cats, self.stat_cov):
            sb.addWidget(w, 1)
        self.stat_cov.setProperty("pos", "last")
        lay.addWidget(stat_band)

        # 结果表格 + 详情面板（数据库页唯一的大白卡）
        table_card = QFrame()
        table_card.setObjectName("Card")
        tv = QVBoxLayout(table_card)
        tv.setContentsMargins(20, 4, 20, 20)
        tv.setSpacing(12)

        # 类别标签栏（9 类 + 难度规则）
        kbar = QFrame()
        kbar.setObjectName("KindBar")
        kh = QHBoxLayout(kbar)
        kh.setContentsMargins(0, 0, 0, 0)
        kh.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        sec = QLabel("数据库")
        sec.setObjectName("SectionTitle")
        top.addWidget(sec)
        self.count_label = QLabel("尚未载入")
        self.count_label.setObjectName("Hint")
        self.count_label.setWordWrap(True)
        self.count_label.setMinimumWidth(80)
        top.addWidget(self.count_label, 1)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索 ID、名称或描述…")
        self.search.setToolTip("可按 ID、任一语言名称、别名、效果描述内容过滤（仅当前类别）")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self.search.setEnabled(False)
        self.search.textChanged.connect(self._apply_filter)
        top.addWidget(self.search)
        tv.addLayout(top)

        for kind, label in KIND_TABS:
            b = QPushButton(label)
            b.setObjectName("KindTab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _checked=False, k=kind: self._on_kind(k))
            self.kind_btns[kind] = b
            kh.addWidget(b)
        kh.addStretch(1)
        tv.addWidget(kbar)

        # 灵俑子类筛选（仅灵俑标签页显示）
        sbar = QWidget()
        sh = QHBoxLayout(sbar)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(8)
        slab = QLabel("灵俑子类")
        slab.setObjectName("Hint")
        sh.addWidget(slab)
        for sub in ("all",) + SUB_ORDER:
            b = QPushButton("全部" if sub == "all" else SUB_LABELS[sub])
            b.setObjectName("SubTab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _checked=False, s=sub: self._on_sub_filter(s))
            self.sub_btns[sub] = b
            sh.addWidget(b)
        sh.addStretch(1)
        self.sub_bar = sbar
        tv.addWidget(self.sub_bar)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("Table")
        self.table.setHorizontalHeaderLabels(["ID", "中文名", "分类", "效果描述"])
        self.table.setMinimumHeight(170)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(False)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.doubleClicked.connect(self._on_row_double_clicked)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(1, 200)
        self.table.setColumnWidth(2, 96)
        hh.sortIndicatorChanged.connect(self._on_sort_changed)
        self.table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        tv.addWidget(self.table, 1)

        # 详情面板：选中行的完整描述
        detail_frame = QFrame()
        detail_frame.setObjectName("Detail")
        dv = QVBoxLayout(detail_frame)
        dv.setContentsMargins(16, 12, 16, 12)
        self.detail = QTextBrowser()
        self.detail.setObjectName("DetailBody")
        self.detail.setOpenLinks(False)
        self.detail.setFixedHeight(96)   # 选中后按内容自适应（见 _show_detail）
        self.detail.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.detail.document().setDocumentMargin(0)
        dv.addWidget(self.detail)
        tv.addWidget(detail_frame)
        lay.addWidget(table_card, 1)

        # 日志（默认折叠，出错时自动展开）
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("Log")
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(72)
        self.log_view.document().setMaximumBlockCount(400)
        self.log_view.setPlaceholderText("运行日志会显示在这里")
        self.log_view.setVisible(False)
        lay.addWidget(self.log_view)

        # 底部
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.footer = QLabel(f"输出目录：{self.out_dir}")
        self.footer.setObjectName("Footer")
        self.footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        foot.addWidget(self.footer, 1)
        self.btn_log = QPushButton("运行日志")
        self.btn_log.setObjectName("Link")
        self.btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log.clicked.connect(self._toggle_log)
        foot.addWidget(self.btn_log, 0, Qt.AlignmentFlag.AlignRight)
        self.btn_open_out = QPushButton("打开输出目录")
        self.btn_open_out.setObjectName("Link")
        self.btn_open_out.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_out.clicked.connect(self._open_out_dir)
        foot.addWidget(self.btn_open_out, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(foot)

        self.stack.setCurrentIndex(0)
        self._show_placeholder()

    def _make_stat(self, value: str, caption: str) -> QFrame:
        f = QFrame()
        f.setObjectName("Stat")
        f.setFixedHeight(96)
        v = QVBoxLayout(f)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(4)
        cap = QLabel(caption)
        cap.setObjectName("StatCaption")
        val = QLabel(value)
        val.setObjectName("StatValue")
        val.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        val.setMinimumWidth(0)
        v.addWidget(cap)
        v.addWidget(val)
        f._value = val  # type: ignore[attr-defined]
        return f

    # ---------------- 页面切换 ----------------
    def _switch_page(self, idx: int):
        self.stack.setCurrentIndex(idx)
        self.nav_save.setChecked(idx == 0)
        self.nav_db.setChecked(idx == 1)
        if idx == 0:
            self.pill.setText(f"v{core.TOOL_VERSION} · 存档管理")
            self.save_page.activate()
        else:
            self.pill.setText(f"v{core.TOOL_VERSION} · 只读数据库")

    # ---------------- 配置 ----------------
    def _load_config(self, start_dir: str | None = None):
        cfg = {}
        try:
            if self.config_path.exists():
                cfg = json.loads(self.config_path.read_text("utf-8"))
        except Exception:
            cfg = {}
        gd = start_dir or cfg.get("game_dir") or ""
        if gd and Path(gd).is_dir():
            self.path_edit.setText(str(gd))
            self._validate_and_mark(quiet=True)
        else:
            self._on_detect(silent=True)
        if cfg.get("last_generated"):
            self.footer.setText(f"输出目录：{self.out_dir}    ·    上次生成：{cfg['last_generated']}")
        if cfg.get("save_db"):
            p = Path(str(cfg["save_db"]))
            if p.exists():
                self.save_page.db_path = p
        # 优先载入本地数据库缓存（out/database.json），不再每次启动都扫描游戏资源
        ok = self._try_load_cache()
        if not ok and self.screenshot_path is None and self.path_edit.text().strip():
            # 首次运行或缓存缺失：若已定位到游戏目录，稍后自动读取一次（只读）
            QTimer.singleShot(250, self._auto_generate_if_idle)
        self._switch_page(0)

    def _auto_generate_if_idle(self):
        if self.result is not None or not self.btn_generate.isEnabled():
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self._on_generate()

    # ---------------- 本地缓存 ----------------
    def _try_load_cache(self) -> bool:
        """启动时载入 out/database.json；没有或损坏返回 False。"""
        payload = db.load_cache(self.out_dir)
        if payload is None:
            return False
        self._cache_payload = payload
        res = db.cached_to_result(payload, self.out_dir)
        self._apply_result(res)
        self.progress.setValue(100)
        total = sum(res["counts"].values())
        self._set_status_ok(
            f"已从本地缓存载入 · {total} 条（{len(res['counts'])} 类） · 生成于 {res.get('generated_at') or '—'}"
        )
        self._populate(res)
        self._update_cache_hint(payload)
        if res.get("generated_at"):
            self.footer.setText(f"输出目录：{self.out_dir}    ·    上次生成：{res['generated_at']}")
        return True

    def _apply_result(self, res: dict):
        """把 result 挂到窗口上：灵俑索引、图标索引、按钮可用状态。"""
        self.result = res
        self.by_id = {int(it["id"]): it for it in (res.get("kinds") or {}).get("lingyong", {}).get("items", [])}
        self.icons = icons.load_index(self.out_dir)
        self._icon_cache.clear()
        self._pix_cache.clear()
        self.btn_generate.setText("更新数据库")
        self.progress.setVisible(False)
        self.btn_csv.setEnabled(True)
        self.btn_json.setEnabled(True)
        self.search.setEnabled(True)
        for w in (self.btn_csv, self.btn_json, self.search):
            w.style().unpolish(w)
            w.style().polish(w)
            w.update()

    def _update_cache_hint(self, payload: dict | None = None):
        """更新按钮旁的常驻提示；payload 不为空时顺带检测游戏数据文件是否比缓存新。"""
        res = self.result
        if not res:
            self.cache_hint.setText("")
            return
        ts = str(res.get("generated_at") or "")
        short_ts = ts[5:16] if len(ts) >= 16 else ts
        n = sum((res.get("counts") or {}).values())
        k = len(res.get("counts") or {})
        stale, why = False, ""
        gd = self.path_edit.text().strip().strip('"')
        if payload is not None and gd:
            try:
                core.validate_game_dir(Path(gd))
                stale, why = core.cache_stale(payload, Path(gd))
            except Exception:  # noqa: BLE001
                stale, why = False, ""
        self._cache_stale = stale
        if stale:
            text = f"检测到游戏数据文件有变化（{why}），本地数据库可能过期 · 建议点「更新数据库」"
        else:
            text = f"已载入本地数据库 · {n} 条 / {k} 类 · 生成于 {short_ts} · 游戏版本更新后请点「更新数据库」"
        self.cache_hint.setObjectName("CacheHintStale" if stale else "CacheHint")
        self.cache_hint.setText(text)
        self.cache_hint.setToolTip(text)
        self.cache_hint.style().unpolish(self.cache_hint)
        self.cache_hint.style().polish(self.cache_hint)
        self.cache_hint.update()

    def _save_config(self, **kw):
        cfg = {}
        try:
            if self.config_path.exists():
                cfg = json.loads(self.config_path.read_text("utf-8"))
        except Exception:
            cfg = {}
        cfg.update({k: v for k, v in kw.items() if v is not None})
        try:
            self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
        except Exception:
            pass

    # ---------------- 目录相关 ----------------
    def _on_path_changed(self, text: str):
        self._validate_and_mark(quiet=True)

    def _validate_and_mark(self, quiet: bool = False) -> bool:
        raw = self.path_edit.text().strip().strip('"')
        ok = False
        err = ""
        if raw:
            try:
                core.validate_game_dir(Path(raw))
                ok = True
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
                if not quiet:
                    dialogs.warn(self, "游戏目录无效", err)
        if ok:
            self.dir_state.setObjectName("DirState")
            self.dir_state.setText("● 已定位到游戏数据（只读读取，不会修改任何游戏文件）")
            self.dir_state.setToolTip("")
            self.btn_generate.setEnabled(True)
            if self._cache_payload is not None:
                self._update_cache_hint(self._cache_payload)
        else:
            self.dir_state.setObjectName("DirStateBad")
            if raw:
                short = err if len(err) <= 76 else err[:74] + "…"
                self.dir_state.setText("● " + short)
                self.dir_state.setToolTip(err)
            else:
                self.dir_state.setText("● 尚未定位到游戏，请点「自动检测」或手动选择安装目录")
                self.dir_state.setToolTip("")
            self.btn_generate.setEnabled(False)
        self.dir_state.style().unpolish(self.dir_state)
        self.dir_state.style().polish(self.dir_state)
        return ok

    def _on_detect(self, silent: bool = False):
        extra = None
        raw = self.path_edit.text().strip()
        if raw:
            extra = [raw]
        path, how = gamedir.detect_game_dir(extra)
        if path:
            self.path_edit.setText(str(path))
            self._validate_and_mark(quiet=True)
            self._log(f"已通过「{how}」定位游戏目录：{path}")
            self._save_config(game_dir=str(path))
        elif not silent:
            dialogs.info(self, "未找到游戏", "没有自动找到游戏安装目录。\n请点击「浏览…」手动选择包含 Demonic Mahjong.exe 的文件夹。")

    def _on_browse(self):
        start = self.path_edit.text().strip() or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "选择《我在地府打麻将》安装目录", start)
        if d:
            self.path_edit.setText(d)
            if self._validate_and_mark(quiet=False):
                self._save_config(game_dir=d)

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            p = urls[0].toLocalFile()
            if Path(p).is_dir():
                self.path_edit.setText(p)

    # ---------------- 日志 ----------------
    def _log(self, msg: str):
        self.log_view.appendPlainText(msg)

    def _toggle_log(self):
        self._set_log_visible(not self._log_visible)

    def _set_log_visible(self, visible: bool):
        self._log_visible = visible
        self.log_view.setVisible(visible)
        self.btn_log.setText("收起日志" if visible else "运行日志")

    # ---------------- 更新数据库流程 ----------------
    def _on_generate(self, force: bool = False):
        if self.worker and self.worker.isRunning():
            return
        gd = Path(self.path_edit.text().strip().strip('"'))
        try:
            core.validate_game_dir(gd)
        except Exception as exc:  # noqa: BLE001
            dialogs.warn(self, "游戏目录无效", str(exc))
            return
        self._save_config(game_dir=str(gd))
        self.log_view.clear()
        self.search.clear()
        self.btn_generate.setEnabled(False)
        self.btn_generate.setText("读取中…")
        self.btn_csv.setEnabled(False)
        self.btn_json.setEnabled(False)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status.setObjectName("Status")
        self.status.setText("正在读取游戏数据并更新数据库 …" + ("（强制覆盖）" if force else ""))
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

        self.worker = Worker(gd, self.out_dir, deep=self.deep_check.isChecked(), force=force, with_icons=True)
        self.worker.log.connect(self._log)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.regressed.connect(self._on_regressed)
        self.worker.start()

    def _on_progress(self, value: int, text: str):
        self.progress.setValue(value)
        if text:
            self.status.setText(text)

    def _on_done(self, result: dict):
        self._apply_result(result)
        self.btn_generate.setEnabled(True)
        self.progress.setValue(100)
        total = sum(result["counts"].values())
        self._set_status_ok(
            f"数据库已更新 · {total} 条（{len(result['counts'])} 类） · 用时 {result['elapsed']} 秒"
        )
        self._populate(result)
        ts = result["generated_at"]
        self.footer.setText(f"输出目录：{self.out_dir}    ·    上次生成：{ts}")
        self._save_config(last_generated=ts)
        self._cache_payload = db.load_cache(self.out_dir)
        self._update_cache_hint(None)
        try:
            self.save_page.on_database_updated()
        except Exception:  # noqa: BLE001
            pass

    def _on_regressed(self, exc):
        """新读取结果比本地缓存骤降：由用户决定是否强制覆盖。"""
        self.progress.setVisible(False)
        self.btn_generate.setEnabled(True)
        self.btn_generate.setText("更新数据库")
        self.status.setObjectName("StatusError")
        self.status.setText("读取结果异常：条目骤降，已中止写入")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self._log(f"[数据库护栏] {exc}")
        self._set_log_visible(True)
        ok = dialogs.ask(
            self, "数据库条目骤降",
            "读取结果与本地缓存相比少了很多，已中止写入，旧缓存保持完好。\n\n" + str(exc),
            yes_label="强制覆盖本地缓存", no_label="保留旧缓存",
            tone="warning", danger_ok=True,
        )
        if ok:
            self._on_generate(force=True)
        else:
            self._set_status_ok("已保留旧数据库缓存；可确认游戏更新内容后重试")

    def _on_failed(self, message: str):
        self.progress.setVisible(False)
        self.btn_generate.setEnabled(True)
        self.btn_generate.setText("更新数据库" if self.result else "更新数据库")
        self.status.setObjectName("StatusError")
        self.status.setText("更新失败")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self._log(f"[失败] {message}")
        self._set_log_visible(True)
        dialogs.error(self, "更新数据库失败", message)

    def _set_status_ok(self, text: str):
        self.status.setObjectName("Status")
        self.status.setText(text)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    # ---------------- 填充表格 ----------------
    def _populate(self, result: dict):
        kinds = result.get("kinds") or {}
        counts = result.get("counts") or {}
        total = sum(counts.values())
        described = sum(1 for v in kinds.values() for it in v.get("items", []) if it.get("has_desc"))
        self.stat_total._value.setText(str(total))  # type: ignore[attr-defined]
        self.stat_desc._value.setText(f"{described}/{total}")  # type: ignore[attr-defined]
        self.stat_cats._value.setText(f"{len(counts)} 类")  # type: ignore[attr-defined]
        cov = result.get("coverage")
        if cov:
            m = sum(g["matched"] for g in cov["groups"])
            t = sum(g["count"] for g in cov["groups"])
            self.stat_cov._value.setText(f"{m}/{t}")  # type: ignore[attr-defined]
            self.stat_cov.setToolTip("存档里各灵俑列表的 ID 能在数据库中找到名称的数量")
        else:
            self.stat_cov._value.setText("—")  # type: ignore[attr-defined]
            self.stat_cov.setToolTip("未读取到存档或数据库为空")
        if self.kind not in counts and self.kind != "difficulty":
            self.kind = "lingyong"
            self.sub_filter = "all"
        self._update_kind_labels()
        self._sync_tabs()
        self._populate_kind(self.kind)

    def _update_kind_labels(self):
        result = self.result or {}
        counts = result.get("counts") or {}
        for kind, label in KIND_TABS:
            if kind == "difficulty":
                n = len(result.get("difficulty_rules") or {})
            else:
                n = int(counts.get(kind) or 0)
            self.kind_btns[kind].setText(f"{label} {n}" if n else label)
        ly_items = ((result.get("kinds") or {}).get("lingyong") or {}).get("items") or []
        sub_counts: dict[str, int] = {}
        for it in ly_items:
            c = it.get("category", "other")
            sub_counts[c] = sub_counts.get(c, 0) + 1
        for sub, b in self.sub_btns.items():
            if sub == "all":
                b.setText(f"全部 {len(ly_items)}" if ly_items else "全部")
            else:
                n = sub_counts.get(sub, 0)
                b.setText(f"{SUB_LABELS[sub]} {n}" if n else SUB_LABELS[sub])

    def _sync_tabs(self):
        for k, b in self.kind_btns.items():
            b.setChecked(k == self.kind)
            b.style().unpolish(b)
            b.style().polish(b)
        self.sub_bar.setVisible(self.kind == "lingyong")
        if self.kind == "lingyong":
            for k, b in self.sub_btns.items():
                b.setChecked(k == self.sub_filter)
                b.style().unpolish(b)
                b.style().polish(b)

    def _on_kind(self, kind: str):
        self.kind = kind
        self.sub_filter = "all"
        self._sync_tabs()
        self._populate_kind(kind)

    def _on_sub_filter(self, sub: str):
        self.sub_filter = sub
        self.kind = "lingyong"
        self._sync_tabs()
        self._populate_kind("lingyong")

    def _populate_kind(self, kind: str):
        if not self.result:
            return
        self.sub_bar.setVisible(kind == "lingyong")
        self._populating = True
        self.table.setSortingEnabled(False)
        self.table.clearContents()
        try:
            if kind == "difficulty":
                self._fill_diff_table()
            else:
                self._fill_kind_table(kind)
        finally:
            self._populating = False
        self._apply_filter(self.search.text())
        QTimer.singleShot(0, self._after_populate)

    def _fill_kind_table(self, kind: str):
        items = ((self.result.get("kinds") or {}).get(kind) or {}).get("items") or []
        is_ly = kind == "lingyong"
        if is_ly and self.sub_filter != "all":
            items = [it for it in items if it.get("category") == self.sub_filter]
        self.cur_items = items
        self.cur_by_id = {int(it["id"]): it for it in items}

        self.table.setColumnHidden(3, False)
        self.table.setHorizontalHeaderLabels(
            ["ID", "中文名", "分类", "效果描述"] if is_ly else ["ID", "中文名", "英文名", "描述"]
        )
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(1, 200 if is_ly else 176)
        self.table.setColumnWidth(2, 96 if is_ly else 176)
        self.table.setRowCount(len(items))
        bold = QFont(self.font())
        bold.setBold(True)
        grey = QColor(P["faint"])
        for r, it in enumerate(items):
            color, _bg = _cat_style(it)
            label = _cat_label(it)
            aliases = it.get("aliases") or []
            hay = " ".join(str(x) for x in (
                it.get("id", ""), it.get("name_cn", ""), it.get("name_en", ""), it.get("name_tw", ""),
                it.get("name_ja", ""), it.get("name_ko", ""), label, it.get("kind_label", ""),
                " ".join(aliases), it.get("desc_cn", ""), it.get("desc_en", ""),
            )).lower()
            id_item = QTableWidgetItem()
            id_item.setData(Qt.ItemDataRole.DisplayRole, int(it["id"]))
            id_item.setData(Qt.ItemDataRole.UserRole, int(it["id"]))
            id_item.setData(SEARCH_ROLE, hay)
            id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cn = QTableWidgetItem(it.get("name_cn", ""))
            cn.setFont(bold)
            if is_ly:
                ic = self.icon(int(it["id"]), 26)
                if ic is not None:
                    cn.setIcon(ic)
                cat_item = QTableWidgetItem(label)
                cat_item.setForeground(QColor(color))
                col2 = cat_item
                desc_text = it.get("desc_cn") or ""
                desc = QTableWidgetItem(desc_text if desc_text else "—")
                if not desc_text:
                    desc.setForeground(grey)
                desc.setToolTip(desc_text or "官方词条中没有该灵俑的效果描述")
            else:
                en_item = QTableWidgetItem(it.get("name_en") or "—")
                en_item.setForeground(QColor(P["muted"]))
                col2 = en_item
                desc_text = it.get("desc_cn") or it.get("desc_en") or ""
                desc = QTableWidgetItem(desc_text if desc_text else "—")
                if not desc_text:
                    desc.setForeground(grey)
                desc.setToolTip(desc_text or f"官方词条中没有该{it.get('kind_label', '条目')}的描述")
            tip = (
                f"{it.get('name_cn', '')}  {it.get('name_en', '')}\n{it.get('desc_cn') or '（无描述）'}\n"
                f"{it.get('key', '')}\n来源：{it.get('source', '')}"
            )
            if is_ly and it.get("variants", 1) > 1:
                tip += f"\n变体：{it['variants']} 个，等级 {it.get('level') or '—'}"
            if aliases:
                tip += "\n别名：" + "、".join(aliases)
            for w in (id_item, cn, col2, desc):
                w.setToolTip(tip)
            self.table.setItem(r, 0, id_item)
            self.table.setItem(r, 1, cn)
            self.table.setItem(r, 2, col2)
            self.table.setItem(r, 3, desc)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.count_label.setText(f"共 {len(items)} 条 · 点选任意行查看完整效果 · 双击复制 ID")

    def _fill_diff_table(self):
        rules = self.result.get("difficulty_rules") or {}
        items: list[dict] = []
        for lvl, v in sorted(rules.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
            if not str(lvl).isdigit():
                continue
            items.append({
                "id": int(lvl), "kind": "difficulty", "kind_label": "难度规则",
                "reward": v.get("reward", ""), "punishment": v.get("punishment", ""),
                "reward_en": v.get("reward_en", ""), "punishment_en": v.get("punishment_en", ""),
            })
        self.cur_items = items
        self.cur_by_id = {it["id"]: it for it in items}
        self.table.setColumnHidden(3, True)
        self.table.setHorizontalHeaderLabels(["难度", "奖励 / 增益说明", "惩罚 / 限制说明", ""])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 96)
        self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            hay = f"难度 {it['id']} level {it['id']} {it['reward']} {it['punishment']} {it['reward_en']} {it['punishment_en']}".lower()
            a = QTableWidgetItem(f"难度 {it['id']}")
            a.setData(Qt.ItemDataRole.UserRole, it["id"])
            a.setData(SEARCH_ROLE, hay)
            a.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            rw = QTableWidgetItem(it["reward"] or "—")
            rw.setToolTip(it["reward"] or "官方词条中没有该难度的奖励说明")
            pu = QTableWidgetItem(it["punishment"] or "—")
            pu.setToolTip(it["punishment"] or "官方词条中没有该难度的惩罚说明")
            blank = QTableWidgetItem("")
            for c, w in enumerate((a, rw, pu, blank)):
                self.table.setItem(r, c, w)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        last = max((it["id"] for it in items), default=0)
        self.count_label.setText(
            f"共 {len(items)} 个难度（Level 0–{last}） · 只读展示 · 点选查看中英文对照" if items
            else "没有难度规则数据 · 请先更新数据库"
        )

    def _after_populate(self):
        self._apply_filter(self.search.text())
        if self.table.rowCount() > 0:
            self.table.selectRow(0)
            self.table.scrollToTop()
            self._on_selection_changed()
        else:
            self._show_placeholder()

    # ---------------- 过滤 / 排序 ----------------
    def _on_sort_changed(self, *_args):
        self._apply_filter(self.search.text())

    def _apply_filter(self, text: str):
        q = (text or "").strip().lower()
        rows = self.table.rowCount()
        shown = 0
        for r in range(rows):
            item = self.table.item(r, 0)
            hay = (item.data(SEARCH_ROLE) or "") if item else ""
            match = (not q) or (q in hay)
            self.table.setRowHidden(r, not match)
            if match:
                shown += 1
        if rows and self.kind != "difficulty":
            self.count_label.setText(f"显示 {shown} / 共 {rows} 条 · 点选任意行查看完整效果 · 双击复制 ID")

    # ---------------- 详情面板 ----------------
    def _show_placeholder(self):
        if self.result:
            txt = "点选上方任意一行，这里会显示该条目的完整名称、多语言名称与描述（灵俑还会列出全部等级变体）。"
        else:
            txt = "读取数据库（或载入本地缓存）后，点选上方任意一行，这里会显示该条目的完整信息。"
        self.detail.setHtml(
            '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\'; font-size:12px; color:' + P["faint"] + ';">'
            f"{txt}</div>"
        )

    def _on_selection_changed(self):
        if self._populating:
            return
        sm = self.table.selectionModel()
        rows = sm.selectedRows() if sm is not None else []
        if not rows:
            self._show_placeholder()
            return
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return
        ident = item.data(Qt.ItemDataRole.UserRole)
        it = self.cur_by_id.get(ident)
        if it is not None:
            self._show_detail(it)

    def _show_detail(self, it: dict):
        self.detail.setHtml(self._detail_html(it))
        # 按内容自适应高度：单变体约 100px，多变体展开到最多 186px，超出再滚动
        doc = self.detail.document()
        doc.setTextWidth(max(220, self.detail.viewport().width()))
        h = doc.size().height()
        self.detail.setFixedHeight(int(min(max(h + 6, 96), 186)))
        self.detail.verticalScrollBar().setValue(0)

    def _detail_html(self, it: dict) -> str:
        if it.get("kind") == "difficulty":
            return self._diff_detail_html(it)
        esc = html.escape
        is_ly = it.get("kind") == "lingyong"
        color, bg = _cat_style(it)
        label = _cat_label(it)
        kind_label = it.get("kind_label") or ""
        aliases = it.get("aliases") or []

        meta_bits = [f"ID {it['id']}"]
        if it.get("name_en"):
            meta_bits.append(esc(it["name_en"]))
        if it.get("name_tw") and it.get("name_tw") != it.get("name_cn"):
            meta_bits.append(f"{esc(it['name_tw'])}(繁)")
        if it.get("name_ja"):
            meta_bits.append(esc(it["name_ja"]))
        if it.get("name_ko"):
            meta_bits.append(esc(it["name_ko"]))
        if is_ly and it.get("level"):
            meta_bits.append(f"等级 {it['level']}")
        if is_ly and it.get("variants", 1) > 1:
            meta_bits.append(f"{it['variants']} 个变体")
        if aliases:
            meta_bits.append("别名 " + esc("、".join(aliases)))
        meta = " · ".join(meta_bits)

        desc_title = "效果描述" if is_ly else "描述"
        p = []
        p.append(
            '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\';">'
            f'<div style="margin:0 0 1px 0;"><span style="font-size:15px; font-weight:600; color:{C_TEXT};">{esc(it.get("name_cn", ""))}</span>'
            f'&nbsp;&nbsp;<span style="font-size:12px; font-weight:600; color:{color}; background-color:{bg};">&nbsp;{esc(label)}&nbsp;</span></div>'
            f'<div style="font-size:12px; color:{C_MUTED}; margin:0 0 5px 0;">{meta}</div>'
        )
        p.append(f'<div style="font-size:12px; font-weight:600; color:{C_ACCENT}; margin:0 0 1px 0;">{desc_title}</div>')
        if it.get("desc_cn"):
            p.append(f'<div style="font-size:14px; color:{C_TEXT}; margin:0 0 2px 0;">{esc(it["desc_cn"])}</div>')
        else:
            msg = ("官方词条里没有这条灵俑的效果描述（该 ID 只找到名称）。" if is_ly
                   else f"官方词条中没有这条{kind_label or '条目'}的描述。")
            p.append(f'<div style="font-size:14px; color:{C_FAINT}; margin:0 0 2px 0;">{esc(msg)}</div>')

        vl = it.get("variant_list") or []
        if is_ly and len(vl) > 1:
            p.append(f'<div style="font-size:12px; font-weight:600; color:{C_ACCENT}; margin:6px 0 1px 0;">该 ID 的全部变体（{len(vl)} 个）</div>')
            for v in vl:
                lvl = f"lv.{v['level']}" if v.get("level") else "变体"
                extra = f" · {esc(v['name_cn'])}" if v.get("name_cn") and v["name_cn"] != it.get("name_cn") else ""
                mark = f' <span style="color:{C_ACCENT};">◀ 本行主记录</span>' if v.get("is_primary") else ""
                txt = esc(v.get("desc_cn") or "（无描述）")
                p.append(
                    f'<div style="font-size:12px; color:{C_MUTED}; margin:0 0 1px 0;"><b>{lvl}</b>{extra}：{txt}{mark}</div>'
                )

        if it.get("desc_cn") and it.get("desc_en"):
            p.append(f'<div style="font-size:12px; color:{C_MUTED}; margin:4px 0 1px 0;">{esc(it["desc_en"])}</div>')
        p.append("</div>")
        return "".join(p)

    def _diff_detail_html(self, it: dict) -> str:
        esc = html.escape
        p = [
            '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\';">'
            f'<div style="margin:0 0 1px 0;"><span style="font-size:15px; font-weight:600; color:{C_TEXT};">难度 {it["id"]}</span>'
            f'&nbsp;&nbsp;<span style="font-size:12px; font-weight:600; color:{C_ACCENT}; background-color:{C_ACCENT_SOFT};">&nbsp;难度规则&nbsp;</span></div>'
            f'<div style="font-size:12px; color:{C_MUTED}; margin:0 0 5px 0;">只读 · 来源：游戏本地化词条 Difficulty/Level{it["id"]}</div>'
        ]
        for title, cn, en in (("奖励 / 增益说明", it.get("reward", ""), it.get("reward_en", "")),
                              ("惩罚 / 限制说明", it.get("punishment", ""), it.get("punishment_en", ""))):
            p.append(f'<div style="font-size:12px; font-weight:600; color:{C_ACCENT}; margin:4px 0 1px 0;">{title}</div>')
            if cn:
                p.append(f'<div style="font-size:14px; color:{C_TEXT}; margin:0 0 2px 0;">{esc(cn)}</div>')
            else:
                p.append(f'<div style="font-size:14px; color:{C_FAINT}; margin:0 0 2px 0;">（官方词条无此说明）</div>')
            if en:
                p.append(f'<div style="font-size:12px; color:{C_MUTED}; margin:0 0 2px 0;">{esc(en)}</div>')
        p.append("</div>")
        return "".join(p)

    def _select_id(self, ident: int) -> bool:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == ident:
                self.table.selectRow(r)
                self.table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
                self._on_selection_changed()
                return True
        return False

    def _on_row_double_clicked(self, index):
        item = self.table.item(index.row(), 0)
        if not item:
            return
        ident = str(item.text())
        copied = ident
        if self.kind != "difficulty":
            copied = str(item.data(Qt.ItemDataRole.UserRole))
            name = self.table.item(index.row(), 1).text() if self.table.item(index.row(), 1) else ""
            QApplication.clipboard().setText(copied)
            self._set_status_ok(f"已复制 ID：{copied} {name}")
        else:
            QApplication.clipboard().setText(ident)
            self._set_status_ok(f"已复制：{ident}")

    # ---------------- 导出 ----------------
    def _export(self, kind: str):
        if not self.result:
            return
        src = Path(self.result["files"][kind])
        default_name = src.name
        flt = "CSV 表格 (*.csv)" if kind == "csv" else "JSON 文件 (*.json)"
        dst, _ = QFileDialog.getSaveFileName(self, f"导出 {kind.upper()}", str(Path.home() / "Desktop" / default_name), flt)
        if not dst:
            return
        try:
            shutil.copyfile(src, dst)
            self._set_status_ok(f"已导出：{dst}")
        except Exception as exc:  # noqa: BLE001
            dialogs.warn(self, "导出失败", str(exc))

    def _open_out_dir(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.out_dir)))

    # ---------------- 截图（开发自检用） ----------------
    def run_generate_sync(self):
        gd = Path(self.path_edit.text().strip().strip('"'))
        res = db.generate(gd, self.out_dir, log=self._log, progress=self._on_progress)
        self._on_done(res)
        return res


def run_gui(start_dir: str | None = None, screenshot_path: str | None = None, screenshot_page: str = "save") -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    ico = res_path("assets/app.ico")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    win = MainWindow(start_dir=start_dir, screenshot_path=screenshot_path)
    win.show()

    if screenshot_path:
        def snap():
            try:
                win.run_generate_sync()
            except Exception as exc:  # noqa: BLE001
                print("screenshot generate failed:", exc)
                app.quit()
                return
            # 等 _after_populate 的 0ms 定时器跑完，再选中演示行，最后截图
            QTimer.singleShot(150, pick)

        def pick():
            page = (screenshot_page or "save").strip().lower()
            if page in ("save", "存档管理", "存档"):
                win._switch_page(0)
            elif page in ("diff", "difficulty", "难度规则"):
                win._switch_page(1)
                win._on_kind("difficulty")
            elif page in win.kind_btns:
                win._switch_page(1)
                win._on_kind(page)
            else:
                win._switch_page(1)
                win._select_id(112)
            QTimer.singleShot(500, grab)

        def grab():
            if (screenshot_page or "").strip().lower() in ("save", "存档管理", "存档"):
                win.save_page.page_scroll.verticalScrollBar().setValue(0)
                app.processEvents()
            pm = win.grab()
            pm.save(screenshot_path)
            app.quit()
        QTimer.singleShot(400, snap)
    return app.exec()
