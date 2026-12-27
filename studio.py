import os
import sys
import threading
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
STAGES = [("Codex", "领航实施"), ("Gemini", "独立检查"), ("Claude", "验收")]
AGENTS = {"codex": 0, "antigravity": 1, "claude": 2}
FINAL = ("通过", "达到上限", "遇阻", "重复意见")
RESUMABLE = ("已暂停", "需核查", "待运行", "运行中")
STATUS_TONE = {
    "通过": "ok",
    "运行中": "run",
    "遇阻": "bad",
    "需核查": "bad",
    "达到上限": "warn",
    "重复意见": "warn",
    "已暂停": "warn",
    "已中断": "warn",
}

STYLE = f"""
* {{font-family:'Microsoft YaHei UI','Microsoft YaHei','Segoe UI';font-size:10pt;color:{INK}}}
QWidget#root,QWidget#page,QScrollArea,QScrollArea>QWidget>QWidget {{background:#f5f6f8}}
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

# ---- 记录解析: 只根据库中已有的回执和事件推导，不补造进度 ----
SENT = re.compile(r"第 (\d+) 轮 · (codex|antigravity|claude) · (\S+)")
WAIT = re.compile(
    r"(codex|antigravity|claude) · \S+ · \w+ · 已用 .* 秒 · 自动续等|连接中断，仅重试读取 .*"
)
FAULT = re.compile(
    r"已停止后续派发|预检或调用失败|Bridge 调用异常|任务身份不匹配|结果分页异常|回复缺少有效进度|派单回执未知|此目录与程序|请选择本地项目|\w+ 未成功，已保留现场|\S+ 已终止 .*未重新派单"
)


def read_events(rows, status):
    """事件表没有类型列。按工作流写入的固定格式还原为 send / wait / report / note。"""
    out = []
    step = None
    for stamp, text in rows:
        m = SENT.fullmatch(text)
        if m:
            step = (int(m[1]) - 1) * 3 + AGENTS[m[2]]
            kind = "send"
        elif WAIT.fullmatch(text):
            kind = "wait"
        elif (
            text.startswith(("登记任务临时区", "空间管理 ·", "空间清理未完成"))
            or step is None
            or not text.strip()
            or FAULT.match(text)
        ):
            kind = "note"
        else:
            kind = "report"
        out.append(
            dict(stamp=stamp, kind=kind, step=step, text=text, task=m[3] if m else "")
        )
    # 异常停下时，工作流最后写入的是错误原因而非报告
    if out and status in ("需核查", "已暂停") and out[-1]["kind"] == "report":
        out[-1]["kind"] = "note"
    return out


def locate(status, live, sends, entries):
    """返回 (轮次, 本轮完成数, [(色调, 状态文字, 回执)] * 3)。"""
    last = max(sends, default=-1)
    reported = any(e["kind"] == "report" and e["step"] == last for e in entries)
    at = max(last, 0) if status in FINAL or not reported else last + 1
    turn, i = divmod(at, 3)
    if status == "运行中":
        now = (
            ("run", "进行中" if sends.get(at) else "准备中")
            if live
            else ("warn", "已中断")
        )
    else:
        now = {
            "通过": ("ok", "已通过"),
            "达到上限": ("warn", "仍有修复项"),
            "重复意见": ("warn", "意见重复"),
            "遇阻": ("bad", "遇阻"),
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
    return turn + 1, i + (status in ("通过", "达到上限", "重复意见")), cells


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


class ModeCard(QPushButton):
    def __init__(self, name, note, live):
        super().__init__()
        self.setObjectName("mode")
        self.setProperty("live", live)
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setAccessibleDescription(note)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(5)
        self.name = name
        self.head = label("○  " + name, "head")
        box.addWidget(self.head)
        box.addWidget(label(note, "small"))
        for x in self.findChildren(QLabel):
            x.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(
            lambda on: self.head.setText(("●  " if on else "○  ") + self.name)
        )

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()


class ModePicker(QWidget):
    """两张并列卡片，接口与原下拉框一致 (0 模拟, 1 实派)。"""

    currentIndexChanged = Signal(int)

    def __init__(self):
        super().__init__()
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        self.group = QButtonGroup(self)
        for i, (name, note) in enumerate(
            [
                ("本机模拟", "不调用模型，不消耗额度\n仅演示三阶段流程"),
                ("实际派单", "真实发送给三方模型\n可修改项目并消耗额度"),
            ]
        ):
            card = ModeCard(name, note, bool(i))
            self.group.addButton(card, i)
            box.addWidget(card, 1)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(
            lambda i, on: on and self.currentIndexChanged.emit(i)
        )

    def currentIndex(self):
        return self.group.checkedId()

    def setCurrentIndex(self, i):
        self.group.button(i).setChecked(True)

    def currentText(self):
        return self.group.checkedButton().name


class TaskDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(120, 64)

    def paint(self, p, option, index):
        d = index.data(Qt.UserRole + 1)
        r = option.rect.adjusted(8, 2, -8, -2)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        chosen = bool(option.state & QStyle.State_Selected)
        if chosen or option.state & QStyle.State_MouseOver:
            p.setPen(QPen(QColor("#c3cad1" if chosen else "#e0e4e8")))
            p.setBrush(QColor("white" if chosen else "#f1f3f5"))
            p.drawRoundedRect(r.adjusted(0, 0, -1, -1), 6, 6)
        r = r.adjusted(11, 8, -11, -8)
        half = r.height() // 2
        top = QRect(r.left(), r.top(), r.width(), half)
        low = QRect(r.left(), r.top() + half, r.width(), half)
        f = QFont(option.font)
        f.setBold(chosen)
        p.setFont(f)
        p.setPen(QColor(INK))
        p.drawText(
            top,
            Qt.AlignVCenter | Qt.TextSingleLine,
            p.fontMetrics().elidedText(d["title"], Qt.ElideRight, top.width()),
        )
        f = QFont(option.font)
        f.setPointSizeF(8.5)
        p.setFont(f)
        m = p.fontMetrics()
        # 右侧: 模拟 / 实派
        fg, bg = TONES["demo" if d["demo"] else "live"]
        kind = "模拟" if d["demo"] else "实派"
        tag = QRect(0, 0, m.horizontalAdvance(kind) + 12, m.height() + 2)
        tag.moveCenter(low.center())
        tag.moveRight(low.right())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(tag, 3, 3)
        p.setPen(QColor(fg))
        p.drawText(tag, Qt.AlignCenter, kind)
        # 左侧: 状态与最近时间
        color = QColor(TONES[STATUS_TONE.get(d["status"], "idle")][0])
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(low.left(), low.center().y() - 2, 6, 6)
        x = low.left() + 12
        p.setPen(color)
        p.drawText(QRect(x, low.top(), low.width(), half), Qt.AlignVCenter, d["status"])
        x += m.horizontalAdvance(d["status"]) + 8
        room = tag.left() - 6 - x
        if m.horizontalAdvance(d["time"]) <= room:
            p.setPen(QColor(SOFT))
            p.drawText(QRect(x, low.top(), room, half), Qt.AlignVCenter, d["time"])
        p.restore()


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
        self.resize(1120, 760)
        self.db = w.connect()
        self.active = None
        self.selected = None
        self.status = ""
        self.listed = self.shown = None
        self.entries = []
        self.setStyleSheet(STYLE)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.build_side())
        main = QVBoxLayout()
        main.setSpacing(0)
        root.addLayout(main, 1)
        main.addWidget(self.build_bar())
        self.pages = QStackedWidget()
        main.addWidget(self.pages, 1)
        self.pages.addWidget(self.build_new())
        self.pages.addWidget(self.build_detail())
        self.items.currentItemChanged.connect(self.open_item)
        self.items.itemClicked.connect(self.open_item)
        self.mode.currentIndexChanged.connect(self.controls)
        self.goal.textChanged.connect(self.count)
        self.changed.connect(self.refresh)
        self.finished.connect(self.done)
        QShortcut(QKeySequence.New, self, self.show_new)
        QShortcut(QKeySequence.Refresh, self, self.refresh)
        self.set_state("空闲", "idle")
        self.count()
        self.refresh()
        self.pages.setCurrentIndex(1 if self.selected else 0)
        self.controls()

    # ---- 界面搭建 ----
    def button(self, text, fn, name="", tip=""):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setToolTip(tip)
        b.clicked.connect(lambda *_: fn())
        return b

    def build_side(self):
        self.side = QFrame()
        self.side.setObjectName("side")
        box = QVBoxLayout(self.side)
        box.setContentsMargins(0, 16, 0, 14)
        box.setSpacing(10)
        top = QVBoxLayout()
        top.setContentsMargins(16, 0, 16, 0)
        top.setSpacing(12)
        box.addLayout(top)
        brand = QHBoxLayout()
        brand.setSpacing(9)
        top.addLayout(brand)
        mark = QLabel()
        mark.setPixmap(app_icon().pixmap(26, 26))
        brand.addWidget(mark)
        brand.addWidget(label("TrioRelay", "brand"))
        brand.addWidget(label("0.1", "small"))
        brand.addStretch()
        self.add = self.button("＋  新建任务", self.show_new, tip="Ctrl+N")
        top.addWidget(self.add)
        top.addWidget(
            self.button(
                "空间管理", self.show_storage, tip="扫描、预览及清理已登记的任务文件"
            )
        )
        head = QHBoxLayout()
        top.addLayout(head)
        self.total = label("任务历史", "head")
        head.addWidget(self.total)
        head.addStretch()
        head.addWidget(self.button("刷新", self.refresh, "quiet", "F5"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索目标或状态")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        top.addWidget(self.search)
        self.items = QListWidget()
        self.items.setItemDelegate(TaskDelegate(self.items))
        self.items.setMouseTracking(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.items.setAccessibleName("任务历史")
        self.empty = label("", "small", True)
        self.empty.setContentsMargins(16, 4, 16, 0)
        box.addWidget(self.empty)
        box.addWidget(self.items, 1)
        foot = label("记录仅保存在本机。请勿输入敏感内容。", "small", True)
        foot.setContentsMargins(16, 0, 16, 0)
        box.addWidget(foot)
        return self.side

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
        self.state = Elided("state")
        box.addWidget(self.state, 1)
        self.jump = self.button("查看当前任务", self.show_active)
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
        box.addWidget(label("新建任务", "title"))
        box.addWidget(
            label(
                "每轮依次由 Codex 实施、Gemini 检查、Claude 验收。验收通过即结束，否则带着意见进入下一轮。",
                "small",
                True,
            )
        )
        self.busy = label(
            "当前有任务在运行。待它结束或暂停后，才能新建任务。", "hint", True
        )
        set_tone(self.busy, "warn")
        box.addWidget(self.busy)
        box.addSpacing(8)
        box.addWidget(label("运行方式", "head"))
        self.mode = ModePicker()
        box.addWidget(self.mode)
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
                "只选择可分享的独立项目。请先配置 TRIORELAY_BRIDGE，详见 README。",
                "small",
                True,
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
        line.addWidget(label("任务目标", "head"))
        line.addStretch()
        self.counter = label("", "small")
        line.addWidget(self.counter)
        self.goal = QPlainTextEdit()
        self.goal.setMinimumHeight(130)
        self.goal.setMaximumHeight(240)
        self.goal.setTabChangesFocus(True)
        box.addWidget(self.goal, 1)
        box.addSpacing(8)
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
        self.new = self.button("新建并启动", self.start, "primary")
        line.addWidget(self.new)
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
        inner.setContentsMargins(18, 14, 18, 16)
        inner.setSpacing(12)
        line = QHBoxLayout()
        inner.addLayout(line)
        self.turn = label("", "head")
        line.addWidget(self.turn)
        line.addStretch()
        self.ratio = label("", "small")
        line.addWidget(self.ratio)
        line = QHBoxLayout()
        line.setSpacing(10)
        inner.addLayout(line)
        self.cells = []
        for i, (who, what) in enumerate(STAGES):
            cell = QVBoxLayout()
            cell.setSpacing(4)
            line.addLayout(cell, 1)
            mark = QFrame()
            mark.setObjectName("mark")
            mark.setFixedHeight(4)
            cell.addWidget(mark)
            cell.addSpacing(4)
            cell.addWidget(label(who, "stage"))
            cell.addWidget(label(f"{i + 1}. {what}", "small"))
            state = label("", "stageState")
            cell.addWidget(state)
            task = Elided("small", Qt.ElideMiddle)
            cell.addWidget(task)
            self.cells.append((mark, state, task))
        box.addWidget(panel)
        self.facts = QGridLayout()
        self.facts.setHorizontalSpacing(16)
        self.facts.setVerticalSpacing(2)
        box.addLayout(self.facts)
        self.values = []
        for i, name in enumerate(("首次派发", "最近更新", "项目目录")):
            self.facts.addWidget(label(name, "small"), 0, i)
            v = Elided("", Qt.ElideMiddle)
            self.facts.addWidget(v, 1, i)
            self.facts.setColumnStretch(i, (1, 1, 2)[i])
            self.values.append(v)
        # 阅读日志
        panel = QFrame()
        panel.setObjectName("panel")
        inner = QVBoxLayout(panel)
        inner.setContentsMargins(18, 10, 8, 10)
        inner.setSpacing(6)
        line = QHBoxLayout()
        line.setSpacing(4)
        inner.addLayout(line)
        line.addWidget(label("阅读日志", "head"))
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
        self.log.setMinimumHeight(190)
        self.log.setAccessibleName("阅读日志")
        self.follow = True
        bar = self.log.verticalScrollBar()
        bar.actionTriggered.connect(self.scrolled_log)
        bar.rangeChanged.connect(self.stick)
        inner.addWidget(self.log, 1)
        box.addWidget(panel, 1)
        return self.scrolled(body)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.side.setFixedWidth(212 if self.width() < 920 else 272)

    # ---- 导航与状态 ----
    def set_state(self, text, tone):
        self.state.setText(text)
        set_tone(self.state, tone)

    def show_new(self):
        self.pages.setCurrentIndex(0)
        self.items.clearSelection()
        self.controls()
        if self.goal.isEnabled():
            self.goal.setFocus()

    def show_active(self):
        self.selected = self.active
        self.search.clear()
        self.listed = None
        self.pages.setCurrentIndex(1)
        self.refresh()

    def open_item(self, item, *_):
        if item:
            self.pages.setCurrentIndex(1)
            item.setSelected(True)
            self.select(item)

    def count(self):
        n = len(self.goal.toPlainText().strip())
        self.counter.setText(f"{n} / 5000")
        self.counter.setStyleSheet(f"color:{TONES['bad'][0]}" if n > 5000 else "")

    def choose(self):
        p = QFileDialog.getExistingDirectory(self, "选择可共享的项目")
        if p:
            self.folder.setText(p)

    def controls(self):
        idle = self.active is None
        real = self.mode.currentIndex() == 1
        for x in (self.mode, self.limit, self.less, self.more, self.new, self.goal):
            x.setEnabled(idle)
        for x in (self.folder, self.pick):
            x.setEnabled(idle and real)
        self.project.setVisible(real)
        self.busy.setVisible(not idle)
        self.goal.setPlaceholderText(
            "写清目标、允许修改的范围和验收条件。"
            if real
            else "可留空，将使用“本机演示 · 空列表边界检查”。模拟只走流程，不会执行这里的内容。"
        )
        self.notice.setText(
            "点击后会先请你确认。确认前不会发送任何内容。"
            if real
            else "只在本机演示，不会调用任何模型。"
        )
        self.new.setText("新建并启动实派…" if real else "新建并启动模拟")
        self.pause.setVisible(not idle)
        self.pause.setEnabled(not idle and not self.stop.is_set())
        self.jump.setVisible(
            not idle
            and (self.pages.currentIndex() == 0 or self.selected != self.active)
        )
        can = self.selected is not None and self.status in RESUMABLE
        self.resume.setEnabled(idle and can)
        self.resume.setVisible(can and self.selected != self.active)
        self.resume.setToolTip("" if idle else "当前有任务在运行，请等待结束或先暂停")

    def visible_status(self, uid, status):
        # 单窗口运行。库里是“运行中”但本窗口没有在跑，说明上次意外退出
        return "已中断" if status == "运行中" and uid != self.active else status

    def refresh(self):
        times = dict(self.db.execute("select uid,max(stamp) from events group by uid"))
        rows = []
        for uid, raw, status in self.db.execute(
            "select uid,initial,status from jobs order by rowid desc"
        ):
            j = json.loads(raw)
            rows.append(
                (
                    uid,
                    headline(j["goal"]),
                    j["demo"],
                    self.visible_status(uid, status),
                    (times.get(uid) or "")[5:16],
                )
            )
        if rows != self.listed:
            self.listed = rows
            bar = self.items.verticalScrollBar()
            at = bar.value()
            self.items.blockSignals(True)
            self.items.clear()
            index = 0
            for i, (uid, title, demo, status, time) in enumerate(rows):
                kind = "模拟" if demo else "实派"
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
        self.total.setText(f"任务历史  {len(rows)}" if rows else "任务历史")
        self.select(self.items.currentItem())

    def filter(self, *_):
        key = self.search.text().strip().lower()
        hits = 0
        for i in range(self.items.count()):
            item = self.items.item(i)
            hide = key not in item.text().lower()
            item.setHidden(hide)
            hits += not hide
        self.empty.setText(
            "没有匹配的任务。"
            if self.items.count()
            else "还没有任务。可先运行一次模拟，了解流程。"
        )
        self.empty.setVisible(not hits)

    def select(self, item):
        if item:
            self.selected = item.data(Qt.UserRole)
            raw, self.status = self.db.execute(
                "select initial,status from jobs where uid=?", (self.selected,)
            ).fetchone()
            self.job = json.loads(raw)
            rows = self.db.execute(
                "select stamp,detail from events where uid=? order by rowid",
                (self.selected,),
            )
            self.entries = read_events(rows, self.status)
            self.describe()
            self.show_log()
        self.controls()

    # ---- 任务详情 ----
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
        self.badge.setText(shown)
        set_tone(self.badge, tone)
        self.code.setText("编号 " + self.selected[:8])
        self.title.setText(headline(j["goal"]))
        self.turn.setText(f"第 {turn} 轮，最多 {j['limit']} 轮")
        self.ratio.setText(f"本轮已完成 {finished} / 3 个阶段")
        for (mark, state, task), (t, text, rid) in zip(self.cells, cells):
            set_tone(mark, t)
            state.setText(text)
            set_tone(state, t)
            task.setText(rid or "尚无回执")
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
                j["folder"] or "模拟无需项目",
            ),
        ):
            x.setText(text)

    def advice(self, shown, cells):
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
        if shown == "运行中":
            if demo:
                return "正在演示流程，不会调用任何模型。"
            i = next((i for i, c in enumerate(cells) if c[0] == "run"), 0)
            return (
                f"{STAGES[i][0]} 正在{STAGES[i][1]}。收到报告后自动进入下一步。"
                if cells[i][1] == "进行中"
                else f"正在为 {STAGES[i][0]} 做派发前检查。"
            )
        return {
            "通过": "模拟流程已走完，未调用任何模型。"
            if demo
            else "Claude 已验收通过，流程结束。",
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
        if e["kind"] == "send":
            return f"第 {e['step'] // 3 + 1} 轮  {'模拟派发给' if self.job['demo'] else '已派发给'} {STAGES[e['step'] % 3][0]}"
        if e["kind"] == "report":
            return f"{STAGES[e['step'] % 3][0]}  {STAGES[e['step'] % 3][1]}{'（模拟）' if self.job['demo'] else '报告'}"
        return "等待中" if e["kind"] == "wait" else "流程提示"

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
        parts = ["任务目标\n" + self.job["goal"]] if self.view.checkedId() == 0 else []
        parts += [
            f"{e['stamp']}  {self.heading(e)}\n{self.content(e)}"
            for e in self.visible_entries()
        ]
        QApplication.clipboard().setText("\n\n".join(parts))
        self.copy.setText("已复制")
        QTimer.singleShot(1500, self, lambda: self.copy.setText("复制"))

    # ---- 运行控制 ----
    def confirm(self, folder, limit, grants=None):
        return (
            QMessageBox.question(
                self,
                "实际派单",
                f"项目：{folder}\n轮数：最多 {limit} 轮\n{w.gh_scope.describe(grants or [])}\n\n三家模型将共享目标和报告，可修改项目并消耗额度。\n目录限制不等同于系统沙箱。\n\n确认派单并继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def start(self):
        try:
            demo = self.mode.currentIndex() == 0
            folder = self.folder.text() if not demo else ""
            n = self.limit.value()
            grants = []
            if not demo:
                w.api.bridge_path()
                folder = w.allowed(folder)
                if self.push_targets is not None:
                    grants = w.gh_scope.resolve(
                        folder, self.push_targets.text(), self.reply_targets.text()
                    )
                if not self.confirm(folder, n, grants):
                    return
            uid = w.create(
                self.db,
                self.goal.toPlainText().strip()
                or ("本机演示 · 空列表边界检查" if demo else ""),
                folder,
                demo,
                n,
                grants,
            )
            if self.push_targets is not None:
                self.push_targets.clear()
                self.reply_targets.clear()
            self.goal.clear()
            self.launch(uid)
        except Exception as e:
            QMessageBox.warning(self, "检查目标", str(e))

    def restore(self):
        j = json.loads(
            self.db.execute(
                "select initial from jobs where uid=?", (self.selected,)
            ).fetchone()[0]
        )
        if j["demo"] or self.confirm(j["folder"], j["limit"], j.get("grants")):
            self.launch(self.selected)

    def launch(self, uid):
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
        self.search.clear()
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
    if "--demo" in sys.argv:
        window.start()
    sys.exit(app.exec())
