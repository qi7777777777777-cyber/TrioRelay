import os
import sys
import threading
import time
from pathlib import Path
from inspector import Evidence, Differences
import json
import re
from html import escape
from PySide6.QtWidgets import *
from PySide6.QtCore import (
    Qt,
    QLockFile,
    Signal,
    QEvent,
    QLibraryInfo,
    QRect,
    QSize,
    QTimer,
    QTranslator,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
import workflow as w
import conversation

INK, SOFT, LINE, ACCENT = "#1b2530", "#5a6673", "#dce1e6", "#17645f"
# 色调: (文字, 底色)
TONES = {
    "run": ("#17645f", "#dcefec"),
    "ok": ("#23693b", "#e0f1e4"),
    "warn": ("#8a5200", "#fbeed6"),
    "bad": ("#a8322a", "#fae5e2"),
    "idle": ("#5a6673", "#e9edf0"),
    "demo": ("#3b5487", "#e4eaf6"),
    "live": ("#8f4300", "#fde7d3"),
}
STAGES = [("Codex", "实施任务"), ("Gemini", "独立检查"), ("Claude", "复核结果")]
AGENTS = {"codex": 0, "antigravity": 1, "claude": 2}
FINAL = ("无进展", "测试失败", "待人工验收", "通过", "达到上限", "遇阻", "重复意见")
RESUMABLE = ("等待超时", "已暂停", "需核查", "待运行", "运行中")
STATUS_TONE = {
    "等待超时": "warn",
    "无进展": "warn",
    "测试失败": "bad",
    "待人工验收": "warn",
    "通过": "ok",
    "演示完成": "ok",
    "运行中": "run",
    "遇阻": "bad",
    "需核查": "bad",
    "达到上限": "warn",
    "重复意见": "warn",
    "已暂停": "warn",
    "已中断": "warn",
    "历史待核对": "warn",
}

STYLE = f"""
* {{font-family:'Microsoft YaHei UI','Microsoft YaHei','Segoe UI';font-size:10pt;color:{INK}}}
QWidget#root,QWidget#page,QScrollArea,QScrollArea>QWidget>QWidget {{background:#ffffff}}
QLabel {{background:transparent}}
QToolTip {{background:white;border:1px solid {LINE};padding:4px}}
QFrame#side {{background:#e9ecef;border:none;border-right:1px solid {LINE}}}
QFrame#bar {{background:white;border:none;border-bottom:1px solid {LINE}}}
QFrame#foot {{background:white;border:none;border-top:1px solid {LINE}}}
QFrame#panel {{background:white;border:1px solid {LINE};border-radius:8px}}
QLabel#brand {{font-size:12pt;font-weight:bold}}
QLabel#title {{font-size:16pt;font-weight:bold}}
QLabel#head {{font-size:11pt;font-weight:bold}}
QLabel#small {{color:{SOFT};font-size:9pt}}
QLabel#stage {{font-size:12pt;font-weight:bold}}
QLabel#pill {{border-radius:4px;padding:3px 9px;font-size:9pt;font-weight:bold}}
QLabel#state,QLabel#stageState {{font-weight:bold}}
QLabel#hint {{border-radius:6px;padding:9px 12px}}
QFrame#mark {{border:none;border-radius:2px;background:{LINE}}}
QFrame#mark[tone="ok"],QFrame#mark[tone="run"] {{background:{ACCENT}}}
QFrame#mark[tone="warn"] {{background:#c98215}}
QFrame#mark[tone="bad"] {{background:#c4483f}}
QLineEdit,QPlainTextEdit,QSpinBox {{background:white;border:1px solid #c3cad1;border-radius:6px;padding:7px 9px;selection-background-color:{ACCENT};selection-color:white}}
QLineEdit:focus,QPlainTextEdit:focus,QSpinBox:focus {{border:1px solid {ACCENT}}}
QLineEdit:disabled,QPlainTextEdit:disabled,QSpinBox:disabled {{background:#eef0f2;color:#7b8691}}
QTextBrowser {{background:white;border:none;selection-background-color:{ACCENT};selection-color:white}}
QListWidget {{background:transparent;border:none;outline:0}}
QPushButton {{background:white;border:1px solid #c3cad1;border-radius:6px;padding:7px 14px}}
QPushButton:hover {{background:#eef2f4}}
QPushButton:pressed {{background:#e0e6e9}}
QPushButton:focus {{border:1px solid {ACCENT}}}
QPushButton:disabled {{color:#8a949e;background:#f0f2f4;border-color:{LINE}}}
QPushButton#primary {{background:{ACCENT};border-color:{ACCENT};color:white;font-weight:bold}}
QPushButton#primary:hover {{background:#1d7a74}}
QPushButton#primary:focus {{border:2px solid #0c3a37;padding:6px 13px}}
QPushButton#primary:disabled {{background:#d3dadd;border-color:#d3dadd;color:#69757f}}
QPushButton#quiet {{background:transparent;border-color:transparent;padding:5px 9px;color:{SOFT}}}
QPushButton#quiet:hover {{background:#dfe4e8;color:{INK}}}
QPushButton#quiet:focus {{border-color:{ACCENT}}}
QPushButton#quiet:checked {{background:#dcefec;color:{ACCENT};font-weight:bold}}
QPushButton#step {{padding:0;font-size:13pt}}
QPushButton#mode {{text-align:left;border-radius:8px}}
QPushButton#mode:checked {{border:2px solid {ACCENT};background:#f1f8f7}}
QPushButton#mode[live="true"]:checked {{border:2px solid #c06a1a;background:#fef7f0}}
QScrollBar:vertical {{background:transparent;width:10px;margin:0}}
QScrollBar::handle:vertical {{background:#bcc4cb;border-radius:4px;min-height:28px;margin:1px}}
QScrollBar::handle:vertical:hover {{background:#939da6}}
QScrollBar::add-line,QScrollBar::sub-line {{height:0;width:0}}
QScrollBar::add-page,QScrollBar::sub-page {{background:transparent}}
""" + "".join(
    f'QLabel#pill[tone="{k}"],QLabel#hint[tone="{k}"] {{color:{fg};background:{bg}}}'
    f'QLabel#state[tone="{k}"],QLabel#stageState[tone="{k}"] {{color:{fg}}}'
    for k, (fg, bg) in TONES.items()
)

STYLE += """
QWidget#root,QWidget#page,QScrollArea,QScrollArea>QWidget>QWidget {background:#ffffff}
QFrame#panel {border-radius:12px;border:1px solid #dce5ee}
QLabel#title {font-size:17pt;color:#15283d}
QLabel#brand {font-size:14pt}
QLabel#stage {font-size:11pt}
QLabel#pillar {color:#52627a;font-size:9pt;font-weight:bold}
QLabel#small {color:#597086}
QPushButton#primary {background:#2866cc;border-color:#2866cc}
QPushButton#primary:hover {background:#1e52ad}
QPushButton#primary:disabled {background:#d2dfe8;border-color:#d2dfe8;color:#536880}
QTabWidget::pane {background:white;border:1px solid #dbe4ee;border-radius:9px}
QTabBar::tab {font-weight:bold;color:#61748a;padding:9px 16px;border-bottom:3px solid transparent}
QTabBar::tab:selected {color:#2866cc;border-bottom:3px solid #2866cc}
QTabBar::tab:hover {background:#e7f0f4}
QComboBox {border:1px solid #d9e2ec;background:white;border-radius:5px;padding:6px 8px}
QComboBox QAbstractItemView {background:white;selection-background-color:#d7f2ee;selection-color:#0d6056}
QLabel#hint {padding:10px 14px;border-radius:8px}
"""


def bucket(status, archived=False):
    if status == "运行中":
        return 2
    if status in ("通过", "演示完成") or archived:
        return 3
    return 1


def read_events(db, uid):
    # Never assign a source based on the contents of a message.
    legacy = [
        dict(stamp=t, text=msg, kind="legacy", step=None, task="")
        for t, msg in db.execute(
            "select stamp,detail from events where uid=? order by rowid", (uid,)
        )
    ]
    rows = db.execute(
        "select stamp,detail,kind,step,task from activity where uid=? order by rowid",
        (uid,),
    )
    return legacy + [
        dict(stamp=t, text=msg, kind=k, step=i, task=task)
        for t, msg, k, i, task in rows
    ]


def locate(status, live, sends, entries):
    """返回 (轮次, 本轮完成数, [(色调, 状态文字, 回执)] * 3)。"""
    last = max(sends, default=-1)
    reported = any(e["kind"] == "report" and e["step"] == last for e in entries)
    at = max(last, 0)
    if status == "运行中" and live and reported and last % 3 != 2:
        at = last + 1
    turn, i = divmod(at, 3)
    if status == "运行中":
        now = (
            ("run", "进行中" if sends.get(at) else "准备中")
            if live
            else ("warn", "已中断")
        )
    else:
        now = {
            "无进展": ("warn", "无进展"),
            "测试失败": ("bad", "测试失败"),
            "待人工验收": ("warn", "待人工验收"),
            "通过": ("ok", "已通过"),
            "达到上限": ("warn", "仍有修复项"),
            "重复意见": ("warn", "意见重复"),
            "遇阻": ("bad", "遇阻"),
            "等待超时": ("warn", "等待超时"),
            "需核查": ("bad", "需核查"),
            "已暂停": ("warn", "已暂停"),
        }.get(status, ("idle", "等待启动"))
    cells = []
    for k in range(3):
        tone, text = (
            ("ok", "已完成")
            if k < i
            else now
            if k == i
            else ("idle", "未执行" if status in FINAL else "等待")
        )
        cells.append((tone, text, sends.get(turn * 3 + k) or ""))
    completed = sum(
        any(e["kind"] == "report" and e["step"] == turn * 3 + k for e in entries)
        for k in range(3)
    )
    return turn + 1, completed, cells


def headline(goal):
    return next((s.strip() for s in goal.splitlines() if s.strip()), "未命名任务")


# ---- 小部件 ----
def tip(text):
    return f"<span>{escape(text)}</span>"  # 用户内容一律按纯文本显示


def set_tone(x, tone):
    if x.property("tone") != tone:
        x.setProperty("tone", tone)
        x.style().unpolish(x)
        x.style().polish(x)


def label(text="", name="", wrap=False):
    x = QLabel(text)
    x.setObjectName(name)
    x.setTextFormat(Qt.PlainText)
    x.setWordWrap(wrap)
    return x


class Elided(QLabel):
    """单行省略，完整内容放在悬停提示中。"""

    def __init__(self, name="", mode=Qt.ElideRight):
        super().__init__()
        self.setObjectName(name)
        self.full = ""
        self.mode = mode
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def text(self):
        return self.full

    def setText(self, text):
        self.full = text
        self.fit()

    def fit(self):
        shown = self.fontMetrics().elidedText(
            self.full, self.mode, max(0, self.width() - 2)
        )
        super().setText(shown)
        self.setToolTip(tip(self.full) if shown != self.full else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.fit()


def app_icon():
    icon = QIcon()
    for n in (16, 32, 64):
        pix = QPixmap(n, n)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(n / 32, n / 32)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(1, 1, 30, 30, 7, 7)
        p.setPen(QPen(QColor("white"), 2.4))
        p.drawLine(8, 16, 24, 16)
        p.setBrush(QColor("white"))
        p.setPen(Qt.NoPen)
        for x in (8, 16):
            p.drawEllipse(x - 3, 13, 6, 6)
        p.setBrush(QColor(ACCENT))
        p.setPen(QPen(QColor("white"), 2.4))
        p.drawEllipse(20, 12, 8, 8)
        p.end()
        icon.addPixmap(pix)
    return icon


def prepare(app):
    """固定浅色 Fusion 外观，并让系统按钮与右键菜单显示中文。"""
    if app.property("studioReady"):
        return
    app.setProperty("studioReady", True)
    app.setStyle("Fusion")
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    tr = QTranslator(app)
    if tr.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)


class Studio(QWidget):
    changed = Signal()
    finished = Signal(str)

    def __init__(self):
        super().__init__()
        prepare(QApplication.instance())
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("TrioRelay · 三模型协作")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(720, 460)
        self.resize(1190, 800)
        self.db = w.connect()
        self.active = None
        self.selected = None
        self.status = ""
        self.listed = self.shown = None
        self.entries = []
        self.expiry = None
        self.archived = set()
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.update_clock)
        self.tick.start(1000)
        self.setStyleSheet(STYLE + conversation.STYLE)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setWindowFlag(Qt.FramelessWindowHint)
        side = conversation.sidebar(self)
        bar = self.build_bar()
        self.pages = QStackedWidget()
        self.pages.addWidget(QWidget())
        self.settings_dialog = QDialog(self)
        self.settings_dialog.setWindowTitle("协作设置")
        self.settings_dialog.resize(580, 610)
        layout = QVBoxLayout(self.settings_dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.build_new())
        self.pages.addWidget(self.build_detail())
        blank = QWidget()
        center = QVBoxLayout(blank)
        center.addStretch()
        center.addWidget(label("暂时没有匹配的任务", "title"), 0, Qt.AlignCenter)
        center.addWidget(
            label("尝试切换分类，或清除搜索条件。", "small"), 0, Qt.AlignCenter
        )
        center.addSpacing(12)
        center.addWidget(
            self.button("返回全部任务", self.reset_search, "primary"), 0, Qt.AlignCenter
        )
        center.addStretch()
        self.pages.addWidget(blank)
        self.shell = conversation.Shell(self, side, bar)
        root.addWidget(self.shell)
        self.items.currentItemChanged.connect(self.open_item)
        self.items.itemClicked.connect(self.open_item)
        self.goal = self.shell.input
        self.changed.connect(self.refresh)
        self.finished.connect(self.done)
        QShortcut(QKeySequence.New, self, self.shell.live.open)
        QShortcut(QKeySequence.Refresh, self, self.refresh)
        self.set_state("本机就绪", "idle")
        self.refresh()
        self.pages.setCurrentIndex(1 if self.selected else 0)
        if self.selected and self.items.currentItem():
            self.items.currentItem().setSelected(True)
        self.update_clock()
        self.controls()

    # ---- 界面搭建 ----
    def button(self, text, fn, name="", tip=""):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setToolTip(tip)
        b.clicked.connect(lambda *_: fn())
        return b

    def setup_tools(self):
        from setup_ui import ToolsDialog

        ToolsDialog(self).exec()
        self.shell.live.check_workers()

    def show_storage(self):
        from space_ui import SpaceDialog

        dialog = SpaceDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def build_bar(self):
        bar = QFrame()
        bar.setObjectName("bar")
        bar.setFixedHeight(56)
        box = QHBoxLayout(bar)
        box.setContentsMargins(24, 0, 16, 0)
        box.setSpacing(8)
        self.location = label("新建任务", "head")
        box.addWidget(self.location)
        box.addSpacing(12)
        self.state = Elided("state")
        box.addWidget(self.state, 1)
        self.jump = self.button("查看当前任务", self.show_active)
        box.addWidget(self.button("刷新", self.refresh, "quiet", "刷新收件箱  F5"))
        box.addWidget(self.jump)
        self.pause = self.button(
            "暂停派发", self.halt, tip="停止后续派发。已发出的任务不会被撤回"
        )
        box.addWidget(self.pause)
        box.addWidget(
            self.button(
                "记录目录",
                lambda: os.startfile(str(w.DB.parent)),
                "quiet",
                "打开本机记录所在文件夹",
            )
        )
        return bar

    def scrolled(self, body):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setFrameShape(QFrame.NoFrame)
        s.setWidget(body)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return s

    def build_new(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QWidget()
        outer.addWidget(self.scrolled(body), 1)
        wide = QHBoxLayout(body)
        wide.setContentsMargins(24, 20, 24, 20)
        form = QWidget()
        form.setMaximumWidth(780)
        wide.addWidget(form, 1)
        wide.setAlignment(form, Qt.Alignment())
        wide.addStretch(0)
        box = QVBoxLayout(form)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        box.addWidget(label("协作设置", "title"))
        self.busy = label(
            "当前有任务在运行。待它结束或暂停后，才能新建任务。", "hint", True
        )
        set_tone(self.busy, "warn")
        box.addWidget(self.busy)
        box.addSpacing(8)
        self.project = QWidget()
        inner = QVBoxLayout(self.project)
        inner.setContentsMargins(0, 8, 0, 0)
        inner.setSpacing(8)
        inner.addWidget(label("项目目录", "head"))
        line = QHBoxLayout()
        inner.addLayout(line)
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("选择可与三方模型共享的项目")
        line.addWidget(self.folder, 1)
        self.pick = self.button("选择项目", self.choose)
        line.addWidget(self.pick)
        inner.addWidget(
            label(
                "只选择可分享的独立项目。首次派单请先打开左侧「工具检测」。",
                "small",
                True,
            )
        )
        self.verify = QCheckBox("启用本机测试验收")
        inner.addWidget(self.verify)
        inner.addWidget(
            label("每轮运行 Python unittest，只适用于可信 Git 项目。", "small", True)
        )
        self.track = QCheckBox("记录代码变化")
        self.auto_team = QCheckBox("AI 自动组队 · 讨论分工并选出主管")
        inner.addWidget(self.auto_team)
        inner.addWidget(self.track)
        inner.addWidget(
            label("保存本地源码快照和差异，可能包含未提交的内容。", "small", True)
        )
        self.use_ledger = QCheckBox("登记到外部协作台账 · 需自动组队和本机测试")
        inner.addWidget(self.use_ledger)
        book = QWidget()
        row = QHBoxLayout(book)
        row.setContentsMargins(0, 0, 0, 0)
        self.brief_path = QLineEdit()
        self.brief_path.setPlaceholderText("仅选择可信协作目录下的 briefs/*.md")
        row.addWidget(self.brief_path, 1)
        row.addWidget(self.button("选择任务书", self.choose_brief))
        inner.addWidget(book)
        book.hide()
        self.use_ledger.toggled.connect(book.setVisible)
        self.extra = QPushButton("＋  可选 GitHub 授权")
        self.extra.setCheckable(True)
        inner.addWidget(self.extra)
        options = QWidget()
        inner.addWidget(options)
        inner = QVBoxLayout(options)
        options.hide()
        self.extra.toggled.connect(options.setVisible)
        self.extra.toggled.connect(
            lambda on: self.extra.setText(
                "收起 GitHub 授权" if on else "＋  可选 GitHub 授权"
            )
        )
        box.addWidget(self.project)
        box.addSpacing(8)
        line = QHBoxLayout()
        box.addLayout(line)
        self.push_targets = self.reply_targets = None
        inner.addWidget(
            label(
                "GitHub 可选授权 · 仅本任务实施者 · 留空禁止 · 多个 PR 用空格分开",
                "small",
                True,
            )
        )
        self.push_targets = QLineEdit()
        self.reply_targets = QLineEdit()
        for title, field in (
            ("允许普通推送", self.push_targets),
            ("允许技术回复", self.reply_targets),
        ):
            row = QHBoxLayout()
            row.addWidget(label(title, "small"))
            field.setPlaceholderText("owner/repo#123")
            row.addWidget(field)
            inner.addLayout(row)
        self.extra.toggled.connect(
            lambda on: (
                None if on else (self.push_targets.clear(), self.reply_targets.clear())
            )
        )
        box.addWidget(label("最多轮数", "head"))
        line = QHBoxLayout()
        line.setSpacing(6)
        box.addLayout(line)
        self.limit = QSpinBox()
        self.limit.setRange(1, 50)
        self.limit.setValue(3)
        self.limit.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.limit.setAlignment(Qt.AlignCenter)
        self.limit.setFixedSize(64, 36)
        self.less = self.button("−", self.limit.stepDown, "step", "减少一轮")
        self.more = self.button("+", self.limit.stepUp, "step", "增加一轮")
        for b in (self.less, self.more):
            b.setFixedSize(36, 36)
            b.setAutoRepeat(True)
        for x in (self.less, self.limit, self.more):
            line.addWidget(x)
        line.addSpacing(8)
        line.addWidget(label("范围 1–50。达到上限后停止。", "small", True), 1)
        box.addStretch()
        foot = QFrame()
        foot.setObjectName("foot")
        line = QHBoxLayout(foot)
        line.setContentsMargins(24, 12, 24, 12)
        line.setSpacing(16)
        self.notice = label("", "small", True)
        line.addWidget(self.notice, 1)
        line.addWidget(self.button("完成", self.settings_dialog.accept, "primary"))
        outer.addWidget(foot)
        return page

    def build_detail(self):
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(24, 18, 24, 20)
        box.setSpacing(12)
        line = QHBoxLayout()
        line.setSpacing(8)
        box.addLayout(line)
        self.kind = label("", "pill")
        self.badge = label("", "pill")
        line.addWidget(self.kind, 0, Qt.AlignVCenter)
        line.addWidget(self.badge, 0, Qt.AlignVCenter)
        line.addStrut(36)
        self.code = label("", "small")
        self.code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        line.addWidget(self.code)
        line.addStretch()
        self.archive = self.button("归档", self.toggle_archive, "quiet")
        line.addWidget(self.archive)
        self.resume = self.button("恢复选中任务", self.restore, "primary")
        line.addWidget(self.resume)
        self.title = Elided("title")
        box.addWidget(self.title)
        self.hint = label("", "hint", True)
        box.addWidget(self.hint)
        # 阶段进度
        panel = QFrame()
        panel.setObjectName("panel")
        inner = QVBoxLayout(panel)
        inner.setContentsMargins(16, 12, 16, 12)
        inner.setSpacing(12)
        line = QHBoxLayout()
        inner.addLayout(line)
        self.turn = label("", "head", True)
        line.addWidget(self.turn)
        line.addStretch()
        self.clock = label("", "pillar", True)
        line.addWidget(self.clock)
        line.addStretch()
        self.ratio = label("", "small", True)
        line.addWidget(self.ratio)
        line = QHBoxLayout()
        line.setSpacing(10)
        inner.addLayout(line)
        self.cells = []
        self.stage_names = []
        self.stages = STAGES
        for i, (who, what) in enumerate(STAGES + [("本机", "运行测试")]):
            cell = QVBoxLayout()
            cell.setSpacing(4)
            line.addLayout(cell, 1)
            mark = QFrame()
            mark.setObjectName("mark")
            mark.setFixedHeight(4)
            cell.addWidget(mark)
            cell.addSpacing(4)
            self.stage_names.append(label(who, "stage"))
            cell.addWidget(self.stage_names[-1])
            cell.addWidget(label(f"{i + 1:02}  {what}", "small"))
            state = label("", "stageState")
            cell.addWidget(state)
            task = Elided("small", Qt.ElideMiddle)
            task.hide()
            self.cells.append((mark, state, task))
        box.addWidget(panel)
        self.facts_panel = QWidget()
        self.facts = QGridLayout(self.facts_panel)
        self.facts.setContentsMargins(0, 0, 0, 0)
        self.facts.setHorizontalSpacing(16)
        self.facts.setVerticalSpacing(2)
        box.addWidget(self.facts_panel)
        self.values = []
        for i, name in enumerate(("首次派发", "最近更新", "项目目录")):
            self.facts.addWidget(label(name, "small"), 0, i)
            v = Elided("", Qt.ElideMiddle)
            self.facts.addWidget(v, 1, i)
            self.facts.setColumnStretch(i, (1, 1, 2)[i])
            self.values.append(v)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setMinimumHeight(250)
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.evidence = Evidence()
        self.diff = Differences()
        # 阅读日志
        panel = QFrame()
        panel.setObjectName("panel")
        inner = QVBoxLayout(panel)
        inner.setContentsMargins(18, 10, 8, 10)
        inner.setSpacing(6)
        line = QHBoxLayout()
        line.setSpacing(4)
        inner.addLayout(line)
        line.addWidget(label("任务时间线", "head"))
        line.addStretch()
        self.view = QButtonGroup(self)
        for i, (name, tip) in enumerate(
            [("全部", "包含派发、等待与异常记录"), ("仅报告", "只看三方提交的报告正文")]
        ):
            b = self.button(name, self.show_log, "quiet", tip)
            b.setCheckable(True)
            self.view.addButton(b, i)
            line.addWidget(b)
        self.view.button(0).setChecked(True)
        self.copy = self.button("复制", self.copy_log, "quiet", "复制当前显示的日志")
        line.addWidget(self.copy)
        self.log = QTextBrowser()
        self.log.setOpenLinks(False)
        self.log.setMinimumHeight(120)
        self.log.setAccessibleName("阅读日志")
        self.follow = True
        bar = self.log.verticalScrollBar()
        bar.actionTriggered.connect(self.scrolled_log)
        bar.rangeChanged.connect(self.stick)
        inner.addWidget(self.log, 1)
        self.tabs.addTab(panel, "运行记录")
        self.tabs.addTab(self.evidence, "验收证据")
        self.tabs.addTab(self.diff, "代码差异")
        box.addWidget(self.tabs, 1)
        return self.scrolled(body)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.code.setVisible(self.width() >= 920)
        self.facts_panel.setVisible(self.height() >= 670)
        self.shell.arrange()

    # ---- 导航与状态 ----
    def set_state(self, text, tone):
        self.state.setText(text)
        set_tone(self.state, tone)

    def show_new(self):
        self.pages.setCurrentIndex(0)
        if not self.active:
            self.set_state("本机就绪", "idle")
        self.items.clearSelection()
        self.controls()
        self.shell.back()

    def show_active(self):
        self.groups.button(0).setChecked(True)
        self.search.clear()
        self.selected = self.active
        self.listed = None
        self.pages.setCurrentIndex(1)
        self.refresh()

    def open_item(self, item, *_):
        if item:
            self.pages.setCurrentIndex(1)
            item.setSelected(True)
            self.select(item)
            self.shell.back()

    def choose_brief(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择标准级协作任务书", "", "Markdown (*.md)")
        if path:
            self.brief_path.setText(path)

    def choose(self):
        p = QFileDialog.getExistingDirectory(self, "选择可共享的项目")
        if p:
            self.folder.setText(p)

    def controls(self):
        self.location.setText(
            ("新建任务", "任务详情", "任务收件箱")[self.pages.currentIndex()]
        )
        idle = self.active is None
        for x in (self.limit, self.less, self.more):
            x.setEnabled(idle)
        for x in (self.folder, self.pick, self.verify, self.track, self.auto_team, self.extra,
                  self.use_ledger, self.brief_path):
            x.setEnabled(idle)
        self.setup_button.setEnabled(idle)
        self.busy.setVisible(not idle)
        self.notice.setText("设置完成后回到对话。发送前仍会请你确认。")
        self.pause.setVisible(not idle)
        self.pause.setEnabled(not idle and not self.stop.is_set())
        self.jump.setVisible(
            not idle
            and (self.pages.currentIndex() == 0 or self.selected != self.active)
        )
        self.archive.setVisible(self.can_archive())
        self.archive.setText("移回待处理" if self.selected in self.archived else "归档")
        can = self.selected is not None and self.status in RESUMABLE
        self.resume.setText(
            "核对原任务并续作" if self.status == "等待超时" else "恢复选中任务"
        )
        self.resume.setEnabled(idle and can)
        self.resume.setVisible(can and self.selected != self.active)
        self.resume.setToolTip("" if idle else "当前有任务在运行，请等待结束或先暂停")

        self.shell.sync()

    def visible_status(self, uid, status):
        # 单窗口运行。库里是“运行中”但本窗口没有在跑，说明上次意外退出
        if status == "运行中" and uid != self.active:
            if self.active and self.db.execute(
                "SELECT 1 FROM nodes WHERE uid=? AND pid=?", (uid, self.active)
            ).fetchone():
                return status
            return "已中断"
        return status

    def refresh(self):
        times = dict(
            self.db.execute(
                "select uid,max(stamp) from (select uid,stamp from events union all select uid,stamp from activity) group by uid"
            )
        )
        self.archived = {uid for (uid,) in self.db.execute("select uid from archived")}
        evidenced = {
            key
            for (key,) in self.db.execute(
                "select distinct uid from checks where result is not null"
            )
        }
        rows = []
        for uid, raw, status in self.db.execute(
            "select uid,initial,status from jobs order by rowid desc"
        ):
            j = json.loads(raw)
            if j["demo"]:
                continue
            rows.append(
                (
                    uid,
                    headline(j["goal"]),
                    j["demo"],
                    "历史待核对"
                    if status == "通过" and not j["demo"] and uid not in evidenced
                    else self.visible_status(uid, status),
                    (times.get(uid) or "")[5:16],
                )
            )
        rows.sort(key=lambda r: bucket(r[3], r[0] in self.archived))
        counts = [len(rows), 0, 0, 0]
        for r in rows:
            counts[bucket(r[3], r[0] in self.archived)] += 1
        for i, title in enumerate(("全部任务", "待处理", "运行中", "已归档")):
            self.groups.button(i).setText(f"{title}     {counts[i]}")
        if rows != self.listed:
            self.listed = rows
            bar = self.items.verticalScrollBar()
            at = bar.value()
            self.items.blockSignals(True)
            self.items.clear()
            index = 0
            for i, (uid, title, demo, status, time) in enumerate(rows):
                kind = "模拟" if demo else "实派"
                if demo and status == "通过":
                    status = "演示完成"
                item = QListWidgetItem(
                    f"{title}\n{kind}   ·   {status}   ·   {uid[:6]}"
                )
                item.setData(Qt.UserRole, uid)
                item.setData(
                    Qt.UserRole + 1,
                    dict(title=title, demo=demo, status=status, time=time),
                )
                item.setToolTip(tip(title))
                self.items.addItem(item)
                if uid == self.selected:
                    index = i
            self.items.setCurrentRow(index)
            self.items.blockSignals(False)
            bar.setValue(at)
            self.filter()
            if self.pages.currentIndex() == 0:
                self.items.clearSelection()
        item = self.items.currentItem()
        if item and not item.isHidden():
            self.select(item)
        else:
            self.controls()

    def reset_search(self):
        self.groups.button(0).setChecked(True)
        self.search.clear()
        self.filter()

    def can_archive(self):
        return self.status in FINAL and (
            self.status != "通过"
            or (not self.job["demo"] and not self.evidence.records)
        )

    def toggle_archive(self):
        if not self.can_archive():
            return
        with self.db:
            if self.selected in self.archived:
                self.db.execute("delete from archived where uid=?", (self.selected,))
            else:
                self.db.execute(
                    "insert or ignore into archived values(?)", (self.selected,)
                )
        self.listed = None
        self.refresh()

    def filter(self, *_):
        key = self.search.text().strip().lower()
        group = self.groups.checkedId()
        first = None
        hits = 0
        for i in range(self.items.count()):
            item = self.items.item(i)
            row = item.data(Qt.UserRole + 1)
            hide = key not in (item.text() + " " + item.data(Qt.UserRole)).lower() or (
                group > 0
                and group
                != bucket(row["status"], item.data(Qt.UserRole) in self.archived)
            )
            if not hide and first is None:
                first = item
            item.setHidden(hide)
            hits += not hide
        self.empty.setText(
            "没有匹配的任务。"
            if self.items.count()
            else "在聊天里说「按方案执行」即可发起任务。"
        )
        self.empty.setVisible(not hits)
        self.reset.setVisible(not hits and bool(self.items.count()))
        current = self.items.currentItem()
        if not hits:
            self.items.setCurrentRow(-1)
            self.selected = None
            self.status = ""
            self.pages.setCurrentIndex(2 if self.items.count() else 0)
            self.controls()
        elif not current or current.isHidden():
            self.items.setCurrentItem(first)
        elif (
            self.pages.currentIndex() == 2
            or self.sender() == self.groups
            or self.sender() == self.search
        ):
            self.open_item(current)

    def select(self, item):
        if item:
            self.selected = item.data(Qt.UserRole)
            raw, self.status = self.db.execute(
                "select initial,status from jobs where uid=?", (self.selected,)
            ).fetchone()
            self.job = json.loads(raw)
            self.stages = STAGES
            if self.job.get("auto_team"):
                plan = self.job.get("team_plan", {})
                self.stages = [(w.team.NAMES.get(plan.get(k), "待定") + (" · 主管" if plan and k == "lead" else ""), STAGES[i][1])
                               for i,k in enumerate(("implement","review","lead"))]
            for widget, (name, _) in zip(self.stage_names, self.stages):
                widget.setText(name)
            self.entries = read_events(self.db, self.selected)
            self.evidence.load(
                self.db, self.job, self.visible_status(self.selected, self.status)
            )
            self.diff.load(self.db, self.job)
            if self.tabs.property("uid") != self.selected:
                self.tabs.setProperty("uid", self.selected)
                self.tabs.setCurrentIndex(
                    1 if self.status in ("测试失败", "待人工验收", "无进展") else 0
                )
            self.describe()
            self.show_log()
        self.controls()

    # ---- 任务详情 ----
    def update_clock(self):
        if not self.expiry or self.selected != self.active or self.status != "运行中":
            self.clock.clear()
            return
        remaining = max(0, int(self.expiry - time.time()))
        self.clock.setText(
            f"等待剩余 {remaining // 60:02}:{remaining % 60:02}"
            if remaining
            else "等待到期"
        )

    def describe(self):
        j = self.job
        live = self.selected == self.active
        shown = self.visible_status(self.selected, self.status)
        sends = dict(
            self.db.execute("select step,task from sends where uid=?", (self.selected,))
        )
        turn, finished, cells = locate(self.status, live, sends, self.entries)
        self.kind.setText("本机模拟" if j["demo"] else "实际派单")
        set_tone(self.kind, "demo" if j["demo"] else "live")
        tone = STATUS_TONE.get(shown, "idle")
        self.badge.setText("演示完成" if shown == "通过" and j["demo"] else shown)
        latest = self.db.execute(
            "select expires,raw is null from sends join receipts using(rid) where uid=? order by step desc limit 1",
            (self.selected,),
        ).fetchone()
        discussing = j.get("auto_team") and not j.get("team_plan")
        if discussing:
            latest = self.db.execute(
                "select expires,raw is null from council join receipts using(rid) where uid=? order by seq desc limit 1",
                (self.selected,),
            ).fetchone()
        self.expiry = latest[0] if latest and latest[1] else None
        self.update_clock()
        set_tone(self.badge, tone)
        self.code.setText("编号 " + self.selected[:8])
        self.title.setText(headline(j["goal"]))
        if not self.active:
            self.set_state("当前没有任务在执行", "idle")
        self.turn.setText(f"第 {turn} 轮，最多 {j['limit']} 轮")
        self.ratio.setText(f"本轮报告  {finished} / 3")
        if discussing:
            count = self.db.execute("select count(*) from council join receipts using(rid) where uid=? and raw is not null",(self.selected,)).fetchone()[0]
            self.turn.setText("讨论分工")
            self.ratio.setText(f"组队回复  {count} / 4")
            cells = [("idle","待定","") for _ in range(3)]
        if (
            live
            and self.status == "运行中"
            and self.entries
            and self.entries[-1]["kind"] == "testing"
        ):
            cells[-1] = ("run", "本机测试中", cells[-1][2])
        local = ("idle", "未开启", "")
        if j["demo"]:
            local = ("idle", "仅演示", "")
        elif j.get("pinned"):
            local = ("idle", "等待" if live else "无证据", "")
            step = (turn - 1) * 3 + 2
            if step in self.evidence.records:
                local = self.evidence.verdict(step)
                if live and self.entries and self.entries[-1]["kind"] == "testing":
                    local = ("run", "测试中", "")
        if live and self.entries and self.entries[-1]["kind"] == "wait":
            update = self.entries[-1]
            index = update["step"] % 3
            if " · queued · " in update["text"]:
                cells[index] = ("run", "排队中", cells[index][2])
            elif update["text"].startswith("连接中断"):
                cells[index] = ("warn", "连接中断", cells[index][2])
        display = cells.copy()
        if finished == 3 and self.status != "遇阻":
            display[2] = ("ok", "已回复", cells[2][2])
        display.append(local)
        for (mark, state, task), (t, text, rid) in zip(self.cells, display):
            set_tone(mark, t)
            state.setText(text)
            set_tone(state, t)
            state.setToolTip(tip(rid) if rid else "")
        if shown == "通过" and j["demo"]:
            self.cells[2][1].setText("演示完成")
        if shown == "通过" and not j["demo"] and local[0] != "ok":
            self.cells[2][1].setText("历史记录")
            set_tone(self.cells[2][1], "warn")
            set_tone(self.cells[2][0], "warn")
            self.badge.setText("历史结果待核对")
            tone = "warn"
            set_tone(self.badge, tone)
        self.hint.setText(self.advice(shown, cells))
        set_tone(self.hint, tone)
        stamps = [e["stamp"] for e in self.entries]
        for x, text in zip(
            self.values,
            (
                next(
                    (e["stamp"][5:16] for e in self.entries if e["kind"] == "send"),
                    "尚未派发",
                ),
                stamps[-1][5:16] if stamps else "暂无记录",
                Path(j["folder"]).name if j["folder"] else "模拟无需项目",
            ),
        ):
            x.setText(text)
        self.values[2].setToolTip(tip(j["folder"]))

    def advice(self, shown, cells):
        STAGES = self.stages
        if shown == "运行中" and self.job.get("auto_team") and not self.job.get("team_plan"):
            return "AI 正在讨论分工，详情见运行记录。"
        demo = self.job["demo"]
        if shown == "需核查":
            why = next(
                (
                    e["text"]
                    for e in reversed(self.entries)
                    if e["kind"] == "note" and e["text"].strip()
                ),
                "未记录原因",
            )
            return "流程因异常停下：" + why[:160] + ("…" if len(why) > 160 else "")
        if shown == "运行中" and cells[-1][1] == "本机测试中":
            return "模型复核已结束，正在临时副本验证测试结果。"
        if shown == "运行中":
            if demo:
                return "正在演示流程，不会调用任何模型。"
            if any(c[1] == "连接中断" for c in cells):
                return "连接中断，正在尝试读取原任务，不会重复派单。"
            i = next((i for i, c in enumerate(cells) if c[0] == "run"), 0)
            if cells[i][1] == "排队中":
                return f"{STAGES[i][0]} 已收到任务，正在排队。"
            return (
                f"{STAGES[i][0]} 正在{STAGES[i][1]}。收到报告后自动进入下一步。"
                if cells[i][1] == "进行中"
                else f"正在为 {STAGES[i][0]} 做派发前检查。"
            )
        return {
            "通过": "模拟流程已走完，未调用任何模型。"
            if demo
            else (
                "复核和本机测试均已通过。可查看当时的测试证据。"
                if self.evidence.records
                and self.evidence.verdict(max(self.evidence.records))[0] == "ok"
                else "历史状态为通过，当前没有可确认的本机通过证据。"
            ),
            "等待超时": "远端可能仍在运行。恢复只查询一次状态，已完成则读取结果并继续流程。",
            "无进展": "连续两轮代码和测试结果不变，已停止派单。",
            "测试失败": "模型报告完成，但本机测试失败。请检查测试后新建任务。",
            "待人工验收": "缺少有效的本机通过证据，请查看记录并手动核验。",
            "达到上限": "轮数已用完，验收仍有修复项。请先阅读最后一份报告，再决定是否新建任务。",
            "重复意见": "验收给出了与之前相同的意见。为避免空转，流程已停止。",
            "遇阻": "有一方报告需要你来决定或授权。请阅读最后一份报告。",
            "已暂停": "后续派发已停止。恢复后从当前阶段继续。"
            if demo
            else "后续派发已停止。已发出的任务可能仍在执行，恢复时先读取原回执。",
            "已中断": "上次运行没有正常结束。恢复后从当前阶段继续。"
            if demo
            else "上次运行没有正常结束。恢复时先核对原回执，不会重复派单。",
        }.get(shown, "任务已创建，尚未启动。")

    def content(self, e):
        text = e["task"] if e["kind"] == "send" else e["text"] or "未提供详情"
        if e["kind"] == "wait":
            for a, b in (
                ("codex ·", "Codex ·"),
                ("antigravity ·", "Gemini ·"),
                ("claude ·", "Claude ·"),
                ("· running ·", "· 执行中 ·"),
                ("· queued ·", "· 排队中 ·"),
            ):
                text = text.replace(a, b)
        return text

    def visible_entries(self):
        return [
            e
            for e in self.entries
            if self.view.checkedId() == 0 or e["kind"] == "report"
        ]

    def heading(self, e):
        STAGES = self.stages
        if e["kind"] == "send":
            return f"第 {e['step'] // 3 + 1} 轮  {'模拟派发给' if self.job['demo'] else '已派发给'} {STAGES[e['step'] % 3][0]}"
        if e["kind"] == "report":
            return f"{STAGES[e['step'] % 3][0]}  {STAGES[e['step'] % 3][1]}{'（模拟）' if self.job['demo'] else '报告'}"
        return {
            "wait": "等待中",
            "legacy": "历史记录 · 来源未标注",
            "testing": "本机验收",
        }.get(e["kind"], "流程提示")

    def show_log(self):
        rows = self.visible_entries()
        key = (self.selected, self.view.checkedId(), self.status, len(self.entries))
        if key == self.shown:
            return
        bar = self.log.verticalScrollBar()
        at = bar.value()
        if self.shown is None or self.shown[:2] != key[:2]:
            self.follow = True
        self.shown = key

        def block(head, time, text, color=INK, quiet=False):
            top = f'<span style="color:{color};{"" if quiet else "font-weight:600"}">{escape(head)}</span><span style="color:{SOFT};font-size:9pt">&nbsp;&nbsp;&nbsp;{escape(time)}</span>'
            body = (
                f'<p style="margin:3px 0 0 0;white-space:pre-wrap;line-height:150%;color:{SOFT if quiet else INK}">{escape(text)}</p>'
                if text
                else ""
            )
            return f'<p style="margin:14px 0 0 0">{top}</p>{body}'

        html = (
            [block("任务目标", "", self.job["goal"])]
            if self.view.checkedId() == 0
            else []
        )
        for e in rows:
            k = e["kind"]
            text = self.content(e)
            html.append(
                block(
                    self.heading(e),
                    e["stamp"][5:],
                    text,
                    {"report": ACCENT, "note": TONES["warn"][0]}.get(k, SOFT),
                    k in ("send", "wait"),
                )
            )
        self.log.setHtml(
            "".join(html) or f'<p style="color:{SOFT}">还没有收到报告。</p>'
        )
        bar.setValue(bar.maximum() if self.follow else at)

    # 停在末尾时跟随新内容，往回读时保持位置
    def scrolled_log(self, _):
        bar = self.log.verticalScrollBar()
        self.follow = bar.sliderPosition() >= bar.maximum() - 4

    def stick(self, _, end):
        if self.follow:
            self.log.verticalScrollBar().setValue(end)

    def copy_log(self):
        if not self.selected or self.pages.currentIndex() != 1:
            return
        parts = ["任务目标\n" + self.job["goal"]] if self.view.checkedId() == 0 else []
        parts += [
            f"{e['stamp']}  {self.heading(e)}\n{self.content(e)}"
            for e in self.visible_entries()
        ]
        QApplication.clipboard().setText("\n\n".join(parts))
        self.copy.setText("已复制")
        QTimer.singleShot(1500, self, lambda: self.copy.setText("复制"))

    # ---- 运行控制 ----
    def confirm(self, folder, limit, grants=None, verify=False, track=False, auto_team=False,
                ledger_config=None, brief=None):
        if ledger_config:
            doc = Path(ledger_config["brief"])
            box = QMessageBox(self)
            box.setWindowTitle("信任外部协作台账")
            box.setTextFormat(Qt.PlainText)
            box.setText(f"标准级任务书：{doc}\n将以当前用户权限运行以下本地脚本并写入验收记录：\n"
                        + "\n".join(f"{doc.parent.parent / 'scripts' / (name + '.py')}\nSHA256 {stamp}"
                                    for name, stamp in ledger_config["scripts"].items())
                        + "\n仅信任你核实过的协作目录。是否继续？")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            if box.exec() != QMessageBox.Yes:
                return False
        policy = (
            "每轮用当前 Python 在临时副本执行 unittest discover，限时120秒。副本不是安全沙箱。"
            "测试可用你的权限执行任意代码，包括模型新增的代码。仅限可信项目。"
            if verify
            else "未开启本机测试，模型完成后需人工验收。"
        )
        if auto_team:
            policy += "\n自动组队最多额外调用 4 次。Claude 和 Gemini 提名，Codex 比较方案，主管分工并终审。"
        if track:
            policy += "\n已开启代码记录。实施前会保存支持的源码，包括未提交文件。差异片段将留在本机，可能含敏感信息。"
        if brief is not None:
            box = QMessageBox(self)
            box.setWindowTitle("确认 GPT 拟定的任务")
            box.setTextFormat(Qt.PlainText)
            box.setText(f"项目：{folder}\n最多 {limit} 轮 · 无 GitHub 授权\n{policy}\n"
                        "三方将共享下方任务和报告，可修改项目并消耗额度。目录限制不等同于系统沙箱。\n\n"
                        + brief)
            send = box.addButton("确认派单", QMessageBox.AcceptRole)
            cancel = box.addButton("继续讨论", QMessageBox.RejectRole)
            box.setDefaultButton(cancel)
            box.exec()
            return box.clickedButton() is send
        return (
            QMessageBox.question(
                self,
                "实际派单",
                f"{policy}\n项目：{folder}\n轮数：最多 {limit} 轮\n{w.gh_scope.describe(grants or [])}\n\n三家模型将共享目标和报告，可修改项目并消耗额度。\n目录限制不等同于系统沙箱。\n\n确认派单并继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def dispatch_chat(self, mid, goal):
        if self.active:
            return "已有任务运行中，未派单"
        try:
            if not self.folder.text().strip():
                self.choose()
            if not self.folder.text().strip():
                return "未选择项目，未派单"
            folder = w.allowed(self.folder.text())
            n, verify = self.limit.value(), self.verify.isChecked()
            w.api.bridge_path()
            track = self.track.isChecked()
            ledger = None
            if self.use_ledger.isChecked():
                if not verify:
                    raise ValueError("外部台账需要启用本机测试验收")
                ledger = w.ledger.bind(self.brief_path.text().strip(), folder, (w.ROOT, w.space.DATA))
            if not self.confirm(folder, n, verify=verify, track=track, auto_team=True,
                                ledger_config=ledger, brief=goal):
                return "继续讨论，未派单"
            uid = w.create(self.db, goal, folder, False, n, verify=verify,
                           track=track, ledger_config=ledger, auto_team=True, chat_mid=mid)
            self.track.setChecked(False)
            self.use_ledger.setChecked(False)
            self.brief_path.clear()
            self.launch(uid, stay_in_chat=True)
            return "已派单"
        except Exception as exc:
            return "请核查任务记录 · " + str(exc)

    def start(self):
        try:
            goal = self.goal.toPlainText().strip()
            if not goal or len(goal) > 5000:
                raise ValueError("请输入 1–5000 字的协作目标")
            folder = w.allowed(self.folder.text())
            n = self.limit.value()
            w.api.bridge_path()
            grants = w.gh_scope.resolve(folder, self.push_targets.text(), self.reply_targets.text())
            ledger_config = None
            if self.use_ledger.isChecked():
                if not self.verify.isChecked() or not self.auto_team.isChecked() or grants:
                    raise ValueError("外部台账需要自动组队、本机测试且不附加 GitHub 授权")
                ledger_config = w.ledger.bind(self.brief_path.text().strip(), folder, (w.ROOT, w.space.DATA))
            if not self.confirm(folder, n, grants, self.verify.isChecked(), self.track.isChecked(),
                                self.auto_team.isChecked(), ledger_config):
                return
            uid = w.create(
                self.db,
                goal,
                folder,
                False,
                n,
                grants,
                verify=self.verify.isChecked(),
                track=self.track.isChecked(),
                auto_team=self.auto_team.isChecked(),
                ledger_config=ledger_config,
            )
            if self.push_targets is not None:
                self.push_targets.clear()
                self.reply_targets.clear()
            self.goal.clear()
            self.track.setChecked(False)
            self.auto_team.setChecked(False)
            self.use_ledger.setChecked(False)
            self.brief_path.clear()
            self.launch(uid)
        except Exception as e:
            QMessageBox.warning(self, "检查目标", str(e))

    def open_board(self, pid=None):
        if self.active:
            QMessageBox.information(self, "项目工作台", "请先暂停或结束当前任务。")
            return
        from board_ui import Board
        dialog = Board(self)
        if pid:
            dialog.projects.setCurrentIndex(dialog.projects.findData(pid))
        dialog.exec()
        dialog.timer.stop()
        dialog.deleteLater()
        self.shell.projects()
        self.listed = None
        self.refresh()

    def restore(self):
        j = json.loads(
            self.db.execute(
                "select initial from jobs where uid=?", (self.selected,)
            ).fetchone()[0]
        )
        if j.get("project_id"):
            row = self.db.execute("SELECT cid FROM chat_plans JOIN chat_messages USING(mid) WHERE pid=?",
                                  (j["project_id"],)).fetchone()
            if row:
                self.shell.live.open(row[0])
            return
        if j.get("planned"):
            self.open_board()
            return
        if j["demo"] or self.confirm(
            j["folder"],
            j["limit"],
            j.get("grants"),
            bool(j.get("pinned")),
            j.get("track", False),
            j.get("auto_team", False),
            j.get("ledger"),
        ):
            rejected = self.db.execute(
                "select phase from ledger_ops where uid=? and done=-1", (self.selected,)
            ).fetchone()
            if rejected and j.get("ledger"):
                marker = f"TrioRelay-{self.selected}-{rejected[0]}"
                choice = QMessageBox.question(
                    self, "登记曾被拒绝",
                    f"请先查验收记录和失败经验，核对 {marker}。\n"
                    "确认两处均未写入且已消除拒绝原因，才选“是”重试。选“否”只对账。",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if choice == QMessageBox.Yes:
                    try:
                        with w.recovery.exclusive(self.selected):
                            w.ledger.authorize_retry(self.db, j["ledger"], self.selected, rejected[0])
                    except Exception as exc:
                        QMessageBox.warning(self, "登记核查", str(exc))
                        return
            self.launch(self.selected)

    def launch(self, uid, stay_in_chat=False):
        self.groups.button(0).setChecked(True)
        if not stay_in_chat:
            self.shell.stack.setCurrentIndex(0)
        self.active = self.selected = uid
        self.stop = threading.Event()
        demo = json.loads(
            self.db.execute("select initial from jobs where uid=?", (uid,)).fetchone()[
                0
            ]
        )["demo"]
        self.set_state(
            ("模拟运行中" if demo else "实派运行中") + "  ·  " + uid[:8], "run"
        )
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.listed = None
        self.pages.setCurrentIndex(1)
        self.refresh()

        def work():
            db = w.connect()
            try:
                s = w.execute(db, uid, self.stop, self.changed.emit)
            except Exception as e:
                s = "已暂停" if self.stop.is_set() else "需核查 · " + str(e)[:45]
            finally:
                db.close()
            self.finished.emit(s)

        threading.Thread(target=work, daemon=True).start()

    def done(self, s):
        self.active = None
        self.set_state(
            "空闲  ·  上个任务" + s, STATUS_TONE.get(s.split(" · ")[0], "idle")
        )
        self.refresh()

    def halt(self):
        self.stop.set()
        self.set_state("正在暂停，等待当前步骤停下", "warn")
        self.controls()

    def closeEvent(self, e):
        if self.shell.live.busy:
            self.shell.live.cancel.set()
            self.shell.live.status.setText("正在结束连接，完成后可关闭")
            e.ignore()
            return
        if self.active:
            self.halt()
            e.ignore()
            self.set_state("正在暂停，暂停后可关闭窗口", "warn")
        else:
            e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w.DB.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(w.DB.parent / "studio.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(
            None, "TrioRelay", "已有实例正在运行或记录目录无法锁定。"
        )
        sys.exit(1)
    window = Studio()
    window.show()
    window.shell.live.open()
    window.shell.live.startup()
    sys.exit(app.exec())
