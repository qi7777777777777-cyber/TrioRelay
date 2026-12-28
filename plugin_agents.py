"""Independent local team console. Use the same durable execution graph as Studio."""

import json
import sqlite3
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
import continuity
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
        self.origin_thread = None
        self.bound_thread = None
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
        self.task_id = QLineEdit()
        self.task_id.setReadOnly(True)
        self.task_id.setPlaceholderText("任务开始后，可复制编号回到原聊天查询进度")
        self.task_id.setAccessibleName("任务编号")
        handoff_row = QHBoxLayout()
        handoff_row.addWidget(self.task_id)
        self.copy_link = add(handoff_row, "复制交接指令", self.copy_handoff)
        self.copy_link.setEnabled(False)
        self.task_id.textChanged.connect(
            lambda value: self.copy_link.setEnabled(bool(value))
        )
        layout.addLayout(handoff_row)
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
        if self.origin_thread:
            box.setInformativeText(
                "确认后将任务摘要关联发起聊天。该聊天换号恢复时也可读取目标、约定和进度。"
            )
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Yes

    def begin(self):
        if self.stop:
            return
        try:
            continuity.ensure_free(self.db, self.origin_thread)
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
        if self.origin_thread:
            self.log.appendPlainText("当前有待确认的聊天草稿，请从独立窗口恢复旧任务。")
            return
        if not continuity.can_resume(self.db, uid, multi):
            self.log.appendPlainText("任务正在运行或回执不明，已阻止重复恢复。")
            return
        if self.confirm(folder, text) and continuity.can_resume(self.db, uid, multi):
            self.launch(uid, multi, restoring=True)

    def halt(self):
        if self.stop:
            self.stop.set()
        self.pause.setEnabled(False)

    def copy_handoff(self):
        from PySide6.QtWidgets import QApplication

        if self.task_id.text():
            QApplication.clipboard().setText(
                "请调用 triorelay_agent_handoff 读取任务 "
                + self.task_id.text()
                + " 的交接摘要，核对原目标、证据和下一步，不要重复派单。"
            )

    def refresh(self, *_):
        if self.stop and self.bound_thread:
            self.save_memory()
        item = (self.uid, self.multi) if self.stop else self.history.currentData()
        self.task_id.setText(item[0] if item else "")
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

    def launch(self, uid, multi, restoring=False):
        self.bound_thread = None if restoring else self.origin_thread
        if self.bound_thread:
            continuity.snapshot(self.db, self.bound_thread, uid, bind=True)
            self.origin_thread = None
        self.uid, self.multi = uid, multi
        self.stop = stop = threading.Event()
        self.task_id.setText(uid)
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

    def save_memory(self):
        try:
            continuity.snapshot(self.db, self.bound_thread, self.uid)
        except (sqlite3.Error, ValueError, KeyError, TypeError):
            self.task_id.setToolTip("交接快照暂未更新，恢复时会重新查询任务记录。")

    def finish(self, result):
        if self.bound_thread:
            self.save_memory()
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
