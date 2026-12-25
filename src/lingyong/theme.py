# -*- coding: utf-8 -*-
"""界面主题：全部 QSS 集中在这里（PALETTE 常量 + Template 拼接）。

做外观美化时，优先只改本文件（必要时再动 ui.py / save_ui.py 的纯视觉布局）。
- 由 ui.py 的 run_gui() 通过 app.setStyleSheet(QSS) 统一应用；
- 选中态/禁用态等重绘由控件调用 style().unpolish()+polish()+update() 触发；
- 视觉方向「墨玉牌桌 · 顶部导航」：冷调纸灰台面 + 白瓷大面板；顶部横排导航
  （牌印小标 + 标题 + 下划线页签 NavTab）；设置项 / 路径行 / 数值项平面化
  （靠对齐与 1px 细线分区），不层层套卡；圆角分级（大面板 12 / 控件与小槽位 8 /
  徽标 4–6），无阴影、无紫色系。
- 主要 objectName（与 QSS 选择器一一对应，不可改名）：
  Root / TitleMark / Title / Subtitle / Pill / NavBar
  Card（可用动态属性 tone="plain" 转为无框分区）/ SectionTitle / Hint / Footer
  NavTab（顶部横排导航）  KindTab / SubTab / KindBar（数据库类别标签与灵俑子类筛选）
  StatBand / Stat（统计读数带）  StatValue / StatCaption
  InfoTile（pos="first" 去左边线）/ InfoCap / InfoValue / InfoSub / DiffRules（难度规则）
  StatCard / StatCardLocked / StatName / StatCur / StatEdit / Mini（平面数值行）
  MetaCard / GroupTag / GroupTagOn / MetaToggle（局外数值区）  FoldToggle（更多设置折叠）
  SlotCard / SlotEmpty / SlotIndex / SlotId / SlotIcon / SlotName / SlotWarn / SlotHint / EmptyPlus / EmptyHint
  PendingBar / PendingLabel / Primary / Ghost / Link（按钮）
  Table / Detail / DetailBody / Progress / Log / CacheHint / CacheHintStale / DirState / DirStateBad
- 字号下限 12px；所有间距取 4 的倍数。
"""
from __future__ import annotations

from string import Template

PALETTE = {
    "bg": "#F3F5F4",
    "card": "#FFFFFF",
    "border": "#E1E7E4",
    "row_line": "#EDF1EF",
    "text": "#14211F",
    "muted": "#5D6D69",
    "faint": "#8A9994",
    "accent": "#0F766E",
    "accent_hover": "#0A5E57",
    "accent_soft": "#E7F3F0",
    "accent_line": "#BFE0D9",
    "warn": "#B45309",
    "danger": "#B91C1C",
    "border_strong": "#C9D4D0",
}

FONT_STACK = '"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif'

QSS = Template("""
* { font-family: __FONT__; }
QWidget#Root { background: $bg; }
QLabel#Title { font-size: 26px; font-weight: 700; color: $text; }
QLabel#Subtitle { font-size: 12px; color: $muted; }

/* 顶部横排导航：与类别 KindTab 统一为文字 + 底部 2px 指示线 */
QFrame#NavBar { background: transparent; border: none; border-bottom: 1px solid $border; }
QPushButton#NavTab { background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 8px 4px; font-size: 15px; font-weight: 600; color: $muted; }
QPushButton#NavTab:hover { color: $accent; background: transparent; }
QPushButton#NavTab:checked { color: $accent; border-bottom: 2px solid $accent; }
QLabel#Pill { background: $card; color: $muted; border: 1px solid $border; border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }

/* 面板与去卡片化的平面分区 */
QFrame#Card { background: $card; border: 1px solid $border; border-radius: 12px; }
QFrame#Card[tone="plain"] { background: transparent; border: none; border-radius: 0; }
QFrame#Card[tone="soft"] { background: $accent_soft; border: none; border-radius: 8px; }
QFrame#StatBand { background: $card; border: 1px solid $border; border-radius: 12px; }
QFrame#Stat { background: transparent; border: none; border-right: 1px solid $row_line; border-radius: 0; }
QFrame#Stat[pos="last"] { border-right: none; }
QFrame#Detail { background: $accent_soft; border: none; border-left: 3px solid $accent; border-radius: 4px; }
QTextBrowser#DetailBody { background: transparent; border: none; }

QLabel#SectionTitle { font-size: 16px; font-weight: 600; color: $text; }
QLabel#Hint { color: $muted; font-size: 12px; }
QLabel#Status { color: $muted; font-size: 12px; }
QLabel#StatusError { color: $danger; font-size: 12px; font-weight: 600; }
QLabel#StatValue { font-size: 28px; font-weight: 700; color: $text; }
QLabel#StatCaption { font-size: 12px; color: $muted; }
QLabel#Footer { color: $faint; font-size: 12px; }
QLabel#CacheHint { color: $muted; font-size: 12px; }
QLabel#CacheHintStale { color: $warn; font-size: 12px; font-weight: 600; }
QLabel#DirState { font-size: 12px; color: $accent; font-weight: 600; }
QLabel#DirStateBad { font-size: 12px; color: $warn; font-weight: 600; }

/* 输入与按钮（圆角 8，1px 描边分层，无阴影） */
QLineEdit { background: $card; border: 1px solid $border; border-radius: 8px; padding: 8px 12px; color: $text; font-size: 14px; selection-background-color: $accent_soft; selection-color: $text; }
QLineEdit:focus { border: 1px solid $accent; background: $card; }
QLineEdit:disabled { color: $muted; background: $bg; }
QLineEdit[readOnly="true"] { background: $bg; color: $muted; }
QLineEdit[readOnly="true"]:focus { border-color: $border; }
QPushButton#Primary { background: $accent; color: $card; border: none; border-radius: 8px; padding: 10px 24px; font-size: 14px; font-weight: 600; }
QPushButton#Primary:hover { background: $accent_hover; }
QPushButton#Primary:pressed { background: $accent_hover; }
QPushButton#Primary:disabled { background: $border; color: $faint; }

/* 统一弹窗（dialogs.py） */
QDialog#MsgDialog { background: $card; }
QDialog#MsgDialog QLabel { background: transparent; }
QLabel#MsgTitle { font-size: 17px; font-weight: 700; color: $text; }
QLabel#MsgBody { font-size: 14px; color: $muted; line-height: 1.5; }
QFrame#MsgInfoCard { background: #F6F8F7; border: 1px solid $border; border-radius: 8px; }
QLabel#MsgFactKey { font-size: 12px; font-weight: 600; color: $faint; }
QLabel#MsgFactVal { font-size: 13px; font-weight: 600; color: $text; }
QPushButton#DlgPrimary { background: $accent; color: #FFFFFF; border: none; border-radius: 8px; padding: 8px 20px; font-size: 14px; font-weight: 600; }
QPushButton#DlgPrimary:hover { background: $accent_hover; }
QPushButton#DlgPrimary:default { border: 1px solid $accent_hover; }
QPushButton#DlgDanger { background: $danger; color: #FFFFFF; border: none; border-radius: 8px; padding: 8px 20px; font-size: 14px; font-weight: 600; }
QPushButton#DlgDanger:hover { background: #991B1B; }
QPushButton#DlgGhost { background: $card; color: $text; border: 1px solid $border_strong; border-radius: 8px; padding: 8px 20px; font-size: 14px; font-weight: 600; }
QPushButton#DlgGhost:default { border: 1px solid $border_strong; }
QPushButton#DlgGhost:hover { background: $row_line; }
QPushButton#Ghost { background: $card; color: $text; border: 1px solid $border; border-radius: 8px; padding: 8px 16px; font-size: 14px; font-weight: 600; }
QPushButton#Ghost:hover { border-color: $accent; color: $accent; background: $card; }
QPushButton#Ghost:pressed { background: $accent_soft; }
QPushButton#Ghost:disabled { color: $faint; border-color: $border; background: $bg; }
QPushButton#Link { background: transparent; border: none; color: $accent; font-size: 12px; font-weight: 600; padding: 4px 8px; border-radius: 4px; }
QPushButton#Link:hover { color: $accent_hover; background: $accent_soft; }
QPushButton#Link:disabled { color: $faint; background: transparent; }

QProgressBar#Progress { background: $row_line; border: none; border-radius: 4px; }
QProgressBar#Progress::chunk { background: $accent; border-radius: 4px; }
QCheckBox { color: $muted; font-size: 12px; spacing: 6px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid $border_strong; background: $card; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }

/* 表格：透明表头 + 细行线 + 浅玉选中 */
QTableWidget#Table { background: $card; border: none; gridline-color: transparent; color: $text; font-size: 14px; outline: 0; alternate-background-color: #FAFBFB; }
QTableWidget#Table::item { border-bottom: 1px solid $row_line; padding: 0 12px; }
QTableWidget#Table::item:selected { background: $accent_soft; color: $accent; }
QHeaderView { background: $card; border: none; }
QHeaderView::section { background: $card; color: $muted; border: none; border-bottom: 1px solid $border; padding: 10px 12px; font-size: 12px; font-weight: 600; }
QTableCornerButton::section { background: $card; border: none; }
QPlainTextEdit#Log { background: $card; border: 1px solid $border; border-radius: 8px; color: $muted; font-size: 12px; padding: 8px; }

QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: $faint; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border_strong; border-radius: 4px; min-width: 32px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

/* 数据库类别标签与子类筛选 */
QFrame#KindBar { background: transparent; border: none; border-bottom: 1px solid $border; }
QPushButton#KindTab { background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 12px 8px; font-size: 14px; font-weight: 600; color: $muted; }
QPushButton#KindTab:hover { color: $accent; }
QPushButton#KindTab:checked { color: $accent; border-bottom: 2px solid $accent; }
QPushButton#SubTab { background: $card; border: 1px solid $border; border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: 600; color: $muted; }
QPushButton#SubTab:hover { color: $accent; border-color: $accent; }
QPushButton#SubTab:checked { background: $accent_soft; color: $accent; border-color: $accent_line; }
QLabel#DiffRules { font-size: 12px; color: $text; background: transparent; }

/* 灵俑栏槽位（小单元圆角 8，非卡片大圆角） */
QLabel#SlotIcon { background: $bg; border: 1px solid $border; border-radius: 8px; }
QFrame#SlotCard { background: $card; border: 1px solid $border; border-radius: 8px; }
QFrame#SlotCard:hover { border: 1px solid $accent; background: $card; }
QFrame#SlotEmpty { background: $bg; border: 1px dashed $border_strong; border-radius: 8px; }
QFrame#SlotEmpty:hover { border: 1px dashed $accent; background: $accent_soft; }
QLabel#SlotIndex { color: $faint; font-size: 12px; font-weight: 600; }
QLabel#SlotId { background: $row_line; color: $muted; border-radius: 4px; padding: 1px 6px; font-size: 12px; font-weight: 600; }
QLabel#SlotName { font-size: 15px; font-weight: 600; color: $text; }
QLabel#SlotWarn { background: #FBF3E8; color: $warn; border-radius: 4px; padding: 1px 6px; font-size: 12px; font-weight: 600; }
QLabel#SlotHint { color: $faint; font-size: 12px; }
QLabel#EmptyPlus { color: $accent; font-size: 15px; font-weight: 600; }
QLabel#EmptyHint { color: $faint; font-size: 12px; }

/* 底部保存栏与弹窗 */
QFrame#PendingBar { background: $card; border: 1px solid $border; border-radius: 12px; }
QLabel#PendingLabel { color: $text; font-size: 12px; font-weight: 600; }
QDialog#Picker { background: $bg; }
QScrollArea#SlotScroll { background: transparent; border: none; }
QWidget#SlotHost { background: transparent; }
QWidget#PageTable { background: transparent; }

/* 平面数值行：不套卡片框，靠行分隔线对齐 */
QFrame#StatCard { background: transparent; border: none; border-bottom: 1px solid $row_line; border-radius: 0; }
QFrame#StatCardLocked { background: transparent; border: none; border-bottom: 1px solid $row_line; border-radius: 0; }
QFrame#MetaCard { background: $accent_soft; border: 1px solid $accent_line; border-left: 4px solid $accent; border-radius: 12px; }
QFrame#MetaCard QFrame#StatCard, QFrame#MetaCard QFrame#StatCardLocked { border-bottom: 1px solid $accent_line; }
QLabel#StatName { font-size: 14px; font-weight: 600; color: $text; }
QLabel#StatCur { font-size: 12px; color: $muted; }
QLineEdit#StatEdit { background: $card; border: 1px solid $border; border-radius: 8px; padding: 6px 12px; font-size: 14px; font-weight: 600; color: $text; }
QLineEdit#StatEdit:focus { border: 1px solid $accent; }
QLineEdit#StatEdit:disabled { background: $bg; color: $muted; }
QFrame#MetaCard QLineEdit#StatEdit:disabled { background: $card; }
QPushButton#Mini { background: $card; color: $text; border: 1px solid $border; border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600; }
QPushButton#Mini:hover { border-color: $accent; color: $accent; background: $card; }
QPushButton#Mini:disabled { color: $faint; border-color: $border; background: $bg; }

/* 徽标与开关（小方角 4–6px，去掉 999 胶囊） */
QLabel#GroupTag { background: $card; color: $muted; border-radius: 4px; padding: 2px 8px; font-size: 12px; font-weight: 600; }
QLabel#GroupTagOn { background: $accent; color: $card; border-radius: 4px; padding: 2px 8px; font-size: 12px; font-weight: 600; }
QPushButton#MetaToggle { background: $card; color: $accent; border: 1px solid $accent_line; border-radius: 8px; padding: 6px 14px; font-size: 12px; font-weight: 600; }
QPushButton#MetaToggle:hover { background: $card; border-color: $accent; }
QPushButton#MetaToggle:checked { background: $accent; color: $card; border-color: $accent; }
QPushButton#MetaToggle:disabled { color: $faint; border-color: $border; background: $bg; }
QPushButton#FoldToggle { background: transparent; border: none; color: $text; font-size: 16px; font-weight: 600; padding: 4px 0; }
QPushButton#FoldToggle:hover { color: $accent; }

/* 存档概览：无框三栏读数 + 左分隔线 */
QFrame#InfoTile { background: transparent; border: none; border-left: 1px solid $border; border-radius: 0; }
QFrame#InfoTile[pos="first"] { border-left: none; }
QLabel#InfoCap { font-size: 12px; color: $muted; font-weight: 600; }
QLabel#InfoValue { font-size: 20px; font-weight: 600; color: $text; }
QLabel#InfoSub { font-size: 12px; color: $muted; }
""".replace("__FONT__", FONT_STACK)).substitute(PALETTE)
