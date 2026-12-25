# -*- coding: utf-8 -*-
"""统一风格的轻量弹窗（替代系统默认 QMessageBox，纯外观层，不含业务逻辑）。

用法：
- info / warn / error(parent, title, text, facts=None)  提示类弹窗
- ask(parent, title, text, yes_label="是", no_label="否", tone="question", danger_ok=False) -> bool
  确认类弹窗，默认焦点在「否 / 取消」按钮上，防止误触回车确认
- show_rich(parent, title, html, width=560)  富文本查看弹窗（如灵俑完整效果）

只改外观与交互样式：标题、正文文案与原 QMessageBox 保持一致。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton, QWidget,
)

from .theme import PALETTE as P


def _badge_pixmap(tone: str, size: int = 80) -> QPixmap:
    """绘制圆角方形图标徽标（2 倍像素密度保证清晰）。"""
    styles = {
        "success": (P["accent_soft"], P["accent"], "check"),
        "question": (P["accent_soft"], P["accent"], "?"),
        "warning": ("#FBF2E3", P["warn"], "!"),
        "danger": ("#FBEAEA", P["danger"], "!"),
        "info": ("#EEF2F1", P["muted"], "i"),
    }
    bg, fg, glyph = styles.get(tone, styles["info"])
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 40.0  # 以 40×40 逻辑坐标系绘制
    p.scale(s, s)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(bg))
    p.drawRoundedRect(QRectF(0, 0, 40, 40), 10, 10)
    if glyph == "check":
        pen = QPen(QColor(fg), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(QPolygonF([QPointF(12, 20.5), QPointF(17.5, 26), QPointF(28.5, 14.5)]))
    else:
        f = QFont("Segoe UI")
        f.setPixelSize(22 if glyph != "i" else 20)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(fg))
        p.drawText(QRectF(0, 0, 40, 40), Qt.AlignmentFlag.AlignCenter, glyph)
    p.end()
    return pm


class MsgDialog(QDialog):
    """白底圆角卡片式弹窗：图标徽标 + 标题 + 正文 + 可选信息块 + 右下按钮组。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "",
        text: str = "",
        *,
        tone: str = "info",
        facts: list[tuple[str, str]] | None = None,
        buttons: list[tuple[str, str]] | None = None,  # [(label, "primary"|"ghost"|"danger")]
        default_index: int | None = None,
        rich: bool = False,
        min_width: int = 420,
    ):
        super().__init__(parent)
        self.setWindowTitle(title or "提示")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setModal(True)
        self.clicked_index: int | None = None
        self.setObjectName("MsgDialog")
        self.setMinimumWidth(min_width)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(16)

        # 顶行：徽标 + 标题
        head = QHBoxLayout()
        head.setSpacing(14)
        badge = QLabel()
        badge.setObjectName("MsgBadge")
        badge.setPixmap(_badge_pixmap(tone, 80))
        badge.setFixedSize(40, 40)
        badge.setScaledContents(True)
        head.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

        title_lab = QLabel(title or "提示")
        title_lab.setObjectName("MsgTitle")
        title_lab.setWordWrap(True)
        head.addWidget(title_lab, 1, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(head)

        # 正文
        if text:
            body = QLabel(text)
            body.setObjectName("MsgBody")
            body.setWordWrap(True)
            body.setMinimumWidth(0)
            body.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(body)

        # 可选信息块（浅灰底卡片：键值两行或多行，例如备份文件名）
        if facts:
            card = QFrame()
            card.setObjectName("MsgInfoCard")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(14, 12, 14, 12)
            cv.setSpacing(8)
            for k, v in facts:
                row = QVBoxLayout()
                row.setSpacing(2)
                kl = QLabel(str(k))
                kl.setObjectName("MsgFactKey")
                vl = QLabel(str(v))
                vl.setObjectName("MsgFactVal")
                vl.setWordWrap(True)
                vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                row.addWidget(kl)
                row.addWidget(vl)
                cv.addLayout(row)
            lay.addWidget(card)

        # 底部按钮（右对齐；默认按钮为 default_index 指定的安全项）
        foot = QHBoxLayout()
        foot.setSpacing(10)
        foot.addStretch(1)
        if not buttons:
            buttons = [("好的", "primary")]
        default_index = (len(buttons) - 1) if default_index is None else default_index
        for i, (label, kind) in enumerate(buttons):
            b = QPushButton(label)
            b.setObjectName({"primary": "DlgPrimary", "danger": "DlgDanger"}.get(kind, "DlgGhost"))
            b.setFixedHeight(38)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setDefault(i == default_index)
            b.clicked.connect(lambda _checked=False, idx=i: self._pick(idx))
            foot.addWidget(b)
        lay.addLayout(foot)

    def _pick(self, idx: int):
        self.clicked_index = idx
        self.accept()

    def exec(self) -> int:
        self.adjustSize()
        # 限制最大宽度，避免超长文件名把弹窗撑得太宽
        if self.width() > 620:
            self.setFixedWidth(620)
        return super().exec()


def info(parent: QWidget | None, title: str, text: str, facts: list[tuple[str, str]] | None = None) -> None:
    MsgDialog(parent, title, text, tone="success" if title.startswith(("已", "成功")) else "info", facts=facts).exec()


def success(parent: QWidget | None, title: str, text: str, facts: list[tuple[str, str]] | None = None) -> None:
    MsgDialog(parent, title, text, tone="success", facts=facts).exec()


def warn(parent: QWidget | None, title: str, text: str) -> None:
    MsgDialog(parent, title, text, tone="warning").exec()


def error(parent: QWidget | None, title: str, text: str) -> None:
    MsgDialog(parent, title, text, tone="danger").exec()


def ask(
    parent: QWidget | None,
    title: str,
    text: str,
    yes_label: str = "是",
    no_label: str = "否",
    *,
    tone: str = "question",
    danger_ok: bool = False,
) -> bool:
    """二选一确认，返回 True 表示点了确认按钮；默认焦点在取消侧。"""
    ok_kind = "danger" if danger_ok else "primary"
    dlg = MsgDialog(
        parent, title, text, tone=tone,
        buttons=[(yes_label, ok_kind), (no_label, "ghost")],
        default_index=1,
    )
    dlg.exec()
    return dlg.clicked_index == 0


def show_rich(parent: QWidget | None, title: str, html: str, min_width: int = 520) -> None:
    MsgDialog(parent, title, html, tone="info", rich=True, min_width=min_width).exec()
