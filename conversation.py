"""Conversation shell for TrioRelay's existing task engine."""

from html import escape
from PySide6.QtCore import Qt, QSize, QEvent, QRectF, QPointF, QTimer
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QPixmap,
    QIcon,
    QShortcut,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QMenuBar,
    QMenu,
    QPushButton,
    QAbstractItemView,
    QStyledItemDelegate,
    QStyle,
    QLabel,
    QListWidget,
    QLineEdit,
    QButtonGroup,
    QStackedWidget,
    QTextBrowser,
    QPlainTextEdit,
    QGraphicsDropShadowEffect,
    QApplication,
    QMessageBox,
    QSizePolicy,
)

STYLE = """
QWidget#root,QFrame#side,QFrame#chrome,QMenuBar {background:#f9f8fa;border:0;color:#505055}
QFrame#sheet {background:white;border:1px solid #e7e6e9;border-top-left-radius:13px;border-bottom-left-radius:13px}
QFrame#side QLabel,QFrame#chrome QLabel {color:#79797e;background:transparent;font-size:14px}
QFrame#side QLabel#wordmark {color:#45454a;font-size:19px;font-weight:700}
QFrame#side QPushButton,QFrame#chrome QPushButton,QFrame#heading QPushButton,QFrame#writer QPushButton {
 background:transparent;border:0;padding:0;color:#46464b;font-size:14px;border-radius:8px}
QFrame#side QPushButton:hover,QFrame#chrome QPushButton:hover,QFrame#heading QPushButton:hover,QFrame#writer QPushButton:hover,QMenuBar::item:selected {background:#edebef}
QFrame#side QPushButton#nav {text-align:left;padding-left:7px}
QFrame#side QPushButton#project {text-align:left;padding-left:9px}
QFrame#side QPushButton#outline {border:1px solid #dedde0;border-radius:16px;color:#222326;font-size:13px}
QFrame#side QLabel#avatar {background:#a87bfa;color:white;border-radius:10px;font-size:12px}
QFrame#side QLineEdit {background:white;border:1px solid #dedde2;color:#222;padding:5px 8px}
QFrame#side QListWidget {background:transparent;border:0;outline:0;padding:0}
QFrame#heading QLabel {font-size:14px;font-weight:600;color:#1d1d20}
QFrame#writer {background:white;border:1px solid #e6e6e8;border-radius:22px}
QFrame#writer QPlainTextEdit {background:transparent;border:0;color:#212124;font-size:14px;padding:0;selection-background-color:#cfe4ff;selection-color:#191919}
QFrame#writer QPushButton#send {background:#2967cc;border-radius:15px}
QFrame#writer QPushButton#send:hover {background:#1854b2}
QFrame#writer QPushButton#mode {color:#b64910;font-size:13px}
QFrame#writer QPushButton#limit {color:#262629;font-size:13px}
QFrame#chrome QPushButton#exit:hover {background:#ef6964}
QMenuBar {font-size:14px;color:#77777d;padding-top:4px}
QMenuBar::item {padding:4px 11px;border-radius:6px}
QMenu {background:white;color:#232326;border:1px solid #ddd;padding:5px}
QMenu::item {padding:6px 18px;border-radius:5px}
QMenu::item:selected {background:#efeff1}
QTextBrowser#thread {background:white;border:0;color:#202124;font-size:14px;selection-background-color:#cce4ff;selection-color:#111}
QScrollBar:vertical {background:transparent;width:7px;margin:0}
QScrollBar::handle:vertical {background:#dfdee2;border-radius:3px;min-height:24px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
"""

# Device-independent, hand-drawn 20x20 symbols. No extra font or image plugins.
PATHS = {
    "new": "11,4 4,4 3,5 3,16 4,17 15,17 16,16 16,10|7,13 8,10 15,3 17,5 10,12 7,13",
    "folder": "2,15 2,5 3,4 8,4 10,6 16,6 17,8|2,15 5,9 18,9 16,16 3,16 2,15",
    "search": "13,13 17,17",
    "filter": "3,5 17,5|6,10 14,10|8,15 12,15",
    "back": "12,5 7,10 12,15",
    "forward": "8,5 13,10 8,15",
    "down": "6,8 10,12 14,8",
    "side": "8,3 8,17",
    "detail": "13,6 13,14",
    "queue": "9,5 17,5|9,10 15,10|9,15 17,15|3,5 5,5|3,10 5,10|3,15 5,15",
    "share": "10,13 10,2|6,6 10,2 14,6|3,11 3,16 4,17 16,17 17,16 17,11",
    "plus": "4,10 16,10|10,4 10,16",
    "send": "10,16 10,4|5,9 10,4 15,9",
    "min": "5,10 15,10",
    "max": "5,5 15,5 15,15 5,15 5,5",
    "exit": "5,5 15,15|15,5 5,15",
    "stop": "6,6 14,6 14,14 6,14 6,6",
    "tools": "10,2 10,4|10,16 10,18|2,10 4,10|16,10 18,10|4,4 6,6|14,14 16,16|4,16 6,14|14,6 16,4",
    "bolt": "11,2 4,11 9,11 8,18 16,8 11,8 11,2",
}


def icon(key):
    pix = QPixmap(60, 60)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.scale(3, 3)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(
        QPen(
            QColor("white" if key in ("send", "stop") else "#434347"),
            1.4,
            Qt.SolidLine,
            Qt.RoundCap,
            Qt.RoundJoin,
        )
    )
    if key in ("side", "detail"):
        p.drawRoundedRect(QRectF(2, 3, 16, 14), 3, 3)
    if key == "search":
        p.drawEllipse(QRectF(3, 3, 11, 11))
    if key == "tools":
        for r in (6, 2):
            p.drawEllipse(QPointF(10, 10), r, r)
    for stroke in PATHS[key].split("|"):
        points = [QPointF(*map(float, s.split(","))) for s in stroke.split()]
        for a, b in zip(points, points[1:]):
            p.drawLine(a, b)
    p.end()
    return QIcon(pix)


def row(parent, name="", margin=0, spacing=3):
    frame = QFrame()
    frame.setObjectName(name)
    box = QHBoxLayout(frame)
    box.setContentsMargins(margin, 0, margin, 0)
    box.setSpacing(spacing)
    parent.addWidget(frame)
    return box


def button(box, key, tip, fn, title="", name="", size=30):
    b = QPushButton(title)
    b.setAccessibleName(tip)
    b.setToolTip(tip)
    b.setObjectName(name)
    b.setFixedHeight(size)
    if not title:
        b.setFixedWidth(size)
    if key:
        b.setIcon(icon(key))
        b.setIconSize(QSize(17, 17))
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: fn())
    box.addWidget(b)
    return b


class History(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, 32)

    def paint(self, p, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        rect = opt.rect.adjusted(0, 1, -4, -1)
        data = index.data(Qt.UserRole + 1)
        selected = opt.state & QStyle.State_Selected
        if selected or opt.state & QStyle.State_MouseOver:
            p.setBrush(QColor("#edebef" if selected else "#f1eff3"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(rect, 10, 10)
        inset = 9
        if data["status"] in ("运行中", "需核查", "测试失败", "已中断"):
            p.setBrush(QColor("#3779dc" if data["status"] == "运行中" else "#d38723"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(rect.left() + 8, rect.center().y()), 3, 3)
            inset = 18
        p.setPen(QColor("#212124" if selected else "#49494e"))
        p.setFont(opt.font)
        area = rect.adjusted(inset, 0, -8, 0)
        p.drawText(
            area,
            Qt.AlignLeft | Qt.AlignVCenter,
            opt.fontMetrics.elidedText(data["title"], Qt.ElideRight, area.width()),
        )
        p.restore()


def sidebar(s):
    s.side = QFrame()
    s.side.setObjectName("side")
    box = QVBoxLayout(s.side)
    box.setContentsMargins(8, 0, 8, 10)
    box.setSpacing(2)
    brand = row(box, margin=7)
    mark = QLabel("TrioRelay")
    mark.setObjectName("wordmark")
    mark.setFixedHeight(46)
    brand.addWidget(mark)
    button(brand, "down", "运行设置", lambda: s.shell.options(), size=22)
    brand.addStretch()
    button(brand, "filter", "筛选任务", lambda: s.shell.filters())
    button(brand, "search", "搜索任务", lambda: s.shell.search())
    s.groups = QButtonGroup(s)
    for i in range(4):
        b = QPushButton(s.side)
        b.setCheckable(True)
        b.hide()
        s.groups.addButton(b, i)
    s.groups.button(0).setChecked(True)
    s.groups.idClicked.connect(s.filter)
    s.add = button(
        box, "new", "新聊天", lambda: s.shell.live.open(), "  新聊天", "nav", 32
    )
    button(box, "folder", "项目工作台", s.open_board, "  项目工作台", "nav", 32)
    s.search = QLineEdit()
    s.search.setPlaceholderText("搜索任务、状态或编号")
    s.search.setClearButtonEnabled(True)
    s.search.textChanged.connect(s.filter)
    s.search.hide()
    s.project_box = QVBoxLayout()
    box.addLayout(s.project_box)
    s.chat_search = QLineEdit()
    s.chat_search.setPlaceholderText("搜索聊天")
    s.chat_search.setAccessibleName("搜索聊天历史")
    s.chat_search.setClearButtonEnabled(True)
    s.chat_search.textChanged.connect(lambda _: s.shell.live.history())
    s.chat_search.hide()
    box.addWidget(s.chat_search)
    s.chats = QListWidget()
    s.chats.setStyleSheet(
        "QListWidget::item {height:31px;padding-left:10px;border-radius:9px;color:#49494e} QListWidget::item:selected {background:#eae9ed;color:#202124}"
    )
    s.chats.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.chats.itemClicked.connect(lambda item: s.shell.live.open(item.data(Qt.UserRole)))
    s.chats.hide()
    box.addWidget(s.chats)
    box.addSpacing(12)
    s.recent = QLabel("最近")
    s.recent.setContentsMargins(9, 2, 0, 5)
    box.addWidget(s.recent)
    s.empty = QLabel()
    s.empty.setWordWrap(True)
    s.empty.setContentsMargins(9, 5, 10, 6)
    box.addWidget(s.empty)
    s.reset = button(box, None, "重置搜索", s.reset_search, "查看全部任务")
    s.items = QListWidget()
    s.items.setItemDelegate(History(s.items))
    s.items.setMouseTracking(True)
    s.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.items.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    s.items.setAccessibleName("任务历史")
    box.addWidget(s.items, 1)
    foot = row(box, margin=7)
    avatar = QLabel("T")
    avatar.setObjectName("avatar")
    avatar.setAlignment(Qt.AlignCenter)
    avatar.setFixedSize(20, 20)
    foot.addWidget(avatar)
    s.local_notice = button(
        foot, None, "管理订阅账号", lambda: s.shell.live.accounts(), " 订阅账号"
    )
    foot.addStretch()
    button(foot, "folder", "空间管理", s.show_storage)
    s.setup_button = button(foot, "tools", "工具检测", s.setup_tools)
    box.addSpacing(6)
    button(
        box,
        "queue",
        "打开任务收件箱",
        lambda: s.shell.filters(),
        "  任务收件箱",
        "outline",
        33,
    )
    return s.side


class Shell(QWidget):
    def __init__(self, s, side, bar):
        super().__init__(s)
        self.s = s
        self.last = None
        self.setMouseTracking(True)
        grid = QVBoxLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        chrome = row(grid, "chrome", 6, 1)
        self.chrome = chrome.parentWidget()
        self.chrome.setFixedHeight(35)
        button(chrome, "side", "显示或隐藏侧栏", self.toggle)
        self.prev = button(chrome, "back", "上一条任务", lambda: self.move_history(1))
        self.next = button(
            chrome, "forward", "下一条任务", lambda: self.move_history(-1)
        )
        menus = QMenuBar()
        menus.setNativeMenuBar(False)
        chrome.addWidget(menus)
        chrome.addStretch()
        button(chrome, "min", "最小化", s.showMinimized, size=34)
        button(chrome, "max", "最大化或还原", self.maximize, size=34)
        button(chrome, "exit", "关闭", s.close, name="exit", size=34)
        body = QHBoxLayout()
        body.setSpacing(0)
        grid.addLayout(body, 1)
        body.addWidget(side)
        card = QFrame()
        card.setObjectName("sheet")
        body.addWidget(card, 1)
        column = QVBoxLayout(card)
        column.setContentsMargins(1, 1, 1, 1)
        column.setSpacing(0)
        head = row(column, "heading", 17, 4)
        head.parentWidget().setFixedHeight(47)
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.title, 1)
        self.copy = button(head, "share", "复制当前记录", self.copy_current)
        self.info = button(head, "queue", "执行进度、验收证据与代码差异", self.details)
        button(head, "detail", "切换任务设置与对话", self.flip)
        self.stack = QStackedWidget()
        column.addWidget(self.stack, 1)
        self.chat = QWidget()
        self.chat.setObjectName("chat")
        self.stack.addWidget(self.chat)
        feed = QVBoxLayout(self.chat)
        feed.setContentsMargins(0, 0, 0, 12)
        feed.setSpacing(4)
        self.thread = QTextBrowser()
        self.thread.setObjectName("thread")
        self.welcome = QLabel(self.chat)
        self.welcome.setAlignment(Qt.AlignCenter)
        self.welcome.setStyleSheet("font-size:24px;font-weight:600;color:#222326")
        self.welcome.hide()
        self.thread.setOpenLinks(False)
        self.thread.anchorClicked.connect(lambda u: self.details(int(u.path())))
        self.thread.setMinimumSize(30, 36)
        self.thread.document().setDocumentMargin(0)
        feed.addWidget(self.thread, 1)
        feed.addWidget(self.welcome, 1)
        self.bottom = QPushButton(self.chat)
        self.bottom.setIcon(icon("down"))
        self.bottom.setFixedSize(32, 32)
        self.bottom.setToolTip("跳到最新消息")
        self.bottom.setStyleSheet(
            "QPushButton {border-radius:16px;background:white;border:1px solid #ddd;padding:0} QPushButton:hover {background:#f4f4f4}"
        )
        scroll = self.thread.verticalScrollBar()
        self.bottom.clicked.connect(lambda: scroll.setValue(scroll.maximum()))
        self.bottom.hide()
        scroll.rangeChanged.connect(self.jump_state)
        scroll.valueChanged.connect(self.jump_state)
        self.writer = QFrame()
        self.writer.setObjectName("writer")
        self.writer.setMaximumWidth(740)
        self.writer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        shadow = QGraphicsDropShadowEffect(self.writer)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(0, 0, 0, 19))
        self.writer.setGraphicsEffect(shadow)
        self.base = QHBoxLayout()
        self.base.addWidget(self.writer)
        feed.addLayout(self.base)
        inner = QVBoxLayout(self.writer)
        inner.setContentsMargins(11, 12, 10, 8)
        inner.setSpacing(8)
        self.input = QPlainTextEdit()
        self.input.setTabChangesFocus(True)
        self.input.setFixedHeight(44)
        self.input.document().setDocumentMargin(3)
        self.input.setPlaceholderText("和 TrioRelay 一起工作")
        inner.addWidget(self.input)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        inner.addLayout(tools)
        button(tools, "plus", "选择项目和运行设置", self.options)
        self.mode = button(
            tools, None, "项目和协作设置", self.options, "选择项目", "mode"
        )
        tools.addStretch()
        self.round = button(
            tools, "bolt", "模型分工和轮数", self.options, "三模型协作", "limit"
        )
        self.send = button(tools, "send", "新建并运行任务", self.submit, name="send")
        self.input.textChanged.connect(self.edit)
        s.folder.textChanged.connect(self.sync)
        s.limit.valueChanged.connect(self.sync)
        advanced = QWidget()
        old = QVBoxLayout(advanced)
        old.setContentsMargins(0, 0, 0, 0)
        old.setSpacing(0)
        old.addWidget(bar)
        old.addWidget(s.pages, 1)
        self.stack.addWidget(advanced)
        from chat_ui import Live

        self.live = Live(self, button, icon)
        self.stack.addWidget(self.live)
        for title, actions in [
            (
                "文件",
                [
                    ("新聊天", self.live.open),
                    ("订阅账号", self.live.accounts),
                    ("项目工作台", s.open_board),
                    ("运行设置", self.options),
                    ("关闭", s.close),
                ],
            ),
            (
                "编辑",
                [
                    ("撤销", lambda: self.editor().undo()),
                    ("复制记录", self.copy_current),
                    ("粘贴到输入框", lambda: self.editor().paste()),
                ],
            ),
            (
                "视图",
                [
                    ("侧边栏", self.toggle),
                    ("搜索", self.search),
                    ("任务详情", self.details),
                    ("刷新", s.refresh),
                ],
            ),
            (
                "帮助",
                [
                    ("工具检测", s.setup_tools),
                    ("空间管理", s.show_storage),
                    ("关于 TrioRelay", self.help),
                ],
            ),
        ]:
            m = menus.addMenu(title)
            for name, fn in actions:
                m.addAction(name).triggered.connect(lambda checked=False, f=fn: f())
        QShortcut(QKeySequence.Find, s, self.search)
        QApplication.instance().installEventFilter(self)
        self.projects()
        QTimer.singleShot(0, self, self.arrange)

    def editor(self):
        return self.live.input if self.live.active() else self.input

    def copy_current(self):
        if self.live.active():
            QApplication.clipboard().setText(self.live.view.toPlainText())
        else:
            self.s.copy_log()

    def projects(self):
        box = self.s.project_box
        while box.count():
            box.takeAt(0).widget().deleteLater()
        if self.s.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plans'"
        ).fetchone():
            import board
            for pid, name, _ in board.manual_projects(self.s.db, recent=True):
                text = self.fontMetrics().elidedText(name, Qt.ElideRight, 145)
                button(
                    box,
                    "folder",
                    name,
                    lambda p=pid: self.s.open_board(p),
                    "  " + text,
                    "project",
                    31,
                )

    def help(self):
        QMessageBox.information(
            self.s,
            "TrioRelay",
            "在聊天中和 GPT 商量方案，确定后说「按方案执行」。确认项目和权限后自动组队，进度回到原对话。",
        )

    def eventFilter(self, obj, e):
        if obj is self.chat and e.type() == QEvent.Resize:
            self.arrange()
        if (
            obj is self.input
            and e.type() == QEvent.KeyPress
            and e.key() in (Qt.Key_Return, Qt.Key_Enter)
            and not e.modifiers()
        ):
            if not self.s.active:
                self.submit()
            return True
        if obj is self.chrome:
            if e.type() == QEvent.MouseButtonDblClick:
                self.maximize()
                return True
            if e.type() == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                self.s.windowHandle().startSystemMove()
                return True
        if (
            e.type() == QEvent.MouseButtonPress
            and e.button() == Qt.LeftButton
            and isinstance(obj, QWidget)
            and obj.window() is self.s
            and not self.s.isMaximized()
        ):
            p = self.s.mapFromGlobal(e.globalPosition().toPoint())
            edges = Qt.Edge(0)
            if p.x() < 5:
                edges |= Qt.LeftEdge
            if p.x() > self.s.width() - 6:
                edges |= Qt.RightEdge
            if p.y() < 5:
                edges |= Qt.TopEdge
            if p.y() > self.s.height() - 6:
                edges |= Qt.BottomEdge
            if edges:
                return self.s.windowHandle().startSystemResize(edges)
        return False

    def maximize(self):
        self.s.showNormal() if self.s.isMaximized() else self.s.showMaximized()

    def arrange(self):
        self.s.side.setFixedWidth(260 if self.s.width() >= 1000 else 210)
        gap = max(18, (self.chat.width() - 740) // 2)
        self.base.setContentsMargins(gap, 4, gap, 1)
        self.thread.setViewportMargins(gap, 4, gap - 7, 6)
        self.round.setVisible(self.s.width() > 810)
        self.update_title()
        self.jump_state()

    def jump_state(self, *_):
        bar = self.thread.verticalScrollBar()
        self.bottom.move(self.chat.width() // 2 - 16, self.thread.height() - 39)
        self.bottom.setVisible(bar.maximum() - bar.value() > 32)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "thread"):
            self.arrange()

    def update_title(self):
        if hasattr(self, "live") and self.live.active():
            self.live.header()
            return
        title = (
            self.s.title.text()
            if self.s.pages.currentIndex() == 1 and self.s.selected
            else "协作任务"
        )
        self.title.setText(
            self.title.fontMetrics().elidedText(
                title, Qt.ElideRight, max(50, self.title.width() - 4)
            )
        )
        self.title.setToolTip(title)

    def toggle(self):
        self.s.side.setVisible(self.s.side.isHidden())
        self.layout().activate()
        self.arrange()

    def move_history(self, step):
        items = self.s.items
        i = items.currentRow() + step
        while 0 <= i < items.count():
            if not items.item(i).isHidden():
                items.setCurrentRow(i)
                break
            i += step

    def filters(self):
        menu = QMenu(self)
        for b in self.s.groups.buttons():
            action = menu.addAction(b.text())
            action.setCheckable(True)
            action.setChecked(b.isChecked())
            action.triggered.connect(lambda checked=False, btn=b: btn.click())
        menu.exec(self.s.cursor().pos())

    def search(self):
        self.s.side.show()
        entry = self.s.search
        if entry.isVisible() and entry.hasFocus():
            entry.clear()
            entry.hide()
        else:
            entry.show()
            entry.setFocus()
            entry.selectAll()

    def options(self):
        self.s.settings_dialog.open()

    def details(self, tab=0):
        if self.live.active():
            self.live.accounts()
            return
        if not self.s.selected:
            self.options()
            return
        self.s.pages.setCurrentIndex(1)
        self.s.tabs.setCurrentIndex(tab)
        self.s.controls()
        self.stack.setCurrentIndex(1)

    def flip(self):
        if self.live.active():
            self.options()
            self.return_live = True
            return
        if self.stack.currentIndex() == 1 and getattr(self, "return_live", False):
            self.return_live = False
            self.stack.setCurrentWidget(self.live)
            self.live.render()
            return
        if self.stack.currentIndex():
            self.back()
        elif self.s.pages.currentIndex() == 1:
            self.details()
        else:
            self.options()

    def back(self):
        self.return_live = False
        self.s.chats.clearSelection()
        self.stack.setCurrentIndex(0)
        self.sync()
        self.input.setFocus()

    def edit(self):
        self.input.setFixedHeight(
            min(155, max(44, self.input.document().blockCount() * 22 + 10))
        )

    def submit(self):
        if self.s.active:
            self.s.halt()
        elif not self.input.toPlainText().strip():
            self.input.setFocus()
        elif not self.s.folder.text():
            self.options()
        else:
            self.s.start()

    def sync(self, *_):
        s = self.s
        if self.live.active():
            self.live.sync()
            return
        self.info.setToolTip("执行进度、验收证据与代码差异")
        self.copy.setToolTip("复制当前记录")
        self.update_title()
        folder = s.folder.text()
        self.mode.setText(self.mode.fontMetrics().elidedText(folder.replace(chr(92), "/").rstrip("/").split("/")[-1] or "选择项目", Qt.ElideMiddle, 142))
        self.mode.setToolTip(folder or "选择项目和协作设置")
        self.round.setText(f" 三模型协作  ·  {s.limit.value()} 轮  ⌄")
        self.send.setIcon(icon("stop" if s.active else "send"))
        self.send.setToolTip(
            "暂停后续派单"
            if s.active
            else "新建独立任务 · Enter 发送，Shift+Enter 换行"
        )
        self.send.setEnabled(not s.active or not s.stop.is_set())
        self.mode.setEnabled(not s.active)
        self.input.setPlaceholderText(
            "写下下一项任务，当前任务结束后发送"
            if s.active
            else "描述任务，Enter 发送，Shift+Enter 换行"
        )
        self.copy.setEnabled(bool(s.selected) and s.pages.currentIndex() == 1)
        s.recent.setText(("最近", "待处理", "运行中", "已归档")[s.groups.checkedId()])
        has_task = s.pages.currentIndex() == 1 and bool(s.selected)
        self.welcome.setVisible(not has_task)
        self.thread.setVisible(has_task)
        if not has_task:
            self.last = None
            self.bottom.hide()
            msg = (
                "没有匹配的任务" if s.pages.currentIndex() == 2 else "今天想完成什么？"
            )
            self.welcome.setText(msg)
            return
        key = (s.selected, len(s.entries), s.status, s.badge.text(), s.hint.text())
        if self.last == key:
            return
        bar = self.thread.verticalScrollBar()
        old = bar.value()
        follow = (
            self.last is None or self.last[0] != s.selected or bar.maximum() - old < 32
        )
        self.last = key
        self.render()
        bar.setValue(bar.maximum() if follow else old)

    def render(self):
        s = self.s
        html = [
            '<table align="right" bgcolor="#f3f3f4" cellspacing="0" cellpadding="8"><tr><td>'
            + escape(s.job["goal"]).replace("\n", "<br>")
            + '</td></tr></table><br clear="all">'
        ]

        def para(text, style=""):
            return f'<p style="line-height:125%;margin:2px 0;{style}">{escape(text).replace(chr(10), "<br>")}</p>'

        html.append(
            para(
                s.badge.text() + "   ·   " + s.ratio.text(),
                "color:#858589;margin-top:10px",
            )
        )
        for e in s.entries:
            if e["kind"] in ("report", "legacy", "note", "ledger"):
                html.append(
                    para(s.heading(e), "font-weight:600;font-size:15px;margin-top:12px;margin-bottom:1px")
                )
                html.append(para(s.content(e)))
        html.append(para(s.hint.text()))
        links = [
            '<a style="text-decoration:none;color:#1769c6" href="'
            + str(i)
            + '">'
            + name
            + "</a>"
            for i, name in enumerate(["运行记录", "验收证据", "代码差异"])
        ]
        html.append(
            '<p style="margin-top:10px">' + " &nbsp; · &nbsp; ".join(links) + "</p>"
        )
        self.thread.setHtml("".join(html))
