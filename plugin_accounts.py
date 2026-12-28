"""Standalone account-switching chat. No team, git or job store."""

import sqlite3
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QLineEdit,
    QPushButton,
    QLabel,
    QStackedWidget,
    QStyle,
)
from chat_ui import Live


def icon(key):
    return QApplication.style().standardIcon(
        {
            "send": QStyle.SP_ArrowUp,
            "stop": QStyle.SP_MediaStop,
            "plus": QStyle.SP_FileDialogNewFolder,
        }.get(key, QStyle.SP_FileDialogInfoView)
    )


def button(layout, key, tip, fn, title="", name=""):
    b = QPushButton(title)
    b.setObjectName(name)
    if key:
        b.setIcon(icon(key))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.clicked.connect(fn)
    layout.addWidget(b)
    return b


class Window(QWidget):
    active = None

    def __init__(self, root):
        super().__init__()
        self.setWindowTitle("TrioRelay  ·  多账号切换")
        self.resize(1024, 710)
        self.s = self
        self.db = sqlite3.connect(root / "accounts.db")
        layout = QHBoxLayout(self)
        side = QVBoxLayout()
        layout.addLayout(side)
        side.addWidget(QLabel("  聊天记录"))
        new = QPushButton("＋  新聊天")
        side.addWidget(new)
        self.chat_search = QLineEdit()
        self.chat_search.setPlaceholderText("搜索聊天")
        self.chat_search.setClearButtonEnabled(True)
        side.addWidget(self.chat_search)
        self.items = self.chats = QListWidget()
        self.chats.setFixedWidth(218)
        side.addWidget(self.chats)
        side.addStretch()
        self.info = QPushButton("管理账号")
        side.addWidget(self.info)
        main = QVBoxLayout()
        layout.addLayout(main, 1)
        row = QHBoxLayout()
        main.addLayout(row)
        self.title = QLabel("新聊天")
        self.title.setTextFormat(Qt.PlainText)
        row.addWidget(self.title, 1)
        self.copy = QPushButton("复制对话")
        row.addWidget(self.copy)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        v = self.live = Live(self, button, icon, accounts_only=True)
        self.stack.addWidget(v)
        v.input.setPlaceholderText("输入消息，使用当前账号聊天")
        new.clicked.connect(lambda: v.open())
        self.info.clicked.connect(v.accounts)
        self.copy.clicked.connect(
            lambda: QApplication.clipboard().setText(v.view.toPlainText())
        )
        self.chat_search.textChanged.connect(lambda _: v.history())
        self.chats.itemClicked.connect(lambda item: v.open(item.data(Qt.UserRole)))
        v.open()

    def startup(self):
        self.live.restore_account()

    def closeEvent(self, event):
        if self.live.busy:
            self.live.cancel.set()
            self.live.status.setText("正在停止，请稍后关闭")
            event.ignore()
            return
        self.db.close()
        event.accept()
