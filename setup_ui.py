"""Explicit, non-blocking bridge check. No project context or tasks."""

import json
from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
import setup_tools as tools


class ToolsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("工具检测 · TrioRelay")
        self.setMinimumWidth(570)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(QLabel("自动查找本机工具。核对路径后点击「确认并检查」保存配置。"))
        box.addWidget(
            QLabel("协作需要 Agent Bridge、Codex、Antigravity（Gemini）及 Claude。请在各自客户端登录。")
        )
        box.addWidget(QLabel("1   选择你信任的 Agent Bridge 程序"))
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("未找到，请选择 agent-bridge.exe")
        row.addWidget(self.path)
        self.pick = QPushButton("浏览…")
        self.pick.clicked.connect(self.choose)
        row.addWidget(self.pick)
        box.addLayout(row)
        box.addWidget(QLabel("2   检查连接和模型状态"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(8)
        box.addLayout(grid)
        self.cells = {}
        for i, name in enumerate(tools.TOOLS):
            grid.addWidget(QLabel(name), i, 0)
            cell = QLabel()
            cell.setTextFormat(Qt.PlainText)
            grid.addWidget(cell, i, 1)
            self.cells[name] = cell
        grid.setColumnStretch(1, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        line = QHBoxLayout()
        self.scan = QPushButton("重新查找")
        self.scan.clicked.connect(self.refresh)
        line.addWidget(self.scan)
        line.addStretch()
        self.test = QPushButton("确认并检查")
        self.test.setObjectName("primary")
        self.test.clicked.connect(self.check)
        line.addWidget(self.test)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        line.addWidget(close)
        box.addLayout(line)
        self.proc = QProcess(self)
        self.proc.finished.connect(self.result)
        self.proc.errorOccurred.connect(self.failed)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timeout)
        self.path.textChanged.connect(self.reset_status)
        self.refresh()

    def choose(self):
        value, _ = QFileDialog.getOpenFileName(
            self, "选择 Agent Bridge", "", "程序 (*.exe)"
        )
        if value:
            self.path.setText(value)

    def refresh(self):
        self.found = tools.discover()
        self.path.setText(str(self.found.get("Bridge", "")))
        self.reset_status()

    def reset_status(self):
        for name, cell in self.cells.items():
            path = self.found.get(name)
            if name == "Bridge":
                path = self.path.text().strip()
            cell.setToolTip(str(path or ""))
            cell.setText(
                ("找到文件 · 尚未验证" if name != "Bridge" else "待确认")
                if path
                else "未在常用位置找到"
            )
        self.cells["Git"].setText(
            "已找到 · 可用于本机验收"
            if self.found.get("Git")
            else "可选 · 本机验收需要 Git"
        )
        self.note.setText(
            "找到文件不代表已登录。确认后将运行所选程序查询状态，可能联网，不会发送任务。"
        )

    def busy(self, state):
        for w in (self.test, self.scan, self.path, self.pick):
            w.setEnabled(not state)
        if not state:
            self.timer.stop()

    def check(self):
        try:
            path = tools.candidate(self.path.text().strip())
            if (
                QMessageBox.question(
                    self,
                    "运行此程序？",
                    f"请核对来源，只运行你信任的程序。\n{path}\n\n检查成功后保存路径，供实际派单使用。",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self.selected = path
            self.stamp = tools.digest(path)
            self.reset_status()
            self.busy(True)
            self.note.setText("正在检查连接，最多等待 30 秒…")
            self.proc.setWorkingDirectory(str(path.parent))
            self.timer.start(30000)
            self.proc.start(str(path), ["call", "list_agents"])
        except (ValueError, OSError) as e:
            self.note.setText(str(e))

    def timeout(self):
        self.busy(False)
        self.proc.kill()
        self.note.setText("连接超时，请检查 Bridge 是否已启动。")

    def failed(self, *_):
        if self.timer.isActive():
            self.busy(False)
            self.note.setText("无法运行 Bridge，请检查文件位置和安装状态。")

    def result(self, code, *_):
        raw = bytes(self.proc.readAllStandardOutput())
        self.proc.readAllStandardError()
        if not self.timer.isActive():
            return
        self.busy(False)
        try:
            if code or self.stamp != tools.digest(self.selected):
                raise ValueError
            rows = tools.explain(json.loads(raw))
            tools.save(self.selected, self.stamp)
            for name, text in rows.items():
                self.cells[name].setText(text)
            self.note.setText(
                "已保存连接。若工具不可用，请先在对应应用中登录，再重新检查。实际派单前会再次核对。"
            )
        except (AttributeError, ValueError, TypeError, OSError):
            self.note.setText(
                "检查失败，未保存。请确认选中的是兼容的 Agent Bridge 并已启动。"
            )

    def done(self, code):
        self.timer.stop()
        if self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1000)
        super().done(code)
