"""Local account overview. Quotas are observations, never billing estimates."""

from datetime import datetime
from math import isfinite
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QCheckBox,
    QFrame,
    QLabel,
    QHBoxLayout,
    QVBoxLayout,
    QGridLayout,
    QProgressBar,
    QMenu,
    QPushButton,
    QInputDialog,
    QScrollArea,
    QWidget,
    QGraphicsDropShadowEffect,
    QSizePolicy,
)

STYLE = """
QFrame#surface { background:#fafafb; border:1px solid #dedfe4; border-radius:18px }
QFrame#surface QLabel {color:#22262f;background:transparent;font-size:13px}
QFrame#surface QLabel#title {font-size:20px;font-weight:700}
QFrame#surface QLabel#caption {font-size:12px;color:#727985}
QFrame#surface QLabel#section {font-size:14px;font-weight:600}
QFrame#surface QLabel#name {font-size:14px;font-weight:600}
QFrame#surface QLabel#amount {font-size:13px;font-weight:600}
QFrame#surface QScrollArea, QWidget#rows {background:transparent;border:none}
QFrame#group {background:white;border:1px solid #e4e5e9;border-radius:13px}
QFrame#head {background:#f1f3f6;border-top-left-radius:12px;border-top-right-radius:12px}
QFrame#divider {background:#eceef2;border:0}
QFrame#surface QPushButton {color:#323944;background:white;border:1px solid #dde0e6;
    border-radius:8px;padding:0;font-size:13px;font-weight:500}
QFrame#surface QPushButton:hover {background:#f2f5fc;border-color:#b7c7e6}
QFrame#surface QPushButton:disabled {color:#a5aab2;background:#f5f6f8}
QFrame#surface QPushButton#main:enabled {color:white;background:#2467db;border-color:#2467db}
QFrame#surface QPushButton#main:hover {background:#175ac0}
QFrame#surface QPushButton#more {border:0;background:transparent;font-size:18px;color:#616c7a}
QFrame#surface QPushButton#more:hover {background:#eef1f6}
QFrame#surface QPushButton#link {background:transparent;border:0;color:#2361ba;font-size:12px}
QFrame#surface QLabel#alert {color:#963e20;background:#fff2eb;border-radius:8px;padding:8px 12px}
QFrame#surface QProgressBar {background:#e8edf5;border:none;border-radius:4px}
QFrame#surface QProgressBar::chunk {background:#367bea;border-radius:4px}
QFrame#surface QProgressBar[low="true"]::chunk {background:#db8b28}
"""


def timestamp(raw):
    if raw is None:
        return None
    try:
        if isinstance(raw, str):
            return datetime.fromisoformat(raw).timestamp()
        return datetime.fromtimestamp(raw).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def bridge_profile(agent):
    quota = agent.get("quota") or {}
    windows = []
    if not quota.get("stale") and quota.get("status") != "unknown":
        for w in quota.get("windows") or []:
            minutes = {"5h": 300, "weekly": 10080}.get(w.get("name"))
            windows.append(
                dict(
                    windowDurationMins=minutes,
                    remaining=w.get("remaining_percent"),
                    resetsAt=w.get("resets_at"),
                )
            )
    return {"available": agent.get("available") is True, "windows": windows}


def quotas(info):
    values = [None, None]
    for window in (info or {}).get("windows") or []:
        minutes = window.get("windowDurationMins")
        if minutes not in (300, 10080):
            continue
        value = window.get("remaining", window.get("usedPercent"))
        if (
            type(value) not in (int, float)
            or not 0 <= value <= 100
            or not isfinite(value)
        ):
            continue
        reset = timestamp(window.get("resetsAt"))
        if reset is not None and reset <= time.time():
            continue
        remaining = value if "remaining" in window else 100 - value
        values[int(minutes == 10080)] = (min(100, max(0, remaining)), reset)
    return values


def label(text="", name="caption"):
    out = QLabel(text)
    out.setObjectName(name)
    out.setTextFormat(Qt.PlainText)
    return out


def action(text, fn, width=68, style=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setAutoDefault(False)
    b.setFixedSize(width, 30)
    b.clicked.connect(lambda: fn())
    b.setCursor(Qt.PointingHandCursor)
    return b


def badge(widget, text, fg, bg, radius=10):
    widget.setText(text)
    widget.setAlignment(Qt.AlignCenter)
    widget.setStyleSheet(
        f"QLabel#{widget.objectName()} {{color:{fg};background:{bg};border-radius:{radius}px;font-size:12px;font-weight:600;padding:2px 8px}}"
    )


class Meter(QWidget):
    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setSpacing(3)
        box.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        top.addWidget(self.bar, 1)
        self.amount = label("", "amount")
        self.amount.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.amount.setMinimumWidth(44)
        top.addWidget(self.amount)
        box.addLayout(top)
        self.reset = label()
        box.addWidget(self.reset)

    def display(self, entry, empty):
        if entry is None:
            self.bar.hide()
            self.amount.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.amount.setText("—")
            self.reset.setText(empty)
            return
        remaining, reset = entry
        self.bar.show()
        self.bar.setValue(round(remaining * 10))
        self.bar.setProperty("low", remaining <= 20)
        self.bar.style().polish(self.bar)
        self.amount.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.amount.setText(f"{remaining:g}%")
        self.reset.setText(
            datetime.fromtimestamp(reset).strftime("%m/%d %H:%M 重置")
            if reset
            else "重置时间未知"
        )


class Accounts(QDialog):
    def __init__(self, live):
        super().__init__(live, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("订阅账号")
        self.live = live
        self.setStyleSheet(STYLE)
        self.cards = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(15, 15, 15, 15)
        self.surface = QFrame()
        self.surface.setObjectName("surface")
        shadow = QGraphicsDropShadowEffect(self.surface)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(23, 29, 44, 48))
        shadow.setOffset(0, 4)
        self.surface.setGraphicsEffect(shadow)
        outer.addWidget(self.surface)
        box = QVBoxLayout(self.surface)
        box.setContentsMargins(22, 18, 22, 15)
        box.setSpacing(12)
        title = QHBoxLayout()
        title.addWidget(label("订阅账号", "title"))
        title.addStretch()
        self.updated = label()
        title.addWidget(self.updated)
        self.setup_btn = action("工具检测", self.tools, 72, "link")
        self.setup_btn.setVisible(not live.accounts_only)
        title.addWidget(self.setup_btn)
        self.add_btn = action("＋ 添加账号", self.add_account, 105, "main")
        title.addWidget(self.add_btn)
        close = action("", self.reject, 30)
        close.setIcon(live.icon("exit"))
        close.setAccessibleName("关闭")
        title.addSpacing(8)
        title.addWidget(close)
        box.addLayout(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        rows = QWidget()
        rows.setObjectName("rows")
        content = QVBoxLayout(rows)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(10)
        scroll.setWidget(rows)
        box.addWidget(scroll, 1)
        live.actions = []
        live.labels = []
        panel = QFrame()
        panel.setObjectName("group")
        content.addWidget(panel)
        grid = QGridLayout(panel)
        grid.setContentsMargins(1, 1, 1, 1)
        grid.setVerticalSpacing(0)
        grid.setHorizontalSpacing(14)
        head = QFrame()
        head.setObjectName("head")
        head.setFixedHeight(35)
        grid.addWidget(head, 0, 0, 1, 6)
        for j, name in enumerate(
            ["     账号", "5 小时剩余", "本周剩余", "状态", "操作"]
        ):
            grid.addWidget(label(name), 0, j, Qt.AlignVCenter)
        for col, weight in enumerate([32, 22, 22]):
            grid.setColumnStretch(col, weight)
        grid.setColumnMinimumWidth(0, 205)
        grid.setColumnMinimumWidth(1, 122)
        grid.setColumnMinimumWidth(2, 122)

        self.grid = grid
        self.scroll = scroll
        for index in range(len(live.names)):
            self.add_row(index)
        content.addStretch()
        self.feedback = label("", "alert")
        self.feedback.setWordWrap(True)
        box.addWidget(self.feedback)
        self.auto_switch = QCheckBox("GPT 额度用尽后自动切换到下一个可用账号")
        self.auto_switch.setChecked(live.auto_switch)
        self.auto_switch.toggled.connect(live.set_switch)
        box.addWidget(self.auto_switch)
        note = label("按列表顺序切换。旧对话和附件不会转发，已发送的消息不会重发。时间为本地时间。")
        note.setWordWrap(True)
        box.addWidget(note)
        area = live.screen().availableGeometry()
        self.resize(min(930, area.width() - 18), min(525, area.height() - 24))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(15000)

    def add_row(self, i):
        grid = self.grid
        live = self.live
        if live.accounts_only and i in (2, 3):
            self.cards.append(None)
            live.actions.append(None)
            return
        if i:
            divider = QFrame()
            divider.setObjectName("divider")
            divider.setFixedHeight(1)
            grid.addWidget(divider, 2 * i, 0, 1, 6)
        pos = i
        style = i if i < 4 else 1
        row = 1 + 2 * pos
        identity = QHBoxLayout()
        identity.setContentsMargins(15, 0, 0, 0)
        identity.setSpacing(9)
        avatar = label(["G", "G", "C", "✦"][style], "avatar")
        avatar.setFixedSize(36, 36)
        avatar.setAlignment(Qt.AlignCenter)
        bg, fg = [
            ("#d9f5eb", "#087d5e"),
            ("#e5edff", "#315fb8"),
            ("#ffe9dd", "#ac5023"),
            ("#ede7ff", "#734dd0"),
        ][style]
        avatar.setStyleSheet(
            f"QLabel#avatar {{color:{fg};background:{bg};border-radius:18px;font-size:17px;font-weight:600}}"
        )
        identity.addWidget(avatar)
        text = QVBoxLayout()
        text.setSpacing(3)
        first = QHBoxLayout()
        name = label("", "name")
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        first.addWidget(name, 1)
        plan = label("", "plan")
        plan.setFixedHeight(21)
        first.addWidget(plan)
        text.addLayout(first)
        sub = label()
        text.addWidget(sub)
        identity.addLayout(text, 1)
        grid.addLayout(identity, row, 0, Qt.AlignVCenter)
        grid.setRowMinimumHeight(row, 76)
        meters = [Meter(), Meter()]
        for j, meter in enumerate(meters):
            grid.addWidget(meter, row, j + 1, Qt.AlignVCenter)
        state = label("", "stateChip")
        state.setFixedHeight(25)
        grid.addWidget(state, row, 3, Qt.AlignLeft | Qt.AlignVCenter)
        btn = action("", lambda i=i: live.request(i), 76, "main" if i == 0 else "")
        grid.addWidget(btn, row, 4)
        more = action("⋮", lambda i=i: self.menu(i), 26, "more")
        more.setAccessibleName("账号选项")
        grid.addWidget(more, row, 5, Qt.AlignLeft)
        live.actions.append(btn)
        live.labels.append(meters[0].amount)
        self.cards.append((name, plan, sub, meters, state, more))

    def add_account(self):
        if self.live.busy:
            return
        menu = QMenu(self)
        new = menu.addAction("ChatGPT · 新建独立登录")
        claude = menu.addAction("Claude · 连接本机账号")
        gemini = menu.addAction("Gemini · 连接本机账号")
        if self.live.accounts_only:
            claude.setVisible(False)
            gemini.setVisible(False)
        choice = menu.exec(self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft()))
        menu.deleteLater()
        if choice == new:
            name, ok = QInputDialog.getText(
                self,
                "添加账号",
                "账号别名（最多 18 字）",
                text=f"账号 {len(self.live.names) - 1}",
            )
            if ok and name.strip():
                if name.strip()[:18] in self.live.names:
                    self.feedback.setText("该别名已使用，请换一个名称")
                    self.feedback.show()
                    return
                i = self.live.create_profile(name)
                self.add_row(i)
                self.refresh()
                QTimer.singleShot(
                    0,
                    self,
                    lambda: self.scroll.ensureWidgetVisible(self.live.actions[i]),
                )
                self.live.request(i)
        elif choice in (claude, gemini):
            self.live.request(2 if choice == claude else 3)

    def tools(self):
        if not self.live.busy:
            self.live.s.setup_tools()

    def menu(self, i):
        more = self.cards[i][-1]
        menu = QMenu(self)
        rename = menu.addAction("修改别名")
        chosen = menu.exec(more.mapToGlobal(more.rect().bottomLeft()))
        if chosen == rename:
            text, ok = QInputDialog.getText(
                self,
                "修改别名",
                "仅在本机显示，最多 18 个字符",
                text=self.live.names[i],
            )
            if ok and text.strip():
                self.live.rename(i, text.strip()[:18])
        menu.deleteLater()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().y() < 76:
            self.windowHandle().startSystemMove()
        else:
            super().mousePressEvent(event)

    def refresh(self):
        live = self.live
        self.auto_switch.setEnabled(not live.busy)
        self.add_btn.setEnabled(not live.busy)
        self.setup_btn.setEnabled(not live.busy)
        errors = live.account_errors
        target = getattr(live, "target", -1)
        self.updated.setText("本机时间  ·  " + datetime.now().strftime("%H:%M"))
        warning = next(
            (live.names[i] + " · " + errors[i] for i in reversed(errors)), ""
        )
        self.feedback.setText(warning)
        self.feedback.setVisible(bool(warning))
        for i, card in enumerate(self.cards):
            if card is None:
                continue
            name, plan, sub, meters, state, more = card
            is_gpt = i not in (2, 3)
            info = live.profiles.get(i) if is_gpt else live.workers.get(i)
            button = live.actions[i]
            name.setToolTip(live.names[i])
            name.setText(
                name.fontMetrics().elidedText(live.names[i], Qt.ElideRight, 104)
            )
            plan.setVisible(is_gpt and bool(info))
            if info and is_gpt:
                badge(plan, str(info["plan"]).upper()[:10], "#255fbe", "#e9f1ff", 6)
            detail = [
                "Codex · 默认配置",
                "Codex · 独立配置",
                "Claude Code",
                "Antigravity",
            ][i if i < 4 else 1]
            if info and is_gpt:
                detail = "ChatGPT · " + info["identity"][:6]
            elif is_gpt and i in live.remembered:
                row = live.db.execute("SELECT owner FROM chat_accounts WHERE slot=?", (i,)).fetchone()
                if row:
                    detail = "已保存 · " + row[0][:6]
            sub.setText(detail)
            observed = live.observed.get(i)
            tip = "更新于 " + observed if observed else "尚未获取"
            sub.setToolTip(tip)
            data = quotas(info)
            expired = {
                w.get("windowDurationMins")
                for w in (info or {}).get("windows", [])
                if w.get("resetsAt") is not None
                and timestamp(w["resetsAt"]) <= time.time()
            }
            for j, meter in enumerate(meters):
                empty = "未获取" if not info else "额度未知"
                if (300, 10080)[j] in expired:
                    empty = "待刷新"
                if i in errors and info:
                    meter.display(None, "更新失败")
                else:
                    meter.display(data[j], empty)
                meter.setToolTip(tip)
            status = "未连接" if is_gpt else "未检查"
            title = "连接" if is_gpt else "检查"
            if is_gpt and info is None and i in live.remembered:
                title, status = "恢复", "已记住"
            colors = ("#686f7c", "#eff1f4")
            if info is not None and is_gpt and not info:
                title, status = "官方登录", "未登录"
            elif info:
                if is_gpt:
                    title, status = (
                        ("刷新", "使用中") if live.slot == i else ("切换", "就绪")
                    )
                else:
                    title, status = (
                        "刷新",
                        "可调用" if info.get("available") else "不可用",
                    )
                colors = (
                    ("#2460bf", "#eaf2ff")
                    if status == "就绪"
                    else ("#087550", "#e3f6ec")
                )
                if status == "不可用" or any(e and e[0] == 0 for e in data):
                    if status != "不可用":
                        status = "已用尽"
                    colors = ("#ad551c", "#fff1db")
            active = (live.busy in ("inspect", "login") and target == i
                      if is_gpt else live.checking_workers)
            if i in errors:
                title, status = "重试", "已保存" if i in live.remembered else "失败"
                colors = ("#b23d31", "#ffebe8")
            if active:
                status = "登录中" if is_gpt and live.busy == "login" else "检查中"
                title = "取消登录" if is_gpt and live.busy == "login" else "请稍候"
                colors = ("#265ec7", "#eaf1ff")
            button.setText(title)
            button.setEnabled((not live.busy or (active and live.busy == "login")) if is_gpt else not active)
            button.setAccessibleName(live.names[i] + " " + title)
            more.setEnabled(not live.busy)
            badge(state, status, *colors, 11)
            state.setToolTip(tip)
