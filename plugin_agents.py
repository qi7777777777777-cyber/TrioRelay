"""Independent local team console. Use the same durable execution graph as Studio."""

import json
from pathlib import Path
import threading
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QLineEdit,
    QFileDialog,
    QMessageBox,
    QComboBox,
)
import workflow as w
import project_flow as plans
from setup_ui import ToolsDialog


class Window(QWidget):
    changed = Signal()
    done = Signal(str)

    def __init__(self, root):
        super().__init__()
        self.setWindowTitle("TrioRelay  ·  多 Agent 协作")
        self.resize(860, 710)
        w.space.DATA = root
        w.space.ROOTS = (root,)
        w.space.POOL = root / "scratch"
        w.DB = root / "team.db"
        self.db = w.connect()
        plans.setup(self.db)
        self.stop = None
        self.uid = None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(QLabel("三方协作   /   自动组队、独立检查、主管终审"), 1)

        def add(box, text, fn):
            b = QPushButton(text)
            b.clicked.connect(fn)
            box.addWidget(b)
            return b

        self.tools = add(row, "一键配置", self.configure)
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("选择可信、有 test*.py 的 Git 项目或其副本")
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        self.pick = add(row, "选择目录", self.choose)
        layout.addLayout(row)
        self.goal = QPlainTextEdit()
        self.goal.setPlaceholderText(
            "描述目标、允许改动的文件和验收条件。也可粘贴连续计划 JSON。"
        )
        layout.addWidget(self.goal, 2)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.mode = QComboBox()
        self.mode.addItems(
            ["单任务 · 在所选目录执行", "连续计划 JSON · 新建隔离副本执行"]
        )
        row.addWidget(self.mode, 1)
        self.start = add(row, "核对并开始", self.begin)
        self.pause = add(row, "暂停", self.halt)
        self.pause.setEnabled(False)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.history = QComboBox()
        self.history.setMinimumContentsLength(30)
        self.history.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        row.addWidget(self.history, 1)
        self.resume = add(row, "恢复所选任务", self.restart)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log, 3)
        self.changed.connect(self.refresh)
        self.done.connect(self.finish)
        self.history.currentIndexChanged.connect(self.refresh)
        self.reload()

    def startup(self):
        pass

    def configure(self):
        ToolsDialog(self).exec()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "选择可信项目")
        if folder:
            self.folder.setText(folder)

    def reload(self):
        self.history.clear()
        for uid, raw, state in self.db.execute(
            "SELECT uid,initial,status FROM jobs ORDER BY rowid DESC"
        ):
            job = json.loads(raw)
            if not job.get("project_id"):
                self.history.addItem(f"{state}  ·  {job['goal'][:45]}", (uid, False))
        for pid, name, state in self.db.execute(
            "SELECT pid,name,status FROM plans JOIN chat_plans USING(pid) ORDER BY chat_plans.rowid DESC"
        ):
            self.history.addItem(f"{state}  ·  {name}", (pid, True))
        self.resume.setEnabled(bool(self.history.count()) and not self.stop)

    def confirm(self, folder, text):
        box = QMessageBox(self)
        box.setWindowTitle("确认实际派单")
        box.setTextFormat(Qt.PlainText)
        box.setText(
            f"{folder}\n\n与 Codex、Claude、Gemini 共享目标和项目，允许修改并执行 Python 测试，可能消耗额度。请核对详情。"
        )
        box.setDetailedText(text)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Yes

    def begin(self):
        if self.stop:
            return
        try:
            folder = Path(w.allowed(self.folder.text()))
            text = self.goal.toPlainText().strip()
            if not text:
                raise ValueError("请输入目标")
            if self.mode.currentIndex():
                p = plans.parse("```triorelay-plan\n" + text + "\n```")
                head = plans.git(folder, "rev-parse", "HEAD")
                dest = folder.with_name("trio-" + plans.uuid.uuid4().hex[:12])
                if not self.confirm(
                    f"{folder} → {dest}（逐步本地提交，24 小时 / 240 次）",
                    plans.describe(p),
                ):
                    return
                uid = plans.create(
                    self.db,
                    plans.uuid.uuid4().int >> 67,
                    p,
                    folder,
                    dest,
                    240,
                    24,
                    head,
                )
                self.launch(uid, True)
            else:
                if plans.git(folder, "status", "--porcelain"):
                    raise ValueError("请先准备干净的 Git 副本，保留已有修改")
                if not self.confirm(f"直接修改 {folder}，最多两轮", text):
                    return
                self.launch(
                    w.create(
                        self.db,
                        text,
                        str(folder),
                        False,
                        2,
                        verify=True,
                        auto_team=True,
                    ),
                    False,
                )
        except Exception as exc:
            self.log.setPlainText(str(exc))

    def restart(self):
        item = self.history.currentData()
        if not item or self.stop:
            return
        uid, multi = item
        if multi:
            folder = plans.board.info(self.db, uid)[1]
            raw, state = self.db.execute(
                "SELECT spec,status FROM chat_plans WHERE pid=?", (uid,)
            ).fetchone()
            text = plans.describe(json.loads(raw))
        else:
            raw, state = self.db.execute(
                "SELECT initial,status FROM jobs WHERE uid=?", (uid,)
            ).fetchone()
            job = json.loads(raw)
            folder, text = job["folder"], job["goal"]
        if state in plans.board.FINAL or state == "人工终止":
            self.log.appendPlainText("该任务已结束。")
            return
        if self.confirm(folder, text):
            self.launch(uid, multi)

    def halt(self):
        if self.stop:
            self.stop.set()
        self.pause.setEnabled(False)

    def refresh(self, *_):
        item = (self.uid, self.multi) if self.stop else self.history.currentData()
        if not item:
            return
        uid, multi = item
        if multi:
            ids = [n["uid"] for n in plans.board.tasks(self.db, uid) if n["uid"]]
            lines = [plans.board.info(self.db, uid)[1], plans.context(self.db, uid)]
        else:
            ids = [uid]
            lines = [
                json.loads(
                    self.db.execute(
                        "SELECT initial FROM jobs WHERE uid=?", (uid,)
                    ).fetchone()[0]
                )["folder"]
            ]
        for key in ids:
            lines.extend(
                r[0]
                for r in self.db.execute(
                    "SELECT detail FROM activity WHERE uid=? ORDER BY rowid", (key,)
                )
            )
        self.log.setPlainText("\n".join(lines)[-60000:])
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def controls(self, busy):
        for b in (
            self.start,
            self.tools,
            self.folder,
            self.pick,
            self.mode,
            self.goal,
            self.history,
            self.resume,
        ):
            b.setEnabled(not busy)
        self.pause.setEnabled(busy)

    def launch(self, uid, multi):
        self.uid, self.multi = uid, multi
        self.stop = stop = threading.Event()
        self.controls(True)

        def work():
            result = "需核查"
            try:
                db = w.connect()
                try:
                    if multi:
                        with db:
                            db.execute(
                                "UPDATE chat_plans SET status='执行中' WHERE pid=?",
                                (uid,),
                            )
                    result = (plans.run if multi else w.execute)(
                        db, uid, stop, self.changed.emit
                    )
                except Exception as exc:
                    result = "已暂停" if stop.is_set() else "需核查 · " + str(exc)[:260]
                finally:
                    if multi:
                        with db:
                            db.execute(
                                "UPDATE chat_plans SET status=? WHERE pid=?",
                                (result, uid),
                            )
                    db.close()
            finally:
                self.done.emit(result)

        threading.Thread(target=work, daemon=True).start()

    def finish(self, result):
        self.stop = None
        self.controls(False)
        self.reload()
        self.history.setCurrentIndex(self.history.findData((self.uid, self.multi)))
        self.refresh()
        self.log.appendPlainText(result)

    def closeEvent(self, e):
        if self.stop:
            self.halt()
            e.ignore()
            self.log.appendPlainText("正在暂停，完成后可关闭")
        else:
            self.db.close()
            e.accept()
