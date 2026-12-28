"""Modal project workbench. Workers own their connections and never touch Qt."""

from contextlib import closing
from pathlib import Path
import json
import threading
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QInputDialog,
    QLabel,
    QComboBox,
    QFileDialog,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QPlainTextEdit,
    QListWidget,
    QListWidgetItem,
    QDialogButtonBox,
)
import board
import workflow as w


class Board(QDialog):
    finished_plan = Signal(str, str)

    def __init__(self, parent, *, include_fixtures=False):
        super().__init__(parent)
        self.db = parent.db
        board.setup(self.db)
        self.file = Path(self.db.execute("PRAGMA database_list").fetchone()[2])
        self.live = {}
        self.setWindowTitle("TrioRelay · 项目工作台")
        self.resize(910, 610)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(24, 24, 24, 20)
        self.layout_box.setSpacing(12)
        top = QHBoxLayout()
        self.layout_box.addLayout(top)
        self.projects = QComboBox()
        top.addWidget(self.projects, 1)
        self.action(top, "＋ 本地项目", lambda: self.create(True))
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        self.layout_box.addWidget(self.summary)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["编号", "任务目标", "版本", "前置任务", "进度"]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 60)
        self.table.setColumnWidth(2, 55)
        self.table.setColumnWidth(4, 160)
        self.layout_box.addWidget(self.table, 3)
        line = QHBoxLayout()
        self.layout_box.addLayout(line)
        self.add = self.action(line, "添加任务", self.new_task)
        self.edit = self.action(line, "修改 / 重试", self.revise)
        self.base = self.action(line, "核对基线", self.baseline)
        self.resolve = self.action(line, "人工核销", self.close_attempt)
        line.addStretch()
        self.pause = self.action(line, "暂停后续派单", self.halt)
        self.start = self.action(line, "开始 / 恢复", self.launch)
        self.start.setObjectName("primary")
        self.layout_box.addWidget(
            QLabel("交付与验收记录    ·    详细报告可在任务收件箱按编号查找")
        )
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.layout_box.addWidget(self.output, 2)
        for pid, name, folder in self.db.execute(
            "SELECT pid,name,folder FROM plans ORDER BY rowid"
        ):
            if folder or include_fixtures:
                self.insert(pid, name, folder)
        self.projects.currentIndexChanged.connect(self.refresh)
        self.finished_plan.connect(self.plan_done)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(800)
        self.refresh()

    def action(self, row, title, fn):
        button = QPushButton(title)
        button.setAutoDefault(False)

        def invoke():
            try:
                fn()
                self.refresh()
            except Exception as exc:
                QMessageBox.warning(self, "请检查", str(exc))

        button.clicked.connect(invoke)
        row.addWidget(button)
        return button

    def insert(self, pid, name, folder):
        self.projects.addItem(
            ("本地  " if folder else "模拟  ") + name + " · " + pid[:6], pid
        )
        self.projects.setCurrentIndex(self.projects.count() - 1)

    def create(self, real):
        folder = (
            QFileDialog.getExistingDirectory(self, "选择可信 Git 项目根目录")
            if real
            else ""
        )
        if real and not folder:
            return
        name, ok = QInputDialog.getText(self, "新建项目", "项目名称")
        if ok:
            self.insert(board.project(self.db, name, folder), name, folder)

    def new_task(self):
        pid = self.projects.currentData()
        goal, ok = QInputDialog.getMultiLineText(self, "添加任务", "希望交付什么？")
        if not ok:
            return
        tasks = board.tasks(self.db, pid)
        deps = []
        if tasks:
            dlg = QDialog(self)
            dlg.setWindowTitle("勾选必须先通过的任务 · 可不选")
            dlg.resize(450, 300)
            box = QVBoxLayout(dlg)
            choices = QListWidget()
            box.addWidget(choices)
            for t in tasks:
                item = QListWidgetItem(f"#{t['id']}   {t['goal'][:60]}", choices)
                item.setCheckState(Qt.Unchecked)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dlg.accept)
            buttons.rejected.connect(dlg.reject)
            box.addWidget(buttons)
            if not dlg.exec():
                return
            deps = [
                t["id"]
                for i, t in enumerate(tasks)
                if choices.item(i).checkState() == Qt.Checked
            ]
        board.add(self.db, pid, goal, deps)

    def revise(self):
        pid = self.projects.currentData()
        idx = self.table.currentRow()
        if idx < 0:
            raise ValueError("请先选中一项任务")
        t = board.tasks(self.db, pid)[idx]
        goal, ok = QInputDialog.getMultiLineText(
            self,
            "修改或重新执行",
            "保存后本项及下游任务将重新排队，旧记录保留。",
            t["goal"],
        )
        if ok:
            board.revise(self.db, pid, t["id"], goal)

    def close_attempt(self):
        pid = self.projects.currentData()
        idx = self.table.currentRow()
        if idx < 0:
            raise ValueError("请选择待核查的任务")
        t = board.tasks(self.db, pid)[idx]
        if t["state"] not in board.RESUME:
            raise ValueError("只能核销中断或暂停的任务")
        if (
            QMessageBox.question(
                self,
                "请先核实外部任务已结束",
                f"{t['goal']}\n{t['uid']}\n这不会停止外部进程。仅在确认原任务已停止后核销。"
                "原结果不会计为通过。确认已经停止？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            board.resolve(self.db, pid, t["id"], t["uid"])

    def baseline(self):
        pid = self.projects.currentData()
        _, folder, old = board.info(self.db, pid)
        new = board.fingerprint(folder)
        if not old or old == new:
            QMessageBox.information(self, "基线", "尚未开始或文件与上次记录一致。")
            return
        active = any(t["state"] in board.RESUME for t in board.tasks(self.db, pid))
        policy = (
            "只有确认全部改动来自当前在途任务，才能保留先前记录并继续。否则请先核销。"
            if active
            else "旧通过项将标为待重新验证。"
        )
        if (
            QMessageBox.question(
                self,
                "外部更改",
                f"{folder}\n上次记录 {old}\n当前文件 {new}\n请先自行核查更改。"
                f"\n{policy}确认采用当前文件？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            board.rebase(self.db, pid, old, new, inflight=active)

    def launch(self):
        pid = self.projects.currentData()
        _, folder, _ = board.info(self.db, pid)
        if folder:
            if not self.parent().confirm(folder, 3, verify=True):
                return
            goals = "\n".join(
                t["goal"]
                for t in board.tasks(self.db, pid)
                if t["state"] in board.RESUME | {board.PENDING}
            )
            if (
                QMessageBox.question(
                    self,
                    "确认队列",
                    "将依次执行以下可运行任务，每项最多 3 轮。"
                    "暂停不会取消已发出的外部任务。\n" + goals,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
        stop = self.live[pid] = threading.Event()

        def worker():
            error = ""
            try:
                with closing(w.connect(self.file)) as db:
                    board.run(db, pid, stop)
            except Exception as exc:
                error = str(exc)
            self.finished_plan.emit(pid, error)

        threading.Thread(target=worker, daemon=True).start()

    def halt(self):
        self.live[self.projects.currentData()].set()

    def plan_done(self, pid, error):
        self.live.pop(pid, None)
        self.refresh()
        if error:
            QMessageBox.warning(self, board.info(self.db, pid)[0], error)

    def refresh(self):
        pid = self.projects.currentData()
        live = pid in self.live
        rows = board.tasks(self.db, pid)
        folder = board.info(self.db, pid)[1] if pid else ""
        self.add.setEnabled(bool(pid) and not live)
        self.edit.setEnabled(bool(rows) and not live)
        self.base.setEnabled(bool(folder) and not live)
        self.resolve.setEnabled(
            not live and any(t["state"] in board.RESUME for t in rows)
        )
        self.pause.setEnabled(live and not self.live[pid].is_set())
        self.start.setEnabled(
            not live
            and any(
                t["state"] in board.RESUME
                or (
                    t["state"] == board.PENDING
                    and set(json.loads(t["deps"]))
                    <= {x["id"] for x in rows if x["state"] == "通过"}
                )
                for t in rows
            )
        )
        note = folder or "模拟模式 · 不调用模型，不修改项目文件"
        if live:
            note += "   ·   " + ("正在暂停" if self.live[pid].is_set() else "运行中")
        self.summary.setText(
            f"{note}    |    后台项目 {len(self.live)}"
            if pid
            else "选择本地项目，添加任务并选择前置条件。"
        )
        self.table.setRowCount(len(rows))
        for i, t in enumerate(rows):
            state = t["state"]
            if state == "执行中" and not live:
                state = "中断 · 待恢复"
            elif state == "通过" and not folder:
                state = "模拟通过"
            elif state == board.PENDING and all(
                x["state"] == "通过" for x in rows if x["id"] in json.loads(t["deps"])
            ):
                state = "排队中"
            values = [
                str(t["id"]),
                t["goal"],
                str(t["rev"]),
                ", ".join(map(str, json.loads(t["deps"]))) or "—",
                state,
            ]
            for col, value in enumerate(values):
                item = self.table.item(i, col)
                if not item or item.text() != value:
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(value)
                    self.table.setItem(i, col, cell)
        report = board.report(self.db, pid) if pid else ""
        if self.output.toPlainText() != report:
            self.output.setPlainText(report)

    def reject(self):
        if self.live:
            for stop in self.live.values():
                stop.set()
            self.summary.setText("正在暂停各项目，完成后可关闭。外部任务可能仍在执行。")
            return
        self.timer.stop()
        super().reject()
