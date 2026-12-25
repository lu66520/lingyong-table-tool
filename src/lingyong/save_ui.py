# -*- coding: utf-8 -*-
"""存档管理页：存档概览（当前角色 / 当前对局 / 难度规则 / 存档时间）/ 基础数值 /
局外成长数值（默认锁定）/ 更多设置 / 可视化灵俑栏。"""
from __future__ import annotations

import datetime
import html
import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QPointF, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QTextLayout, QTextOption, QCursor, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QScrollArea,
    QGridLayout, QSizePolicy, QDialog, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QTextBrowser, QMenu, QFileDialog, QCheckBox,
)

from . import save, core, roles, db, dialogs
from .theme import PALETTE as P

SEARCH_ROLE = int(Qt.ItemDataRole.UserRole) + 1
C_TEXT, C_MUTED, C_FAINT, C_WARN = P["text"], P["muted"], P["faint"], P["warn"]
C_ACCENT, C_ACCENT_SOFT, C_ROW_LINE = P["accent"], P["accent_soft"], P["row_line"]

# 存档概览只保留三块只读信息（战绩 / 图鉴与收集 / 最高纪录 不再显示）
OVERVIEW_TILES = (
    ("character", "当前角色"),
    ("run", "当前对局"),
    ("saved", "存档时间"),
)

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


def _field_color(spec) -> str:
    """数值字段圆点/高亮色：按分组映射为单一强调色与中性灰阶（不改 save.FIELDS）。"""
    return {"meta": C_MUTED, "advanced": C_FAINT}.get(spec.group, C_ACCENT)





# --------------------------------------------------------------------------
# 小组件
# --------------------------------------------------------------------------
class MultiLineLabel(QWidget):
    """按固定行数绘制、末行自动省略号的多行文本（用于灵俑卡片的效果摘要）。"""

    def __init__(self, text: str = "", lines: int = 2, color: str = C_MUTED, pt: int = 9, parent=None):
        super().__init__(parent)
        self._text = text or ""
        self._lines = max(1, lines)
        self._color = QColor(color)
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(max(12, round(pt * 4 / 3)))
        self.setFont(f)
        self.setFixedHeight(self.fontMetrics().lineSpacing() * self._lines + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(self._text)

    def setText(self, text: str):
        self._text = text or ""
        self.setToolTip(self._text)
        self.update()

    def paintEvent(self, event):  # noqa: N802
        if not self._text:
            return
        p = QPainter(self)
        p.setPen(self._color)
        p.setFont(self.font())
        fm = self.fontMetrics()
        lh = fm.lineSpacing()
        width = max(10, self.width())
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

        def build(last_w: float):
            tl = QTextLayout(self._text, self.font())
            tl.setTextOption(opt)
            tl.beginLayout()
            lines = []
            while True:
                ln = tl.createLine()
                if not ln.isValid():
                    break
                ln.setLineWidth(last_w if len(lines) == self._lines - 1 else width)
                lines.append(ln)
                if len(lines) >= self._lines:
                    break
            tl.endLayout()
            return tl, lines

        tl, lines = build(width)
        truncated = bool(lines) and (lines[-1].textStart() + lines[-1].textLength() < len(self._text))
        if truncated:
            ew = fm.horizontalAdvance("…")
            tl, lines = build(max(10, width - ew))
        y = 0.0
        for ln in lines:
            ln.draw(p, QPointF(0, y))
            y += lh
        if truncated and lines:
            p.drawText(QPointF(lines[-1].naturalTextWidth() + 1, fm.ascent() + lh * (len(lines) - 1)), "…")
        p.end()


class DiffRulesLabel(QLabel):
    """只读难度规则文本：点击在 1 行摘要与全部规则之间切换。"""

    toggled = Signal()

    def mouseReleaseEvent(self, event):  # noqa: N802
        super().mouseReleaseEvent(event)
        self.toggled.emit()


class SlotCard(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(180)   # 含图标（44px）与两行效果摘要，留足呼吸感
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def _item_html(it: dict) -> str:
    esc = html.escape
    cat = it.get("category", "base")
    bits = [f"ID {it['id']}", esc(it.get("name_en", ""))]
    if it.get("name_tw") and it["name_tw"] != it["name_cn"]:
        bits.append(f"{esc(it['name_tw'])}（繁）")
    meta = " · ".join(b for b in bits if b and b != " · ")
    desc = it.get("desc_cn") or ""
    out = [
        '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\';">',
        f'<div><span style="font-size:15px; font-weight:600; color:{C_TEXT};">{esc(it.get("name_cn", ""))}</span>'
        f'&nbsp;&nbsp;<span style="font-size:12px; font-weight:600; color:{CAT_COLORS.get(cat, C_FAINT)};'
        f' background-color:{CAT_BG.get(cat, C_ROW_LINE)};">&nbsp;{esc(it.get("category_label", ""))}&nbsp;</span></div>',
        f'<div style="font-size:12px; color:{C_MUTED}; margin:1px 0 5px 0;">{meta}</div>',
        f'<div style="font-size:12px; font-weight:600; color:{C_ACCENT}; margin:0 0 1px 0;">效果描述</div>',
    ]
    if desc:
        out.append(f'<div style="font-size:14px; color:{C_TEXT};">{esc(desc)}</div>')
    else:
        out.append(f'<div style="font-size:14px; color:{C_FAINT};">官方词条里没有这条灵俑的效果描述。</div>')
    if it.get("desc_en"):
        out.append(f'<div style="font-size:12px; color:{C_MUTED}; margin-top:4px;">{esc(it["desc_en"])}</div>')
    out.append("</div>")
    return "".join(out)


# --------------------------------------------------------------------------
# 灵俑选择窗口（添加 / 替换共用）
# --------------------------------------------------------------------------
class LingYongPicker(QDialog):
    def __init__(self, parent, items: list[dict], owned_map: dict[int, int], mode: str = "add",
                 old_item: dict | None = None, icons=None):
        super().__init__(parent)
        self.setObjectName("Picker")
        self.mode = mode
        self.old_item = old_item
        self.items = items
        self.owned_map = owned_map or {}
        self.icons = icons          # callable(ident, size) -> QIcon | None，可为 None
        self.choice: dict | None = None
        self.setWindowTitle("选择要添加的灵俑" if mode == "add" else "选择要替换成的灵俑")
        self.resize(800, 660)
        self.setMinimumSize(700, 540)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)

        title = QLabel("添加灵俑" if mode == "add" else "替换灵俑")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)
        if mode == "add":
            sub_text = "从基础段灵俑里挑选一只加入空位；名字与效果同时显示。已拥有的灵俑会置灰标注，不能重复添加。"
        else:
            nm = f"{old_item['id']} {old_item.get('name_cn', '')}" if old_item else "该灵俑"
            sub_text = f"把「{nm}」替换为下面选中的灵俑。新灵俑不含任何成长记录，被替换灵俑的成长记录也会一并清除。"
        sub = QLabel(sub_text)
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索 ID、名字或效果描述，例如：番数、底分、貔貅…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        row.addWidget(self.search, 1)
        self.chk_hide_owned = QCheckBox("隐藏已拥有")
        self.chk_hide_owned.toggled.connect(self._filter)
        row.addWidget(self.chk_hide_owned)
        self.count = QLabel("")
        self.count.setObjectName("Hint")
        row.addWidget(self.count)
        lay.addLayout(row)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("Table")
        self.table.setHorizontalHeaderLabels(["ID", "名称", "分类", "效果描述", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(False)
        self.table.itemSelectionChanged.connect(self._on_sel)
        self.table.cellDoubleClicked.connect(self._on_dbl)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 64)
        self.table.setColumnWidth(1, 156)
        self.table.setColumnWidth(2, 82)
        self.table.setColumnWidth(4, 132)
        lay.addWidget(self.table, 1)

        df = QFrame()
        df.setObjectName("Detail")
        dv = QVBoxLayout(df)
        dv.setContentsMargins(12, 8, 8, 8)
        self.detail = QTextBrowser()
        self.detail.setObjectName("DetailBody")
        self.detail.setFixedHeight(104)
        self.detail.setOpenLinks(False)
        self.detail.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.detail.document().setDocumentMargin(0)
        dv.addWidget(self.detail)
        lay.addWidget(df)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_ok = QPushButton("添加" if mode == "add" else "替换为")
        self.btn_ok.setObjectName("Primary")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self.accept)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

        self._populate()
        if not items:
            self.detail.setHtml(
                '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\'; font-size:12px; color:' + C_FAINT + ';">'
                "还没有数据库数据，请先到「数据库」页点「更新数据库」，再回来选择灵俑。</div>"
            )
            self.count.setText("共 0 条")

    def _populate(self):
        bold = QFont(self.font())
        bold.setBold(True)
        grey = QColor(C_FAINT)
        self.table.setRowCount(len(self.items))
        for r, it in enumerate(self.items):
            owned_slot = self.owned_map.get(it["id"])
            hay = " ".join(str(x) for x in (
                it["id"], it["name_cn"], it["name_en"], it.get("category_label", ""),
                it.get("desc_cn", ""), it.get("desc_en", ""),
            )).lower()
            id_item = QTableWidgetItem()
            id_item.setData(Qt.ItemDataRole.DisplayRole, int(it["id"]))
            id_item.setData(Qt.ItemDataRole.UserRole, int(it["id"]))
            id_item.setData(SEARCH_ROLE, hay)
            id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            name_item = QTableWidgetItem(it["name_cn"])
            name_item.setFont(bold)
            if self.icons is not None:
                ic = self.icons(it["id"], 24)
                if ic is not None:
                    name_item.setIcon(ic)
            cat_item = QTableWidgetItem(it.get("category_label", "灵俑"))
            cat_item.setForeground(QColor(CAT_COLORS.get(it.get("category", "base"), C_ACCENT)))
            desc = it.get("desc_cn") or "（无描述）"
            desc_item = QTableWidgetItem(desc)
            desc_item.setToolTip(it.get("desc_cn") or "官方词条没有该灵俑的效果描述")
            if owned_slot:
                st = QTableWidgetItem(f"已拥有 · 槽位 {owned_slot}")
                st.setForeground(QColor(C_WARN))
                for w in (id_item, name_item, cat_item, desc_item, st):
                    w.setForeground(grey if w is not st else QColor(C_WARN))
                    w.setFlags(w.flags() & ~Qt.ItemFlag.ItemIsSelectable & ~Qt.ItemFlag.ItemIsEnabled)
            else:
                st = QTableWidgetItem("可添加")
                st.setForeground(QColor(C_ACCENT))
            for c, w in enumerate((id_item, name_item, cat_item, desc_item, st)):
                self.table.setItem(r, c, w)
        self._filter()

    def _filter(self, *_args):
        q = self.search.text().strip().lower()
        hide_owned = self.chk_hide_owned.isChecked()
        shown = avail = 0
        cur_row = self.table.currentRow()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is None:
                continue
            ident = item.data(Qt.ItemDataRole.UserRole)
            owned = ident in self.owned_map
            ok = (not q or q in (item.data(SEARCH_ROLE) or "")) and not (hide_owned and owned)
            self.table.setRowHidden(r, not ok)
            if ok:
                shown += 1
                if not owned:
                    avail += 1
        self.count.setText(f"显示 {shown} / {len(self.items)} · 可添加 {avail}")
        if cur_row >= 0 and self.table.isRowHidden(cur_row):
            self.table.clearSelection()
            self._on_sel()

    def _selected_item(self) -> dict | None:
        sm = self.table.selectionModel()
        rows = sm.selectedRows() if sm is not None else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return None
        ident = item.data(Qt.ItemDataRole.UserRole)
        for it in self.items:
            if it["id"] == ident:
                return it
        return None

    def _on_sel(self):
        it = self._selected_item()
        self.btn_ok.setEnabled(it is not None)
        if it is None:
            self.detail.setHtml(
                '<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\'; font-size:12px; color:' + C_FAINT + ';">'
                "选中一条灵俑，这里会显示它的完整名字与效果。</div>"
            )
            return
        self.detail.setHtml(_item_html(it))
        self.detail.verticalScrollBar().setValue(0)

    def _on_dbl(self, row: int, _col: int):
        item = self.table.item(row, 0)
        if item is None:
            return
        if not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        self.table.selectRow(row)
        self.accept()

    def accept(self):  # noqa: D102
        it = self._selected_item()
        if it is None or it["id"] in self.owned_map:
            return
        self.choice = it
        super().accept()

    @staticmethod
    def pick(parent, items, owned_map, mode="add", old_item=None, icons=None) -> dict | None:
        dlg = LingYongPicker(parent, items, owned_map, mode=mode, old_item=old_item, icons=icons)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.choice is not None:
            return dlg.choice
        return None


# --------------------------------------------------------------------------
# 牌灵 / 宝牌选择窗口（牌面绑定时用）
# --------------------------------------------------------------------------
def _is_pailing(it: dict) -> bool:
    return int(it.get("id") or 0) >= 10000


class BaoLingPicker(QDialog):
    def __init__(self, parent, items: list[dict], title: str = "选择要绑定的牌灵"):
        super().__init__(parent)
        self.setObjectName("Picker")
        self.setWindowTitle(title)
        self.items = sorted(items, key=lambda it: (-int(it.get("id") or 0),))
        self.choice: dict | None = None
        self.resize(780, 580)
        self.setMinimumSize(660, 460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)
        t = QLabel(title)
        t.setObjectName("SectionTitle")
        lay.addWidget(t)
        sub = QLabel("来自数据库「宝牌与牌灵」词条；只改存档里该牌面绑定的 ID，不改变游戏内效果本身。")
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索 ID、名称或效果描述，例如：痴念、幽灵、尸毒…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        row.addWidget(self.search, 1)
        self.count = QLabel("")
        self.count.setObjectName("Hint")
        row.addWidget(self.count)
        lay.addLayout(row)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("Table")
        self.table.setHorizontalHeaderLabels(["ID", "名称", "类型", "效果描述"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setWordWrap(False)
        self.table.itemSelectionChanged.connect(self._on_sel)
        self.table.cellDoubleClicked.connect(self._accept_row)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        for c, w in ((0, 72), (1, 120), (2, 88)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(c, w)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        df = QFrame()
        df.setObjectName("Detail")
        dv = QVBoxLayout(df)
        dv.setContentsMargins(12, 8, 8, 8)
        self.detail = QTextBrowser()
        self.detail.setObjectName("DetailBody")
        self.detail.setFixedHeight(96)
        self.detail.setOpenLinks(False)
        self.detail.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.detail.document().setDocumentMargin(0)
        dv.addWidget(self.detail)
        lay.addWidget(df)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_ok = QPushButton("绑定")
        self.btn_ok.setObjectName("Primary")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self.accept)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

        bold = QFont(self.font())
        bold.setBold(True)
        self.table.setRowCount(len(self.items))
        for r, it in enumerate(self.items):
            is_spirit = _is_pailing(it)
            hay = " ".join(str(x) for x in (
                it["id"], it.get("name_cn", ""), it.get("name_en", ""),
                "牌灵" if is_spirit else "宝牌", it.get("desc_cn", ""), it.get("desc_en", ""),
            )).lower()
            id_item = QTableWidgetItem()
            id_item.setData(Qt.ItemDataRole.DisplayRole, int(it["id"]))
            id_item.setData(Qt.ItemDataRole.UserRole, int(it["id"]))
            id_item.setData(SEARCH_ROLE, hay)
            id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            name_item = QTableWidgetItem(it.get("name_cn", ""))
            name_item.setFont(bold)
            cat_item = QTableWidgetItem("牌灵" if is_spirit else "宝牌")
            cat_item.setForeground(QColor(C_ACCENT if is_spirit else C_WARN))
            desc = it.get("desc_cn") or "（无描述）"
            desc_item = QTableWidgetItem(desc)
            desc_item.setToolTip(it.get("desc_cn") or "官方词条没有该条的效果描述")
            for col, w in enumerate((id_item, name_item, cat_item, desc_item)):
                self.table.setItem(r, col, w)
        self._filter("")
        self.detail.setHtml(
            f'<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\'; font-size:12px; color:{C_FAINT};">'
            "选中一条，这里会显示完整名称与官方效果描述。</div>"
        )

    def _filter(self, _text=""):
        q = self.search.text().strip().lower()
        shown = 0
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            hay = str(it.data(SEARCH_ROLE) or "").lower()
            ok = (not q) or (q in hay)
            self.table.setRowHidden(r, not ok)
            if ok:
                shown += 1
        self.count.setText(f"共 {shown} / {self.table.rowCount()} 条")

    def _on_sel(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.btn_ok.setEnabled(False)
            return
        it = self.items[rows[0].row()]
        self.btn_ok.setEnabled(True)
        esc = html.escape
        kind = "牌灵" if _is_pailing(it) else "宝牌"
        col = C_ACCENT if _is_pailing(it) else C_WARN
        parts = [
            f'<div style="font-family:\'Segoe UI\', \'Microsoft YaHei UI\';">',
            f'<div><span style="font-size:15px; font-weight:700; color:{C_TEXT};">{esc(it.get("name_cn", ""))}</span>'
            f'&nbsp;&nbsp;<span style="font-size:12px; font-weight:600; color:{col};">{kind} · {it["id"]}</span></div>',
            f'<div style="font-size:12px; color:{C_MUTED}; margin:2px 0 4px 0;">{esc(it.get("name_en", ""))}</div>',
        ]
        if it.get("desc_cn"):
            parts.append(f'<div style="font-size:13px; color:{C_TEXT};">{esc(it["desc_cn"])}</div>')
        else:
            parts.append(f'<div style="font-size:13px; color:{C_FAINT};">（官方词条无效果描述）</div>')
        if it.get("desc_en"):
            parts.append(f'<div style="font-size:12px; color:{C_MUTED}; margin-top:3px;">{esc(it["desc_en"])}</div>')
        parts.append("</div>")
        self.detail.setHtml("".join(parts))

    def _accept_row(self, row: int, _col: int):
        self.table.selectRow(row)
        self.accept()

    def accept(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.choice = self.items[rows[0].row()]
        super().accept()

    @staticmethod
    def pick(parent, items: list[dict], title: str = "选择要绑定的牌灵") -> dict | None:
        if not items:
            return None
        dlg = BaoLingPicker(parent, items, title=title)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.choice
        return None


class PaiMianPicker(QDialog):
    """给「添加牌面绑定」选择一种尚未绑定的牌面（34 种）。"""

    def __init__(self, parent, used_keys: set[str]):
        super().__init__(parent)
        self.setObjectName("Picker")
        self.setWindowTitle("选择要绑定的牌面")
        self.choice: dict | None = None
        self.items: list[dict] = []
        for hs in (1, 2, 3):
            for num in range(1, 10):
                self.items.append({"huaSe": hs, "number": num, "feng": 0, "jian": 0})
        for feng in range(1, 5):
            self.items.append({"huaSe": 0, "number": 0, "feng": feng, "jian": 0})
        for jian in range(1, 4):
            self.items.append({"huaSe": 0, "number": 0, "feng": 0, "jian": jian})
        self.used_keys = set(used_keys)
        self.resize(520, 480)
        self.setMinimumSize(440, 360)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)
        t = QLabel("选择牌面")
        t.setObjectName("SectionTitle")
        lay.addWidget(t)
        sub = QLabel("选一种尚未绑定的牌面，下一步再挑选要附上的牌灵或宝牌。")
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.table = QTableWidget(0, 3)
        self.table.setObjectName("Table")
        self.table.setHorizontalHeaderLabels(["牌面", "编码", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._accept_row)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        for c, w in ((0, 180), (1, 120)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(c, w)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_ok = QPushButton("下一步：选牌灵")
        self.btn_ok.setObjectName("Primary")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self.accept)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

        grey = QColor(C_FAINT)
        self.table.setRowCount(len(self.items))
        for r, pm in enumerate(self.items):
            key = save.pai_mian_key(pm)
            used = key in self.used_keys
            cells = [
                QTableWidgetItem(save.pai_mian_name(pm)),
                QTableWidgetItem(key),
                QTableWidgetItem("已绑定" if used else "未绑定"),
            ]
            cells[2].setForeground(QColor(C_WARN if used else C_ACCENT))
            for col, w in enumerate(cells):
                if used:
                    w.setForeground(grey if col != 2 else QColor(C_WARN))
                    w.setFlags(w.flags() & ~Qt.ItemFlag.ItemIsSelectable & ~Qt.ItemFlag.ItemIsEnabled)
                self.table.setItem(r, col, w)

    def _accept_row(self, row: int, _col: int):
        self.table.selectRow(row)
        self.accept()

    def accept(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.choice = self.items[rows[0].row()]
        super().accept()

    @staticmethod
    def pick(parent, used_keys: set[str]) -> dict | None:
        dlg = PaiMianPicker(parent, used_keys)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.choice
        return None


# --------------------------------------------------------------------------
# 备份与还原
# --------------------------------------------------------------------------
class BackupDialog(QDialog):
    def __init__(self, parent, backup_dir: Path, db_path: Path | None = None):
        super().__init__(parent)
        self.setObjectName("Picker")
        self.backup_dir = backup_dir
        self.db_path = db_path
        self.selected_file: str | None = None
        self.selected_info: str = ""
        self.setWindowTitle("备份与还原")
        self.resize(760, 480)
        self.setMinimumSize(680, 420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)
        title = QLabel("备份与还原")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)
        sub = QLabel("每次保存前都会自动备份；还原前也会先把当前存档再备份一次。还原时游戏必须已关闭。")
        sub.setObjectName("Hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("Table")
        self.table.setHorizontalHeaderLabels(["时间", "类型", "内容", "备份文件"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.itemSelectionChanged.connect(self._on_sel)
        self.table.cellDoubleClicked.connect(lambda *_: self.accept())
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 148)
        self.table.setColumnWidth(1, 96)
        self.table.setColumnWidth(3, 220)
        lay.addWidget(self.table, 1)

        self.hint = QLabel("")
        self.hint.setObjectName("Hint")
        lay.addWidget(self.hint)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btn_open = QPushButton("打开备份目录")
        btn_open.setObjectName("Ghost")
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(self._open_dir)
        btns.addWidget(btn_open)
        btns.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("Ghost")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.reject)
        btns.addWidget(btn_close)
        self.btn_restore = QPushButton("还原所选")
        self.btn_restore.setObjectName("Primary")
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.setEnabled(False)
        self.btn_restore.clicked.connect(self.accept)
        btns.addWidget(self.btn_restore)
        lay.addLayout(btns)

        self._populate()

    def _populate(self):
        entries = [e for e in save.list_backups(self.backup_dir) if e.get("exists")]
        self.table.setRowCount(len(entries))
        self.entries = entries
        action_label = {"save": "保存前自动备份", "restore": "还原记录", "pre-restore": "还原前自动备份"}
        for r, e in enumerate(entries):
            t_item = QTableWidgetItem(str(e.get("time", "")))
            a_item = QTableWidgetItem(action_label.get(e.get("action"), str(e.get("action", ""))))
            a_item.setForeground(QColor(C_ACCENT if e.get("action") == "save" else C_WARN))
            s_item = QTableWidgetItem("；".join(e.get("summary") or []) or "—")
            s_item.setToolTip("\n".join(e.get("summary") or []))
            f_item = QTableWidgetItem(str(e.get("file", "")))
            f_item.setForeground(QColor(C_MUTED))
            for c, w in enumerate((t_item, a_item, s_item, f_item)):
                self.table.setItem(r, c, w)
        if not entries:
            self.hint.setText("还没有备份。第一次保存后，这里会列出每次自动生成的备份点。")

    def _on_sel(self):
        sm = self.table.selectionModel()
        rows = sm.selectedRows() if sm is not None else []
        self.btn_restore.setEnabled(bool(rows))
        if rows:
            e = self.entries[rows[0].row()]
            self.hint.setText(f"将还原到 {e.get('time', '')} 的备份：{e.get('file', '')}")

    def _open_dir(self):
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.backup_dir)))

    def accept(self):  # noqa: D102
        sm = self.table.selectionModel()
        rows = sm.selectedRows() if sm is not None else []
        if not rows:
            return
        e = self.entries[rows[0].row()]
        self.selected_file = str(self.backup_dir / str(e.get("file", "")))
        self.selected_info = f"{e.get('time', '')} · {'；'.join(e.get('summary') or [])}"
        super().accept()


# --------------------------------------------------------------------------
# 存档管理页
# --------------------------------------------------------------------------
class SavePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.db_path: Path | None = None
        self.data: save.SaveData | None = None
        self.draft: save.Draft | None = None
        self.by_id: dict = {}
        self.base_items: list[dict] = []
        self.base_ids: set[int] = set()
        self.baoling_by_id: dict[int, dict] = {}
        self._editable = False
        self._lock_reason = ""
        self.meta_unlocked = False
        self.stat_edits: dict[str, QLineEdit] = {}
        self.stat_cur: dict[str, QLabel] = {}
        self.stat_revert: dict[str, QPushButton] = {}
        self.stat_preset: dict[str, QPushButton] = {}
        self.stat_cards: dict[str, QFrame] = {}
        self.ov_tiles: dict[str, dict] = {}
        self._role_names: dict[int, dict] = {}
        self._diff_expanded = False
        self._diff_full_html = ""
        self._diff_summary_html = ""
        self._build()

    # ---------------- 构建 ----------------
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # 存档路径（无框分区，直接落在台面上）
        card = QFrame()
        card.setObjectName("Card")
        card.setProperty("tone", "plain")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(0, 0, 0, 8)
        cv.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("存档"), 0, Qt.AlignmentFlag.AlignVCenter)
        self.db_edit = QLineEdit()
        self.db_edit.setObjectName("PathEdit")
        self.db_edit.setFixedHeight(40)
        self.db_edit.setReadOnly(True)
        self.db_edit.setPlaceholderText("Epic 版存档 game.db（自动定位）")
        row.addWidget(self.db_edit, 1)
        self.btn_choose_db = QPushButton("选择存档…")
        self.btn_choose_db.setObjectName("Ghost")
        self.btn_choose_db.setFixedHeight(40)
        self.btn_choose_db.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_choose_db.clicked.connect(self._on_choose_db)
        row.addWidget(self.btn_choose_db, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_refresh = QPushButton("刷新存档")
        self.btn_refresh.setObjectName("Ghost")
        self.btn_refresh.setFixedHeight(40)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self._on_refresh)
        row.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_backup = QPushButton("备份与还原")
        self.btn_backup.setObjectName("Ghost")
        self.btn_backup.setFixedHeight(40)
        self.btn_backup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_backup.clicked.connect(self._on_backup)
        row.addWidget(self.btn_backup, 0, Qt.AlignmentFlag.AlignVCenter)
        cv.addLayout(row)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.state_dot = QLabel("")
        self.state_dot.setObjectName("DirState")
        srow.addWidget(self.state_dot, 1)
        self.slot_meta = QLabel("")
        self.slot_meta.setObjectName("Hint")
        self.slot_meta.setWordWrap(True)
        self.slot_meta.setMinimumWidth(0)
        srow.addWidget(self.slot_meta, 0, Qt.AlignmentFlag.AlignRight)
        cv.addLayout(srow)
        lay.addWidget(card)

        # ---------------- 整页滚动区 ----------------
        self.page_scroll = QScrollArea()
        self.page_scroll.setObjectName("SlotScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_host = QWidget()
        self.scroll_host.setObjectName("SlotHost")
        body = QVBoxLayout(self.scroll_host)
        body.setContentsMargins(0, 0, 8, 0)
        body.setSpacing(16)
        self.page_scroll.setWidget(self.scroll_host)
        lay.addWidget(self.page_scroll, 1)

        # ---------------- 存档概览（只读） ----------------
        ov_card = QFrame()
        ov_card.setObjectName("Card")
        ov = QVBoxLayout(ov_card)
        ov.setContentsMargins(24, 20, 24, 20)
        ov.setSpacing(12)
        ohead = QHBoxLayout()
        ohead.setSpacing(8)
        otitle = QLabel("存档概览")
        otitle.setObjectName("SectionTitle")
        ohead.addWidget(otitle)
        ohint = QLabel("从存档只读读取：当前角色、对局进度、存档时间")
        ohint.setObjectName("Hint")
        ohint.setWordWrap(True)
        ohint.setMinimumWidth(0)
        ohead.addWidget(ohint, 1)
        ov.addLayout(ohead)
        self.ov_grid = QGridLayout()
        self.ov_grid.setHorizontalSpacing(16)
        self.ov_grid.setVerticalSpacing(16)
        for i, (tkey, cap_text) in enumerate(OVERVIEW_TILES):
            tile = QFrame()
            tile.setObjectName("InfoTile")
            if i == 0:
                tile.setProperty("pos", "first")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(0 if i == 0 else 16, 8, 8, 8)
            tv.setSpacing(4)
            cap = QLabel(cap_text)
            cap.setObjectName("InfoCap")
            val = QLabel("—")
            val.setObjectName("InfoValue")
            val.setWordWrap(True)
            sub = QLabel("")
            sub.setObjectName("InfoSub")
            sub.setWordWrap(True)
            tv.addWidget(cap)
            tv.addWidget(val)
            tv.addWidget(sub)
            self.ov_grid.addWidget(tile, i // 3, i % 3)
            self.ov_tiles[tkey] = {"value": val, "sub": sub}
        for c in range(3):
            self.ov_grid.setColumnStretch(c, 1)
        ov.addLayout(self.ov_grid)
        body.addWidget(ov_card)

        # ---------------- 难度规则（只读，来自数据库缓存） ----------------
        diff_card = QFrame()
        diff_card.setObjectName("Card")
        diff_card.setProperty("tone", "soft")
        dcv = QVBoxLayout(diff_card)
        dcv.setContentsMargins(20, 12, 20, 12)
        dcv.setSpacing(8)
        dhead = QHBoxLayout()
        dhead.setSpacing(8)
        dtitle = QLabel("难度规则")
        dtitle.setObjectName("SectionTitle")
        dhead.addWidget(dtitle)
        self.diff_tag = QLabel("只读")
        self.diff_tag.setObjectName("GroupTag")
        dhead.addWidget(self.diff_tag)
        dhint = QLabel("各难度的奖励 / 惩罚说明，来自数据库；存档当前难度会高亮")
        dhint.setObjectName("Hint")
        dhint.setWordWrap(True)
        dhint.setMinimumWidth(0)
        dhead.addWidget(dhint, 1)
        dcv.addLayout(dhead)
        self.diff_label = DiffRulesLabel("")
        self.diff_label.setObjectName("DiffRules")
        self.diff_label.setWordWrap(True)
        self.diff_label.setTextFormat(Qt.TextFormat.RichText)
        self.diff_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.diff_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.diff_label.toggled.connect(self._toggle_diff_rules)
        dcv.addWidget(self.diff_label)
        body.addWidget(diff_card)

        # ---------------- 基础数值（对局内） ----------------
        run_card = QFrame()
        run_card.setObjectName("Card")
        rv = QVBoxLayout(run_card)
        rv.setContentsMargins(24, 20, 24, 20)
        rv.setSpacing(12)
        rhead = QHBoxLayout()
        rhead.setSpacing(8)
        rtitle = QLabel("基础数值（对局内）")
        rtitle.setObjectName("SectionTitle")
        rhead.addWidget(rtitle)
        rhint = QLabel("这一局的金币、命、魂力等；只改存档，改完重新进游戏「继续游戏」生效。改动先进草稿，点底部「保存到存档」统一写入")
        rhint.setObjectName("Hint")
        rhint.setWordWrap(True)
        rhint.setMinimumWidth(0)
        rhead.addWidget(rhint, 1)
        rv.addLayout(rhead)
        self.run_grid = QGridLayout()
        self.run_grid.setHorizontalSpacing(32)
        self.run_grid.setVerticalSpacing(0)
        for idx, key in enumerate(save.RUN_KEYS):
            self.run_grid.addWidget(self._build_stat_card(key), idx // 2, idx % 2)
        self.run_grid.setColumnStretch(0, 1)
        self.run_grid.setColumnStretch(1, 1)
        rv.addLayout(self.run_grid)
        body.addWidget(run_card)

        # ---------------- 局外数值（默认锁定） ----------------
        meta_card = QFrame()
        meta_card.setObjectName("MetaCard")
        mv = QVBoxLayout(meta_card)
        mv.setContentsMargins(24, 20, 24, 20)
        mv.setSpacing(12)
        mhead = QHBoxLayout()
        mhead.setSpacing(8)
        mtitle = QLabel("局外成长数值")
        mtitle.setObjectName("SectionTitle")
        mhead.addWidget(mtitle)
        self.meta_tag = QLabel("局外 · 默认锁定")
        self.meta_tag.setObjectName("GroupTag")
        mhead.addWidget(self.meta_tag)
        mhead.addStretch(1)
        self.btn_meta = QPushButton("修改局外")
        self.btn_meta.setObjectName("MetaToggle")
        self.btn_meta.setCheckable(True)
        self.btn_meta.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_meta.setToolTip("开启后才能修改修为 / 精魄；保存时还会二次确认")
        self.btn_meta.clicked.connect(self._on_meta_toggled)
        mhead.addWidget(self.btn_meta)
        mv.addLayout(mhead)
        mhint = QLabel(
            "修为、精魄属于「局外」货币（点天赋、强化角色技能用），与当前这一局无关，会影响局外养成进度。"
            "默认锁定：先点右侧「修改局外」开启后才可编辑；保存时涉及局外的改动还会再确认一次。"
        )
        mhint.setObjectName("Hint")
        mhint.setWordWrap(True)
        mv.addWidget(mhint)
        self.meta_grid = QGridLayout()
        self.meta_grid.setHorizontalSpacing(24)
        self.meta_grid.setVerticalSpacing(0)
        for idx, key in enumerate(save.META_KEYS):
            self.meta_grid.addWidget(self._build_stat_card(key), 0, idx)
        self.meta_grid.setColumnStretch(0, 1)
        self.meta_grid.setColumnStretch(1, 1)
        mv.addLayout(self.meta_grid)
        body.addWidget(meta_card)

        # ---------------- 更多设置（折叠） ----------------
        adv_card = QFrame()
        adv_card.setObjectName("Card")
        av = QVBoxLayout(adv_card)
        av.setContentsMargins(24, 20, 24, 20)
        av.setSpacing(12)
        ahead = QHBoxLayout()
        ahead.setSpacing(8)
        self.btn_fold = QPushButton("▸ 更多设置")
        self.btn_fold.setObjectName("FoldToggle")
        self.btn_fold.setCheckable(True)
        self.btn_fold.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fold.setToolTip("展开 / 收起：商店折扣、免费刷新、金币倍率、灵俑栏上限等高级项")
        self.btn_fold.clicked.connect(self._on_fold_toggled)
        ahead.addWidget(self.btn_fold)
        ahint = QLabel("商店折扣 / 免费刷新 / 金币倍率 / 槽位上限；进游戏后可能被难度重新计算，不保证生效")
        ahint.setObjectName("Hint")
        ahint.setWordWrap(True)
        ahint.setMinimumWidth(0)
        ahead.addWidget(ahint, 1)
        av.addLayout(ahead)
        self.adv_body = QWidget()
        ag = QGridLayout(self.adv_body)
        ag.setContentsMargins(0, 4, 0, 0)
        ag.setHorizontalSpacing(32)
        ag.setVerticalSpacing(0)
        for idx, key in enumerate(save.ADV_KEYS):
            ag.addWidget(self._build_stat_card(key), idx // 2, idx % 2)
        ag.setColumnStretch(0, 1)
        ag.setColumnStretch(1, 1)
        self.adv_body.setVisible(False)
        av.addWidget(self.adv_body)
        body.addWidget(adv_card)

        # ---------------- 灵俑栏 ----------------
        slot_card = QFrame()
        slot_card.setObjectName("Card")
        sv = QVBoxLayout(slot_card)
        sv.setContentsMargins(24, 20, 24, 20)
        sv.setSpacing(12)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        sec = QLabel("灵俑栏")
        sec.setObjectName("SectionTitle")
        head.addWidget(sec)
        self.slot_hint = QLabel("正在读取存档…")
        self.slot_hint.setObjectName("Hint")
        head.addWidget(self.slot_hint)
        head.addStretch(1)
        sv.addLayout(head)

        self.host = QWidget()
        self.host.setObjectName("SlotHost")
        self.grid = QGridLayout(self.host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        sv.addWidget(self.host)
        body.addWidget(slot_card)

        # ---------------- 牌面绑定（牌灵 / 宝牌） ----------------
        bind_card = QFrame()
        bind_card.setObjectName("Card")
        bv = QVBoxLayout(bind_card)
        bv.setContentsMargins(24, 20, 24, 20)
        bv.setSpacing(12)
        bhead = QHBoxLayout()
        bhead.setSpacing(8)
        bsec = QLabel("牌面绑定（牌灵 / 宝牌）")
        bsec.setObjectName("SectionTitle")
        bhead.addWidget(bsec)
        self.bind_tag = QLabel("草稿 · 只改存档")
        self.bind_tag.setObjectName("GroupTag")
        bhead.addWidget(self.bind_tag)
        bhint = QLabel("工作台里附在各牌面上的牌灵 / 宝牌；只改存档中的绑定 ID，不改变游戏效果；进游戏后可能需重进一局生效")
        bhint.setObjectName("Hint")
        bhint.setWordWrap(True)
        bhint.setMinimumWidth(0)
        bhead.addWidget(bhint, 1)
        self.btn_add_bind = QPushButton("添加绑定")
        self.btn_add_bind.setObjectName("Ghost")
        self.btn_add_bind.setFixedHeight(36)
        self.btn_add_bind.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_bind.clicked.connect(self._on_add_binding)
        bhead.addWidget(self.btn_add_bind, 0, Qt.AlignmentFlag.AlignVCenter)
        bv.addLayout(bhead)
        self.bind_host = QWidget()
        self.bind_host.setObjectName("SlotHost")
        self.bind_grid = QGridLayout(self.bind_host)
        self.bind_grid.setContentsMargins(0, 0, 0, 0)
        self.bind_grid.setHorizontalSpacing(16)
        self.bind_grid.setVerticalSpacing(16)
        bv.addWidget(self.bind_host)
        body.addWidget(bind_card)
        body.addStretch(1)

        # 未保存更改栏
        bar = QFrame()
        bar.setObjectName("PendingBar")
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(24, 16, 24, 16)
        bv.setSpacing(8)
        self.pending_label = QLabel("未保存的更改：0 项 · 改动先进入草稿，点「保存到存档」才会写入")
        self.pending_label.setObjectName("PendingLabel")
        self.pending_label.setWordWrap(True)
        self.pending_label.setMinimumWidth(0)
        bv.addWidget(self.pending_label)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.msg_label = QLabel("")
        self.msg_label.setObjectName("Hint")
        brow.addWidget(self.msg_label, 1)
        self.btn_undo = QPushButton("撤销上一步")
        self.btn_undo.setObjectName("Ghost")
        self.btn_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self._on_undo)
        brow.addWidget(self.btn_undo)
        self.btn_discard = QPushButton("放弃更改")
        self.btn_discard.setObjectName("Ghost")
        self.btn_discard.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_discard.setEnabled(False)
        self.btn_discard.clicked.connect(self._on_discard)
        brow.addWidget(self.btn_discard)
        self.btn_save = QPushButton("保存到存档")
        self.btn_save.setObjectName("Primary")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save)
        brow.addWidget(self.btn_save)
        bv.addLayout(brow)
        lay.addWidget(bar)

        self.footer = QLabel("")
        self.footer.setObjectName("Footer")
        self.footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.footer)

    # ---------------- 数值卡片 ----------------
    def _build_stat_card(self, key: str) -> QFrame:
        spec = save.FIELDS[key]
        card = QFrame()
        card.setObjectName("StatCardLocked" if spec.group == "meta" else "StatCard")
        card.setToolTip(spec.hint or spec.label)
        h = QHBoxLayout(card)
        h.setContentsMargins(4, 12, 4, 12)
        h.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(2)
        name = QLabel(spec.label)
        name.setObjectName("StatName")
        name.setStyleSheet(f"color:{C_TEXT}; font-size:14px; font-weight:600; background:transparent;")
        cur = QLabel("—")
        cur.setObjectName("StatCur")
        cur.setStyleSheet("background:transparent;")
        left.addWidget(name)
        left.addWidget(cur)
        h.addLayout(left, 1)
        edit = QLineEdit()
        edit.setObjectName("StatEdit")
        edit.setFixedWidth(96)
        edit.setAlignment(Qt.AlignmentFlag.AlignRight)
        edit.setEnabled(False)
        edit.setToolTip(spec.hint or spec.label)
        edit.editingFinished.connect(lambda k=key: self._on_stat_edited(k))
        edit.textEdited.connect(lambda _t, k=key: self._on_stat_typing(k))
        h.addWidget(edit)
        if spec.preset_label:
            pb = QPushButton(spec.preset_label)
            pb.setObjectName("Mini")
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            if spec.preset_value == "full":
                pb.setToolTip(f"一键把{spec.label}设为当前上限")
            else:
                pb.setToolTip(f"快捷设为 {save.fmt_stat(spec.preset_value)}")
            pb.clicked.connect(lambda _=False, k=key: self._on_preset(k))
            h.addWidget(pb)
            self.stat_preset[key] = pb
        rb = QPushButton("↺")
        rb.setObjectName("Mini")
        rb.setCursor(Qt.CursorShape.PointingHandCursor)
        rb.setToolTip("还原为存档中的值")
        rb.setFixedWidth(30)
        rb.clicked.connect(lambda _=False, k=key: self._on_revert_stat(k))
        h.addWidget(rb)
        self.stat_edits[key] = edit
        self.stat_cur[key] = cur
        self.stat_revert[key] = rb
        self.stat_cards[key] = card
        return card

    @staticmethod
    def _repolish(w):
        w.style().unpolish(w)
        w.style().polish(w)
        w.update()

    def _on_fold_toggled(self, checked: bool):
        self.adv_body.setVisible(bool(checked))
        self.btn_fold.setText(("▾ " if checked else "▸ ") + "更多设置")

    def _sync_meta_ui(self):
        on = bool(self.meta_unlocked)
        self.btn_meta.setChecked(on)
        self.btn_meta.setText("修改局外：已开启" if on else "修改局外")
        self.btn_meta.setToolTip(
            "点击关闭；关闭时会放弃未保存的局外改动" if on else "开启后才能修改修为 / 精魄；保存时还会二次确认"
        )
        self.meta_tag.setText("局外 · 已开启修改" if on else "局外 · 默认锁定")
        self.meta_tag.setObjectName("GroupTagOn" if on else "GroupTag")
        self._repolish(self.btn_meta)
        self._repolish(self.meta_tag)
        for k in save.META_KEYS:
            card = self.stat_cards.get(k)
            if card is not None:
                card.setObjectName("StatCard" if on else "StatCardLocked")
                self._repolish(card)

    def _draft_value_text(self, key: str) -> str:
        if self.draft is None or key not in self.draft.stats:
            return ""
        return save.fmt_stat(self.draft.stats[key])

    def _sync_stats(self, reset_text: bool = True):
        """按草稿刷新所有数值卡片（当前值文字、输入框、按钮可用状态）。"""
        draft = self.draft
        for key, spec in save.FIELDS.items():
            edit = self.stat_edits[key]
            cur = self.stat_cur[key]
            rb = self.stat_revert[key]
            pb = self.stat_preset.get(key)
            if draft is None:
                cur.setText("—")
                edit.setText("")
                edit.setEnabled(False)
                rb.setEnabled(False)
                if pb is not None:
                    pb.setEnabled(False)
                continue
            has_base = key in draft.stats_base
            has_cur = key in draft.stats
            locked_meta = spec.group == "meta" and not self.meta_unlocked
            can_edit = bool(self._editable and has_base and has_cur and not locked_meta)
            edit.setEnabled(can_edit)
            rb.setEnabled(can_edit)
            if pb is not None:
                pb.setEnabled(can_edit)
            if not has_base:
                cur.setText("存档里没有这个字段")
                if reset_text:
                    edit.setText("")
                continue
            base = draft.stats_base[key]
            now = draft.stats.get(key, base)
            changed = now != base
            if changed:
                cur.setText(f"当前 {save.fmt_stat(base)} → {save.fmt_stat(now)}")
                cur.setStyleSheet(f"background:transparent; color:{C_ACCENT}; font-weight:600;")
            else:
                cur.setText(f"当前 {save.fmt_stat(base)}")
                cur.setStyleSheet("background:transparent;")
            if reset_text:
                edit.setText(save.fmt_stat(now))
            rb.setEnabled(bool(can_edit and changed))
            # 同步“是否被改过”的视觉提示（避免依赖文字颜色被 QSS 覆盖）
            edit.setStyleSheet("" if not changed else f"border-color:{C_ACCENT};")

    def _on_stat_edited(self, key: str):
        if self.draft is None or not self._editable:
            return
        spec = save.FIELDS[key]
        txt = self.stat_edits[key].text().strip()
        if txt == self._draft_value_text(key):
            return
        if spec.group == "meta" and not self.meta_unlocked:
            self._sync_stats()
            return
        self._commit_stat(key)

    def _on_stat_typing(self, key: str):
        """输入过程中只刷新底部按钮状态，真正的校验在回车 / 失焦 / 点保存时进行。"""
        self._refresh_pending()

    def _has_uncommitted(self) -> bool:
        if self.draft is None:
            return False
        for key, edit in self.stat_edits.items():
            if edit.isEnabled() and edit.text().strip() != self._draft_value_text(key):
                return True
        return False

    def _commit_stat(self, key: str, quiet: bool = False) -> bool:
        edit = self.stat_edits[key]
        txt = edit.text().strip()
        if txt == self._draft_value_text(key):
            return True
        try:
            self.draft.set_stat(key, txt)
        except save.SaveError as exc:
            if not quiet:
                dialogs.warn(self, "无法修改", str(exc))
            self._sync_stats()   # 恢复为草稿里的值
            return False
        self.msg_label.setText(f"已加入草稿：{save.FIELDS[key].label} → {self._draft_value_text(key)}")
        if key == "lingyong_slot":
            self._render_grid()  # 槽位数量变化，重画灵俑栏
        self._sync_stats()       # 联动字段（如命上限调低时的命）也要同步显示
        self._refresh_pending()
        return True

    def _commit_all(self) -> bool:
        """把输入框里尚未提交的改动全部写入草稿；任一失败则弹窗并返回 False。"""
        if self.draft is None or not self._editable:
            return True
        pending: list[tuple[str, str]] = []
        for key in save.FIELDS:
            edit = self.stat_edits[key]
            if not edit.isEnabled():
                continue
            txt = edit.text().strip()
            if txt != self._draft_value_text(key):
                pending.append((key, txt))
        for key, txt in pending:
            try:
                self.draft.set_stat(key, txt)
            except save.SaveError as exc:
                dialogs.warn(self, "无法修改", str(exc))
                self._sync_stats()
                return False
            self.msg_label.setText(f"已加入草稿：{save.FIELDS[key].label} → {self._draft_value_text(key)}")
        if pending:
            if any(k == "lingyong_slot" for k, _ in pending):
                self._render_grid()
            self._sync_stats()
            self._refresh_pending()
        return True

    def _apply_stat(self, key: str, value, ok_msg: str | None = None):
        if self.draft is None:
            return
        if not self._commit_all():
            return
        spec = save.FIELDS[key]
        try:
            self.draft.set_stat(key, value)
        except save.SaveError as exc:
            dialogs.warn(self, "无法修改", str(exc))
            self._sync_stats()
            return
        self.msg_label.setText(ok_msg or f"已加入草稿：{spec.label} → {self._draft_value_text(key)}")
        if key == "lingyong_slot":
            self._render_grid()
        self._sync_stats()
        self._refresh_pending()

    def _on_preset(self, key: str):
        if self.draft is None:
            return
        spec = save.FIELDS[key]
        val = spec.preset_value
        if val == "full":
            mx_key = "hp_max" if key == "hp" else "soul_max"
            val = self.draft.stats.get(mx_key)
            if val is None:
                return
        self._apply_stat(key, val, f"已加入草稿：{spec.label} → {save.fmt_stat(val)}")

    def _on_revert_stat(self, key: str):
        if self.draft is None or key not in self.draft.stats_base:
            return
        self._apply_stat(key, self.draft.stats_base[key], f"已还原：{save.FIELDS[key].label}")

    def _on_meta_toggled(self, checked: bool):
        if self.draft is None:
            self.meta_unlocked = False
            self._sync_meta_ui()
            return
        if checked:
            if not self._editable:
                self.meta_unlocked = False
                self._sync_meta_ui()
                return
            ok = dialogs.ask(
                self, "开启修改局外数值",
                "修为、精魄属于「局外」成长货币：\n\n"
                "· 会影响局外养成进度（天赋科技树、角色技能强化），也可能顺带满足成就条件；\n"
                "· 与当前这一局无关；\n"
                "· 开启后只是可以编辑，保存时还会再确认一次才会写入存档。\n\n"
                "确认开启「修改局外」？",
            )
            if not ok:
                self.meta_unlocked = False
                self._sync_meta_ui()
                return
            self.meta_unlocked = True
            self.draft.allow_meta = True
            self.msg_label.setText("已开启「修改局外」：现在可以修改修为 / 精魄（保存时会二次确认）")
        else:
            if self.draft.meta_changes():
                ok = dialogs.ask(
                    self, "关闭修改局外",
                    "关闭后不能修改修为 / 精魄，当前未保存的局外改动会被放弃：\n\n"
                    + "；".join(self.draft.meta_preview_lines())
                    + "\n\n确认关闭并放弃这些局外改动？",
                )
                if not ok:
                    self.meta_unlocked = True
                    self._sync_meta_ui()
                    return
                self.draft.revert_meta()
                self.msg_label.setText("已关闭「修改局外」，未保存的局外改动已放弃")
            self.meta_unlocked = False
            self.draft.allow_meta = False
        self._sync_meta_ui()
        self._sync_stats()
        self._refresh_pending()

    # ---------------- 数据库数据 ----------------
    def ensure_items(self):
        """取灵俑与宝牌/牌灵数据：优先用主窗口已载入的数据库，其次直接读 out/database.json 缓存。"""
        loaded: dict = {}
        baoling: dict[int, dict] = {}
        payload = None
        try:
            payload = db.load_cache(self.main.out_dir)
        except Exception:  # noqa: BLE001
            payload = None
        if self.main.by_id:
            loaded = self.main.by_id
        elif payload is not None:
            try:
                res = db.cached_to_result(payload, self.main.out_dir)
                loaded = {int(it["id"]): it for it in res["kinds"]["lingyong"]["items"]}
            except Exception:  # noqa: BLE001
                loaded = {}
        res = self.main.result or {}
        bl_items = ((res.get("kinds") or {}).get("baoling") or {}).get("items")
        if bl_items is None and payload is not None:
            try:
                bl_items = (payload.get("categories") or {}).get("baoling", {}).get("items", [])
            except Exception:  # noqa: BLE001
                bl_items = []
        baoling = {int(it["id"]): it for it in (bl_items or [])}
        self.by_id = loaded
        self.baoling_by_id = baoling
        self.base_items = sorted(
            [it for it in self.by_id.values() if it.get("category") == "base" and 1 <= int(it["id"]) <= 999],
            key=lambda it: int(it["id"]),
        )
        self.base_ids = {int(it["id"]) for it in self.base_items}

    def on_database_updated(self):
        """数据库重新生成后由主窗口调用：刷新灵俑名表、牌灵词条、图标与难度规则。"""
        self.ensure_items()
        try:
            self._role_names = roles.load_role_names(self.main.out_dir, self._game_dir())
        except Exception:  # noqa: BLE001
            pass
        self._render_grid()
        self._render_bindings()
        self._refresh_overview()

    def _name_of(self, ident: int) -> str:
        it = self.by_id.get(ident)
        return it.get("name_cn", "") if it else ""

    def activate(self):
        """切到本页时调用：刷新数据；若草稿有改动且存档未变，则保留草稿。"""
        self.ensure_items()
        if self.draft is not None and self.draft.dirty and self.data is not None:
            try:
                cur = save.load_save(self.db_path)
                if cur.raw_sha1 != self.data.raw_sha1:
                    dialogs.info(
                        self, "存档已更新",
                        "检测到存档已被游戏更新，未保存的草稿已放弃，已重新读取最新存档。",
                    )
                    self.reload()
                else:
                    self._sync_meta_ui()
                    self._sync_stats()
                    self._refresh_pending()
            except Exception:
                self.reload()
            return
        self.reload()

    # ---------------- 读取 ----------------
    # ---------------- 存档概览（只读） ----------------
    def _game_dir(self) -> Path | None:
        """取游戏安装目录：优先用数据库结果里的，其次读 config.json。"""
        res = self.main.result or {}
        gd = res.get("game_dir")
        if not gd:
            try:
                cfg = json.loads((self.main.root / "config.json").read_text("utf-8"))
                gd = cfg.get("game_dir")
            except Exception:
                gd = None
        if gd and Path(gd).is_dir():
            return Path(gd)
        return None

    def _refresh_overview(self):
        """把 self.data.info + 角色名表填进三块概览信息，并刷新难度规则。"""
        info = (self.data.info if self.data is not None else None) or {}

        def put(key: str, value: str, sub: str = ""):
            t = self.ov_tiles[key]
            t["value"].setText(value or "—")
            t["sub"].setText(sub or "")

        if not info:
            for key, _cap in OVERVIEW_TILES:
                put(key, "—", "")
            self._refresh_diff_rules()
            return

        # 1) 当前角色
        cid = info.get("character_id")
        if cid is None:
            put("character", "—", "存档里没有当前角色记录")
        else:
            meta = self._role_names.get(cid) or {}
            name = meta.get("name") or f"角色 #{cid}"
            bits = [f"ID {cid}"]
            if info.get("character_level") is not None:
                bits.append(f"等级 {info['character_level']}")
            a, p = info.get("character_active_skill"), info.get("character_passive_skill")
            if a is not None and p is not None:
                bits.append(f"技能 {a}/{p}")
            put("character", name, " · ".join(bits))

        # 2) 当前对局
        d = info.get("difficulty")
        if info.get("in_game"):
            parts = []
            if info.get("chapter") is not None:
                parts.append(f"第 {info['chapter']} 章")
            if info.get("section") is not None:
                parts.append(f"第 {info['section']} 节")
            if info.get("layer") is not None:
                parts.append(f"第 {info['layer']} 层")
            put("run", " · ".join(parts) or "进行中",
                (f"难度 {d} · " if d is not None else "") + "有进行中的对局")
        else:
            put("run", "无进行中的对局",
                (f"当前难度 {d} · " if d is not None else "") + "对局内数值在新开一局时按初始值生效")

        # 3) 存档时间
        ts = info.get("save_ts")
        when = "—"
        if ts:
            try:
                when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
            except (OverflowError, OSError, ValueError):
                when = str(ts)
        sub = []
        if self.data is not None and self.data.size:
            sub.append(f"文件 {self.data.size / 1024:.1f} KB")
        if info.get("owned_roles") is not None:
            sub.append(f"已拥有角色 {info['owned_roles']} 名")
        put("saved", when, " · ".join(sub))
        self._refresh_diff_rules()

    def _refresh_diff_rules(self):
        """只读展示数据库里的难度规则，高亮存档当前难度。"""
        info = (self.data.info if self.data is not None else None) or {}
        cur = info.get("difficulty")
        try:
            cur_i = int(cur) if cur is not None else None
        except (TypeError, ValueError):
            cur_i = None
        rules = ((self.main.result or {}).get("difficulty_rules") or {})
        if not rules:
            self.diff_tag.setText("只读 · 未载入")
            msg = f'<span style="color:{C_FAINT};">数据库里还没有难度规则数据：请到「数据库」页点「更新数据库」。</span>'
            self._diff_full_html = msg
            self._diff_summary_html = msg
            self.diff_label.setText(msg)
            return
        self.diff_tag.setText(f"只读 · 当前难度 {cur_i}" if cur_i is not None else "只读")

        def esc(s: str) -> str:
            return html.escape(s or "")

        rows = []
        keys = sorted((k for k in rules if str(k).isdigit()), key=lambda k: int(k))
        for k in keys:
            r = rules[k] or {}
            lvl = int(k)
            is_cur = cur_i is not None and lvl == cur_i
            head_col = C_ACCENT if is_cur else C_TEXT
            mark = f' <span style="color:{C_ACCENT};">◀ 当前难度</span>' if is_cur else ""
            reward = esc(r.get("reward") or "—")
            punish = esc(r.get("punishment") or "—")
            rows.append(
                f'<div style="margin:0 0 3px 0; color:{C_TEXT};">'
                f'<span style="font-weight:600; color:{head_col};">难度 {lvl}{mark}</span>'
                f'<span style="color:{C_FAINT};"> ｜ 奖励：</span>{reward}'
                f'<span style="color:{C_FAINT};"> ｜ 惩罚：</span>{punish}</div>'
            )
        n = len(keys)
        if cur_i is not None and any(int(k) == cur_i for k in keys):
            summary = f'<span style="color:{C_ACCENT}; font-weight:600;">难度 {cur_i} ◀ 当前难度</span>'
        else:
            summary = f'<span style="color:{C_MUTED};">当前难度：—</span>'
        summary += f'&nbsp;&nbsp;<span style="color:{C_ACCENT}; font-weight:600;">展开全部 {n} 条</span>'
        full = "".join(rows) or f'<span style="color:{C_FAINT};">（难度规则为空）</span>'
        full += (f'<div style="margin-top:2px; color:{C_ACCENT}; font-weight:600;">'
                 f'收起全部 {n} 条</div>')
        self._diff_full_html = full
        self._diff_summary_html = summary
        self.diff_label.setText(full if self._diff_expanded else summary)

    def _toggle_diff_rules(self):
        """点击难度规则摘要 / 展开文本，在 1 行摘要与全部规则之间切换（只读）。"""
        if not self._diff_full_html:
            return
        self._diff_expanded = not self._diff_expanded
        self.diff_label.setText(self._diff_full_html if self._diff_expanded else self._diff_summary_html)

    def reload(self):
        self.msg_label.setText("")
        if self.db_path is None or not Path(self.db_path).exists():
            self.db_path = save.find_save_db()
        if not self.db_path or not Path(self.db_path).exists():
            self.data = None
            self.draft = None
            self._editable = False
            self.db_edit.setText("")
            self._set_state(False, "● 尚未找到存档 game.db，请先运行过一次游戏，或点「选择存档…」手动指定")
            self.slot_hint.setText("未读取到存档")
            self.slot_meta.setText("")
            self.footer.setText("")
            self.meta_unlocked = False
            self._role_names = {}
            self._sync_meta_ui()
            self._sync_stats()
            self._render_grid()
            self._render_bindings()
            self._refresh_overview()
            self._refresh_pending()
            return
        self.db_edit.setText(str(self.db_path))
        try:
            data = save.load_save(self.db_path)
        except save.SaveError as exc:
            self.data = None
            self.draft = None
            self._editable = False
            self._set_state(False, f"● 读取存档失败：{exc}", tooltip=str(exc))
            self.slot_hint.setText("读取失败")
            self.slot_meta.setText("")
            self.meta_unlocked = False
            self._role_names = {}
            self._sync_meta_ui()
            self._sync_stats()
            self._render_grid()
            self._render_bindings()
            self._refresh_overview()
            self._refresh_pending()
            return
        self.data = data
        try:
            self._role_names = roles.load_role_names(self.main.out_dir, self._game_dir())
        except Exception:
            self._role_names = {}
        running = save.is_game_running()
        reasons = list(data.problems)
        if running:
            reasons.insert(0, "游戏正在运行，已锁定为只读（请关闭游戏后点「刷新存档」）")
        self._editable = not reasons
        self._lock_reason = "；".join(reasons)
        if self._editable:
            self._set_state(True, "● 存档已读取 · 只写存档内的数值与灵俑栏，不改动游戏文件与灵俑效果")
        else:
            short = self._lock_reason if len(self._lock_reason) <= 86 else self._lock_reason[:84] + "…"
            self._set_state(False, "● " + short, tooltip=self._lock_reason)
        self.meta_unlocked = False
        self.draft = save.Draft(data, base_ids=self.base_ids or None, name_of=self._name_of,
                                allow_meta=False, baoling_ids=set(self.baoling_by_id) or None)
        self.slot_hint.setText(
            f"已拥有 {len(data.owned)} / {data.slot_num} 个槽位 · 点击灵俑可替换或删除，点击空位可添加"
        )
        self.slot_meta.setText(f"槽位上限 {data.slot_num} · 空位 {data.empty_slots}")
        self._sync_meta_ui()
        self._sync_stats()
        self._render_grid()
        self._render_bindings()
        self._refresh_overview()
        self._refresh_pending()
        ts = datetime.datetime.fromtimestamp(data.mtime).strftime("%Y-%m-%d %H:%M:%S") if data.mtime else "—"
        self.footer.setText(
            f"备份目录：{self.main.root / 'backups'}    ·    存档最后修改：{ts}    ·    只写存档内的数值与灵俑栏，不改游戏文件"
        )

    def _set_state(self, ok: bool, text: str, tooltip: str = ""):
        self.state_dot.setObjectName("DirState" if ok else "DirStateBad")
        self.state_dot.setText(text)
        self.state_dot.setToolTip(tooltip)
        self.state_dot.style().unpolish(self.state_dot)
        self.state_dot.style().polish(self.state_dot)

    # ---------------- 灵俑栏渲染 ----------------
    def _clear_grid(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_grid(self):
        self._clear_grid()
        if self.draft is None:
            holder = QLabel("读取存档后，这里会按槽位显示拥有的灵俑；点击灵俑可替换或删除，点击空位可添加。")
            holder.setObjectName("Hint")
            holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            holder.setMinimumHeight(120)
            self.grid.addWidget(holder, 0, 0)
            self.grid.setColumnStretch(0, 1)
            return
        states = self.draft.slot_state()
        n = len(states)
        if n == 0:
            holder = QLabel("存档里没有灵俑槽位信息。")
            holder.setObjectName("Hint")
            holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            holder.setMinimumHeight(120)
            self.grid.addWidget(holder, 0, 0)
            self.grid.setColumnStretch(0, 1)
            return
        cols = 4 if n >= 7 else (3 if n >= 4 else max(1, n))
        for i, ident in enumerate(states):
            card = self._build_empty(i) if ident is None else self._build_occupied(i, ident)
            self.grid.addWidget(card, i // cols, i % cols, Qt.AlignmentFlag.AlignTop)
        for c in range(cols):
            self.grid.setColumnStretch(c, 1)
        rows = (n + cols - 1) // cols
        for r in range(rows):
            self.grid.setRowStretch(r, 0)
        self.grid.setRowStretch(rows, 1)   # 多余高度留在卡片下方，卡片保持顶部对齐

    def _build_empty(self, idx: int) -> SlotCard:
        card = SlotCard()
        card.setObjectName("SlotEmpty")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(4)
        slot_lbl = QLabel(f"槽位 {idx + 1}")
        slot_lbl.setObjectName("SlotIndex")
        v.addWidget(slot_lbl)
        v.addStretch(1)
        plus = QLabel("＋ 添加灵俑")
        plus.setObjectName("EmptyPlus")
        plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(plus)
        sub = QLabel("空位 · 点击挑选要加入的灵俑")
        sub.setObjectName("EmptyHint")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(sub)
        v.addStretch(1)
        card.clicked.connect(lambda i=idx: self._on_slot_clicked(i))
        return card

    def _build_occupied(self, idx: int, ident: int) -> SlotCard:
        card = SlotCard()
        card.setObjectName("SlotCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        slot_lbl = QLabel(f"槽位 {idx + 1}")
        slot_lbl.setObjectName("SlotIndex")
        top.addWidget(slot_lbl)
        top.addStretch(1)
        id_lbl = QLabel(f"ID {ident}")
        id_lbl.setObjectName("SlotId")
        top.addWidget(id_lbl)
        v.addLayout(top)

        it = self.by_id.get(ident)
        name_text = it["name_cn"] if it else f"未知灵俑 {ident}"
        pm = self.main.icon_pixmap(ident, 44) if it else None
        if pm is not None:
            nrow = QHBoxLayout()
            nrow.setSpacing(9)
            icon_lbl = QLabel()
            icon_lbl.setObjectName("SlotIcon")
            icon_lbl.setFixedSize(44, 44)
            icon_lbl.setPixmap(pm)
            icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nrow.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            name_lbl = QLabel(name_text)
            name_lbl.setObjectName("SlotName")
            name_lbl.setWordWrap(True)
            nrow.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
            v.addLayout(nrow)
        else:
            name_lbl = QLabel(name_text)
            name_lbl.setObjectName("SlotName")
            v.addWidget(name_lbl)

        tags = QHBoxLayout()
        tags.setSpacing(6)
        cat = it.get("category", "base") if it else "other"
        tag = QLabel(it.get("category_label", "未知") if it else "不在数据库")
        tag.setStyleSheet(
            f"background:{CAT_BG.get(cat, C_ROW_LINE)}; color:{CAT_COLORS.get(cat, C_FAINT)};"
            f" border-radius:4px; padding:2px 8px; font-size:12px; font-weight:600;"
        )
        tags.addWidget(tag)
        if str(ident) in self.data.xcp:
            warn = QLabel("含旧成长 → 清除")
            warn.setObjectName("SlotWarn")
            warn.setToolTip(save.describe_xcp(self.data.xcp, ident) or "保存时会清除该灵俑的成长记录")
            tags.addWidget(warn)
        tags.addStretch(1)
        v.addLayout(tags)

        desc = (it.get("desc_cn") or "") if it else ""
        dl = MultiLineLabel(desc or "（官方词条里没有效果描述）", lines=2, color=C_MUTED if desc else C_FAINT, pt=9)
        v.addWidget(dl)
        v.addStretch(1)
        hint = QLabel("点击：替换 / 删除")
        hint.setObjectName("SlotHint")
        v.addWidget(hint)
        card.clicked.connect(lambda i=idx: self._on_slot_clicked(i))
        return card

    # ---------------- 交互 ----------------
    def _on_slot_clicked(self, idx: int):
        if self.draft is None:
            return
        if not self._editable:
            dialogs.warn(self, "当前为只读", self._lock_reason or "当前存档不可编辑")
            return
        states = self.draft.slot_state()
        ident = states[idx] if idx < len(states) else None
        if ident is None:
            self._pick_add()
            return
        it = self.by_id.get(ident)
        menu = QMenu(self)
        a_rep = menu.addAction("替换为其它灵俑…")
        a_del = menu.addAction("删除该灵俑")
        a_view = menu.addAction("查看完整效果")
        act = menu.exec(QCursor.pos())
        if act == a_rep:
            self._pick_replace(ident, it)
        elif act == a_del:
            self._apply_op(lambda: self.draft.remove(ident), f"已加入草稿：删除 {self.draft.label(ident)}")
        elif act == a_view and it is not None:
            dialogs.show_rich(self, "灵俑效果", _item_html(it))

    def _pick_add(self):
        it = LingYongPicker.pick(self, self.base_items, self.draft.owned_map(), mode="add", icons=self.main.icon)
        if it is None:
            return
        self._apply_op(lambda: self.draft.add(it["id"]), f"已加入草稿：添加 {it['id']} {it['name_cn']}")

    def _pick_replace(self, old_id: int, old_item: dict | None):
        it = LingYongPicker.pick(self, self.base_items, self.draft.owned_map(), mode="replace",
                                 old_item=old_item, icons=self.main.icon)
        if it is None:
            return
        old_name = self.draft.label(old_id)
        self._apply_op(
            lambda: self.draft.replace(old_id, it["id"]),
            f"已加入草稿：{old_name} → {it['id']} {it['name_cn']}",
        )

    def _apply_op(self, fn, ok_msg: str):
        try:
            fn()
        except save.SaveError as exc:
            dialogs.warn(self, "无法执行", str(exc))
            return
        self.msg_label.setText(ok_msg)
        self._render_grid()
        self._refresh_pending()

    # ---------------- 牌面绑定渲染与交互 ----------------
    def _clear_bind_grid(self):
        while self.bind_grid.count():
            item = self.bind_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_bindings(self):
        self._clear_bind_grid()
        if self.draft is None or not self.data.bindings_valid:
            holder = QLabel("读取存档后，这里会按牌面显示附着的牌灵 / 宝牌；点击卡片可替换或移除。")
            holder.setObjectName("Hint")
            holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            holder.setMinimumHeight(96)
            self.bind_grid.addWidget(holder, 0, 0)
            self.bind_grid.setColumnStretch(0, 1)
            self.btn_add_bind.setEnabled(False)
            return
        self.btn_add_bind.setEnabled(bool(self._editable and self.baoling_by_id))
        bindings = self.draft.bindings
        if not bindings:
            holder = QLabel("当前存档没有牌面绑定；点右上「添加绑定」给一种牌面附着牌灵或宝牌。")
            holder.setObjectName("Hint")
            holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            holder.setMinimumHeight(96)
            self.bind_grid.addWidget(holder, 0, 0)
            self.bind_grid.setColumnStretch(0, 1)
            return
        cols = 4 if len(bindings) >= 7 else (3 if len(bindings) >= 4 else max(1, len(bindings)))
        for i, entry in enumerate(bindings):
            self.bind_grid.addWidget(self._build_bind_card(entry), i // cols, i % cols, Qt.AlignmentFlag.AlignTop)
        for c in range(cols):
            self.bind_grid.setColumnStretch(c, 1)
        rows = (len(bindings) + cols - 1) // cols
        for r in range(rows):
            self.bind_grid.setRowStretch(r, 0)
        self.bind_grid.setRowStretch(rows, 1)

    def _build_bind_card(self, entry: dict) -> SlotCard:
        pm = entry.get("PaiMian") or {}
        key = save.pai_mian_key(pm)
        ling_id, bao_id = int(entry.get("LingId") or 0), int(entry.get("BaoId") or 0)
        ident = ling_id or bao_id
        is_spirit = bool(ling_id)
        it = self.baoling_by_id.get(ident)
        card = SlotCard()
        card.setObjectName("SlotCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        pm_lbl = QLabel(save.pai_mian_name(pm))
        pm_lbl.setObjectName("SlotIndex")
        top.addWidget(pm_lbl, 1)
        id_lbl = QLabel(f"{'牌灵' if is_spirit else '宝牌'} {ident or '—'}")
        id_lbl.setObjectName("SlotId")
        top.addWidget(id_lbl)
        v.addLayout(top)

        name_lbl = QLabel(it.get("name_cn", "") if it else (f"未知 ID {ident}" if ident else "未绑定"))
        name_lbl.setObjectName("SlotName")
        v.addWidget(name_lbl)

        tags = QHBoxLayout()
        tags.setSpacing(6)
        tag = QLabel("牌灵" if is_spirit else "宝牌")
        col = C_ACCENT if is_spirit else C_WARN
        tag.setStyleSheet(
            f"background:{C_ACCENT_SOFT if is_spirit else C_ROW_LINE}; color:{col};"
            " border-radius:4px; padding:2px 8px; font-size:12px; font-weight:600;"
        )
        tags.addWidget(tag)
        tags.addStretch(1)
        v.addLayout(tags)

        desc = (it.get("desc_cn") or "") if it else ""
        dl = MultiLineLabel(desc or "（数据库里没有这条的效果描述）", lines=2,
                            color=C_MUTED if desc else C_FAINT, pt=9)
        v.addWidget(dl)
        v.addStretch(1)
        hint = QLabel("点击：替换 / 移除" if self._editable else "只读")
        hint.setObjectName("SlotHint")
        v.addWidget(hint)
        card.clicked.connect(lambda k=key: self._on_bind_clicked(k))
        return card

    def _on_bind_clicked(self, key: str):
        if self.draft is None or not self._editable:
            return
        entry = next((e for e in self.draft.bindings if save.pai_mian_key(e.get("PaiMian")) == key), None)
        if entry is None:
            return
        pm_name = save.pai_mian_name(entry.get("PaiMian"))
        ident = int(entry.get("LingId") or 0) or int(entry.get("BaoId") or 0)
        it = self.baoling_by_id.get(ident)
        menu = QMenu(self)
        a_rep = menu.addAction("替换牌灵 / 宝牌")
        a_del = menu.addAction("移除绑定")
        a_view = menu.addAction("查看完整效果")
        act = menu.exec(QCursor.pos())
        if act == a_rep:
            self._pick_bind_replace(key, entry)
        elif act == a_del:
            self._apply_op(lambda: self.draft.remove_binding(key), f"已加入草稿：移除 {pm_name} 的绑定")
        elif act == a_view and it is not None:
            dialogs.show_rich(self, it.get("name_cn", "牌灵效果"), _item_html(it))

    def _apply_baoling_choice(self, pm: dict, it: dict, label: str):
        ling_id = int(it["id"]) if _is_pailing(it) else 0
        bao_id = 0 if ling_id else int(it["id"])
        kind = "牌灵" if ling_id else "宝牌"
        self._apply_op(
            lambda: self.draft.set_binding(pm, ling_id=ling_id, bao_id=bao_id),
            f"已加入草稿：{label} 绑定{kind} {it.get('name_cn', '')}（{it['id']}）",
        )

    def _pick_bind_replace(self, key: str, entry: dict):
        pm = entry.get("PaiMian") or save.parse_pai_mian_key(key)
        it = BaoLingPicker.pick(self, list(self.baoling_by_id.values()),
                                title="选择要替换成的牌灵 / 宝牌")
        if it is not None:
            self._apply_baoling_choice(pm, it, save.pai_mian_name(pm))

    def _on_add_binding(self):
        if self.draft is None or not self._editable:
            dialogs.warn(self, "当前为只读", self._lock_reason or "当前存档不可编辑")
            return
        if not self.baoling_by_id:
            dialogs.info(self, "尚未载入数据库", "请先到「数据库」页点「更新数据库」，再回来选择牌灵。")
            return
        used = {save.pai_mian_key(e.get("PaiMian")) for e in self.draft.bindings}
        if len(used) >= 34:
            dialogs.warn(self, "牌面已绑满", "全部 34 种牌面都已有绑定，请先替换或移除一条。")
            return
        pm = PaiMianPicker.pick(self, used)
        if pm is None:
            return
        it = BaoLingPicker.pick(self, list(self.baoling_by_id.values()),
                                title="选择要附上的牌灵 / 宝牌")
        if it is not None:
            self._apply_baoling_choice(pm, it, save.pai_mian_name(pm))

    def _refresh_pending(self):
        self._render_bindings()
        dirty = bool(self.draft is not None and self.draft.dirty)
        typing = self._has_uncommitted()
        if dirty:
            lines = self.draft.preview_lines()
            text = f"未保存的更改（{len(lines)} 项）：" + "；".join(lines)
            if typing:
                text += "（输入框里还有未确认的内容）"
            short = text if len(text) <= 96 else text[:94] + "…"
            self.pending_label.setText(short)
            self.pending_label.setToolTip(text)
        elif typing:
            self.pending_label.setText("输入框里有未确认的改动 · 按回车、点空白处或直接点「保存到存档」生效")
            self.pending_label.setToolTip("")
        else:
            self.pending_label.setText("未保存的更改：0 项 · 改动先进入草稿，点「保存到存档」才会写入")
            self.pending_label.setToolTip("")
        self.btn_undo.setEnabled(bool(self.draft is not None and self.draft.can_undo()))
        self.btn_discard.setEnabled(bool(dirty or typing))
        self.btn_save.setEnabled(bool((dirty or typing) and self._editable))
        for b in (self.btn_undo, self.btn_discard, self.btn_save):
            b.style().unpolish(b)
            b.style().polish(b)
            b.update()

    # ---------------- 顶栏按钮 ----------------
    def _on_choose_db(self):
        start = str(Path(self.db_path).parent) if self.db_path else str(Path.home())
        f, _ = QFileDialog.getOpenFileName(self, "选择存档 game.db", start, "存档 (*.db);;所有文件 (*)")
        if not f:
            return
        self.db_path = Path(f)
        self.main._save_config(save_db=str(self.db_path))
        self.reload()

    def _on_refresh(self):
        if self.draft is not None and self.draft.dirty:
            ok = dialogs.ask(
                self, "重新读取存档",
                "当前有未保存的更改，刷新会丢弃这些改动。\n确认重新读取存档？",
            )
            if not ok:
                return
        self.reload()
        self.msg_label.setText("已重新读取存档")

    def _on_undo(self):
        if self.draft is not None and self.draft.undo():
            self.msg_label.setText("已撤销上一步")
            self._sync_stats()
            self._render_grid()
            self._refresh_pending()

    def _on_discard(self):
        if self.draft is None or not (self.draft.dirty or self._has_uncommitted()):
            return
        ok = dialogs.ask(
            self, "放弃更改",
            "放弃全部未保存的更改，恢复为存档当前的内容？",
        )
        if not ok:
            return
        self.draft.discard()
        self.msg_label.setText("已放弃全部未保存的更改")
        self._sync_stats()
        self._render_grid()
        self._refresh_pending()

    def _on_save(self):
        if self.draft is None or self.data is None:
            return
        if not self._editable:
            dialogs.warn(self, "当前为只读", self._lock_reason or "当前存档不可保存")
            return
        # 先把输入框里尚未失焦提交的内容写进草稿
        if not self._commit_all():
            return
        if not self.draft.dirty:
            self.msg_label.setText("没有需要保存的更改")
            self._refresh_pending()
            return
        lines = self.draft.preview_lines()
        meta_lines = self.draft.meta_preview_lines()
        cleared = self.draft.xcp_cleared()
        parts = ["将把以下更改写入存档：", ""]
        parts += [f"  · {l}" for l in lines]
        if meta_lines:
            parts += [
                "",
                "⚠ 其中包含【局外数值】（修为 / 精魄），会改变局外养成进度，下一步还会再确认一次：",
                "  " + "；".join(meta_lines),
            ]
        if cleared:
            parts += ["", "会清除这些灵俑的旧成长记录（换上的灵俑将没有任何成长，等同新灵俑）：",
                      "  " + "、".join(self.draft.label(i) for i in cleared)]
        parts += ["", "保存前会自动备份当前存档；保存后可在「备份与还原」中回滚。", "确认写入？"]

        ok = dialogs.ask(
            self, "确认保存到存档", "\n".join(parts),
            yes_label="保存到存档", no_label="取消", tone="question",
        )
        if not ok:
            return

        # 涉及局外数值：二次确认，防止误触
        if meta_lines:
            ok2 = dialogs.ask(
                self, "二次确认：修改局外数值",
                "即将把以下【局外数值】写入存档：\n\n  " + "\n  ".join(meta_lines) +
                "\n\n修为 / 精魄 属于局外成长货币，会改变天赋与角色技能的养成进度，也可能顺带满足成就条件。\n"
                "写入后仍可通过备份还原。\n\n确认修改局外数值？",
                yes_label="确认修改局外数值", no_label="取消", tone="warning",
            )
            if not ok2:
                self.msg_label.setText("已取消：未写入局外数值")
                return

        try:
            res = save.apply_draft(self.data, self.draft, self.main.root / "backups", log=self.main._log)
        except save.SaveStale as exc:
            dialogs.warn(self, "存档已被更新", str(exc))
            self.reload()
            return
        except save.SaveError as exc:
            dialogs.error(self, "保存失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            dialogs.error(self, "保存失败", f"发生未预期的错误：{exc}")
            return
        self.reload()
        self.msg_label.setText(f"已保存到存档 · 备份 {Path(res['backup']).name}")
        dialogs.success(
            self, "已保存",
            f"已写入存档，共 {len(lines)} 项改动。",
            facts=[
                ("备份文件", Path(res["backup"]).name),
                ("后续操作", "请进入游戏确认数值与灵俑栏；如需回滚，可点「备份与还原」选择这个备份。"),
            ],
        )

    def _on_backup(self):
        bk = self.main.root / "backups"
        if not self.db_path or not Path(self.db_path).exists():
            dialogs.info(self, "未找到存档", "请先定位存档 game.db。")
            return
        dlg = BackupDialog(self, bk, self.db_path)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_file:
            return
        f = Path(dlg.selected_file)
        ok = dialogs.ask(
            self, "确认还原",
            f"将把存档还原到备份：\n{f.name}\n（{dlg.selected_info}）\n\n"
            "还原前会自动备份当前状态；游戏必须已关闭。\n确认还原？",
        )
        if not ok:
            return
        try:
            res = save.restore_backup(self.db_path, f, bk, log=self.main._log)
        except save.SaveError as exc:
            dialogs.error(self, "还原失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            dialogs.error(self, "还原失败", f"发生未预期的错误：{exc}")
            return
        self.reload()
        self.msg_label.setText(f"已还原到备份 {f.name}")
        dialogs.success(
            self, "已还原",
            f"存档已还原到备份：{f.name}",
            facts=[("还原前的状态备份", Path(res["pre_restore"]).name)],
        )
