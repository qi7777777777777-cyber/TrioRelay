"""ChatGPT subscription chat. GUI owns SQLite, workers own stdio."""

import re
import threading
import time
from datetime import datetime
from html import escape
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QBuffer, QIODevice, QUrl, QTimer
from PySide6.QtGui import (
    QTextCursor, QTextDocument, QTextBlockFormat, QTextCharFormat,
    QDesktopServices,
    QImage,
    QImageReader,
    QPainter,
    QPixmap,
    QColor,
)
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QTextBrowser,
    QPlainTextEdit,
    QPushButton,
    QFileDialog,
    QMessageBox,
    QListWidgetItem,
    QGraphicsDropShadowEffect,
    QSizePolicy,
)
import chat_rpc as rpc
from chat_search import search_history
from account_panel import Accounts


def picture(source):
    if isinstance(source, QImage):
        image = source
    else:
        path = Path(source)
        if not path.is_file() or path.stat().st_size > 16 * 1024**2:
            raise rpc.ChatError("请选择 16 MB 以内的本机图片")
        reader = QImageReader(str(path))
        size = reader.size()
        if (
            bytes(reader.format()) not in (b"png", b"jpeg")
            or not size.isValid()
            or size.width() * size.height() > 24000000
        ):
            raise rpc.ChatError("仅支持 2400 万像素以内的 PNG 或 JPEG")
        reader.setAutoTransform(True)
        image = reader.read()
    if image.isNull() or image.width() * image.height() > 24000000:
        raise rpc.ChatError("图片无法读取或像素过大")
    if max(image.width(), image.height()) > 2048:
        image = image.scaled(2048, 2048, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    clean = QImage(image.size(), QImage.Format_ARGB32)
    clean.fill(Qt.transparent)
    p = QPainter(clean)
    p.drawImage(clean.rect(), image)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not clean.save(buf, "PNG") or buf.size() > 8 * 1024**2:
        raise rpc.ChatError("图片编码后超过 8 MB，请裁剪后再试")
    return clean, bytes(buf.data().toBase64()).decode("ascii")


class Editor(QPlainTextEdit):
    submit = Signal()
    attach = Signal(object)
    composing = False

    def inputMethodEvent(self, e):
        self.composing = bool(e.preeditString())
        super().inputMethodEvent(e)

    def keyPressEvent(self, e):
        if (
            not self.composing
            and e.key() in (Qt.Key_Return, Qt.Key_Enter)
            and not e.modifiers()
            and not e.isAutoRepeat()
        ):
            self.submit.emit()
        else:
            super().keyPressEvent(e)

    def canInsertFromMimeData(self, data):
        return data.hasImage() or data.hasUrls() or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        if data.hasImage():
            value = data.imageData()
            if isinstance(value, QPixmap):
                value = value.toImage()
            self.attach.emit(value if isinstance(value, QImage) else QImage())
        elif data.hasUrls() and all(u.isLocalFile() for u in data.urls()):
            for u in data.urls()[:4]:
                self.attach.emit(u.toLocalFile())
        else:
            super().insertFromMimeData(data)


class Transcript(QTextBrowser):
    def loadResource(self, kind, url):
        # Never fetch embedded files or remote images from model output.
        return None


class Live(QWidget):
    event = Signal(str, object)
    workers_checked = Signal(object, str)

    def __init__(self, shell, button, icon, *, accounts_only=False):
        super().__init__(shell)
        self.shell = shell
        self.icon = icon
        self.s = shell.s
        self.db = self.s.db
        rpc.setup(self.db)
        self.accounts_only = accounts_only
        self.flow = None
        if not accounts_only:
            import project_flow as pf
            self.flow = pf
            pf.setup(self.db)
            self.s.finished.connect(lambda *_: QTimer.singleShot(0, self.sync))
            self.s.changed.connect(self.progress)
            self.s.finished.connect(self.progress)
        self.root = Path(self.db.execute("pragma database_list").fetchone()[2]).parent
        self.slot = 0
        self.names = ["主账号", "第二账号", "Claude", "Gemini"]
        for idx, name in self.db.execute(
            "select slot,alias from chat_names order by slot"
        ):
            if idx == len(self.names):
                self.names.append(name)
            elif 0 <= idx < 4:
                self.names[idx] = name
        self.auto_switch = bool(self.db.execute(
            "SELECT value FROM chat_settings WHERE name='auto_switch'").fetchone()[0])
        self.profiles = {}
        self.workers = {}
        self.checking_workers = False
        self.workers_updated = None
        self.workers_checked.connect(self.finish_workers)
        self.worker_retry = QTimer(self)
        self.worker_retry.setSingleShot(True)
        self.worker_retry.timeout.connect(self.check_workers)
        self.account_errors = {}
        self.observed = {}
        self.photos = []
        self.cid = self.mid = self.remote = None
        self.model = None
        self.effort_choices = {}
        self.auto_model = True
        self.busy = None
        self.binary = None
        self.restoring = None
        self.remembered = {r[0] for r in self.db.execute("SELECT slot FROM chat_accounts")}
        self.restore_error = ""
        self.restore_retry = False
        self.reconnect = QTimer(self)
        self.reconnect.setSingleShot(True)
        self.reconnect.timeout.connect(self.retry_saved)
        self.pane = None
        self.buffer = ""
        self.event.connect(self.process)
        self.flush = QTimer(self)
        self.flush.setInterval(90)
        self.flush.timeout.connect(self.save)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 13)
        box.setSpacing(6)
        self.view = Transcript()
        self.view.setOpenLinks(False)
        self.view.setObjectName("thread")
        self.view.document().setDocumentMargin(0)
        box.addWidget(self.view, 1)
        self.blank = QWidget()
        center = QVBoxLayout(self.blank)
        center.addStretch()
        headline = QLabel("今天想完成什么？")
        headline.setStyleSheet("font-size:24px;font-weight:600;color:#1e1e21")
        center.addWidget(headline, 0, Qt.AlignCenter)
        self.connect = QPushButton("连接 ChatGPT 账号")
        self.connect.clicked.connect(self.accounts)
        center.addWidget(self.connect, 0, Qt.AlignCenter)
        self.configure = QPushButton("一键配置协作工具")
        self.configure.clicked.connect(lambda: self.s.setup_tools())
        center.addWidget(self.configure, 0, Qt.AlignCenter)
        center.addStretch()
        box.addWidget(self.blank, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setStyleSheet("color:#74747d;font-size:12px")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.base = QHBoxLayout()
        box.addLayout(self.base)
        self.writer = QFrame()
        self.writer.setObjectName("writer")
        self.writer.setMaximumWidth(740)
        self.writer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.base.addWidget(self.writer)
        shadow = QGraphicsDropShadowEffect(self.writer)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(0, 0, 0, 20))
        self.writer.setGraphicsEffect(shadow)
        inner = QVBoxLayout(self.writer)
        inner.setContentsMargins(11, 12, 10, 8)
        self.strip = QHBoxLayout()
        inner.addLayout(self.strip)
        self.input = Editor()
        self.input.setFixedHeight(44)
        self.input.setPlaceholderText("和 GPT 商量方案，确定后说「按方案执行」")
        self.input.setTabChangesFocus(True)
        self.input.attach.connect(self.add_image)
        self.input.submit.connect(lambda: None if self.busy else self.submit())
        self.input.textChanged.connect(
            lambda: self.input.setFixedHeight(
                min(145, max(44, int(self.input.document().size().height() * 21) + 12))
            )
        )
        inner.addWidget(self.input)
        tools = QHBoxLayout()
        inner.addLayout(tools)
        self.plus = button(tools, "plus", "添加图片", self.pick)
        self.project_button = button(tools, None, "连续计划", lambda: self.flow.control(self), "继续计划", "limit")
        self.account = button(tools, None, "订阅账号", self.accounts, "账号", "mode")
        tools.addStretch()
        self.choose = button(tools, "bolt", "选择模型", self.models, "模型", "limit")
        self.send = button(tools, "send", "发送", self.submit, name="send")
        self.view.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        gap = max(16, (self.width() - 740) // 2)
        self.base.setContentsMargins(gap, 4, gap, 1)
        self.view.setViewportMargins(gap, 8, gap - 7, 6)

    @property
    def profile(self):
        return self.profiles.get(self.slot) or {}

    def active(self):
        return self.shell.stack.currentWidget() is self

    def open(self, cid=None):
        # A click already changed the list selection. Restore it until accepted.
        self.select_history(self.cid)
        if self.busy:
            self.status.setText("请先等待当前操作完成，或点击停止")
            self.shell.stack.setCurrentWidget(self)
            return
        if cid and cid not in {
            row[0]
            for row in rpc.history(self.db, self.slot, self.profile.get("identity"))
        }:
            self.status.setText("此聊天不属于当前账号")
            return
        if self.cid != cid or not cid:
            if self.input.toPlainText() or self.photos:
                if (
                    QMessageBox.question(
                        self,
                        "切换聊天",
                        "丢弃当前未发送的草稿和图片？",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
                self.clear()
        self.cid = cid
        self.select_history(cid)
        self.remote = None
        if cid:
            self.remote = next(
                (
                    x[2]
                    for x in rpc.history(
                        self.db, self.slot, self.profile.get("identity")
                    )
                    if x[0] == cid
                ),
                None,
            )
            model = self.db.execute(
                "SELECT model FROM chat_messages WHERE cid=? ORDER BY mid DESC LIMIT 1",
                (cid,),
            ).fetchone()
            if model and any(m[0] == model[0] for m in self.profile.get("models", [])):
                self.model = model[0]
                self.auto_model = False
        self.shell.stack.setCurrentWidget(self)
        self.s.items.clearSelection()
        if not cid:
            self.s.chats.clearSelection()
        self.status.setText(self.restore_error if not self.profile else "")
        self.render()
        self.input.setFocus()

    def header(self):
        title = "新聊天"
        if self.cid:
            title = self.db.execute(
                "SELECT title FROM chats WHERE cid=?", (self.cid,)
            ).fetchone()[0]
        self.shell.title.setText(
            self.fontMetrics().elidedText(
                title, Qt.ElideRight, max(70, self.shell.title.width() - 12)
            )
        )
        self.shell.title.setToolTip(title)
        self.shell.copy.setEnabled(bool(self.cid))
        self.shell.info.setToolTip("订阅账号")
        self.shell.copy.setToolTip("复制对话")

    def sync(self):
        plan = self.flow.current(self) if self.flow else None
        running = plan and self.s.active == plan[0]
        draft = self.flow and not self.s.active and self.flow.pending(self)
        self.project_button.setVisible(bool(draft or (plan and plan[1] != "通过")))
        self.project_button.setEnabled(bool(running or (not self.busy and not self.s.active)))
        self.project_button.setText("暂停计划" if running else "查看计划" if draft else "继续计划")
        model = next(
            (m for m in self.profile.get("models", []) if m[0] == self.model), None
        )
        from model_picker import caption

        self.choose.setText(
            " " + (caption(self, model[1]) if model else "选择模型") + "  ⌄"
        )
        self.choose.setEnabled(not self.busy)
        self.account.setText(self.names[self.slot][:12] + "  ⌄")
        self.connect.setVisible(not self.profile and not self.busy)
        self.configure.setVisible(bool(self.flow and not self.busy and
            not self.checking_workers and (not self.workers or self.account_errors.get(2))))
        self.connect.setText("检查已保存的账号" if self.remembered else "连接 ChatGPT 账号")
        self.plus.setEnabled(not self.busy and (not model or model[2]))
        self.send.setIcon(self.icon("stop" if self.busy else "send"))
        self.send.setToolTip("停止" if self.busy else "发送 · Enter")
        self.input.setReadOnly(bool(self.busy))
        if self.active():
            self.header()
        if self.pane:
            self.update_pane()

    def select_history(self, cid):
        items = self.s.chats
        items.clearSelection()
        for i in range(items.count()):
            if items.item(i).data(Qt.UserRole) == cid:
                items.item(i).setSelected(True)
                break

    def history(self):
        items = self.s.chats
        owner = self.profile.get("identity")
        items.clear()
        for cid, title, _ in search_history(
            self.db, self.slot, owner, self.s.chat_search.text()
        ):
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, cid)
            item.setToolTip(title)
            items.addItem(item)
            if cid == self.cid:
                items.setCurrentItem(item)
        items.setVisible(bool(items.count()))
        items.setFixedHeight(min(5, items.count()) * 32 + 2)
        # Keep the box while a query hides every row, so it can be cleared.
        self.s.chat_search.setVisible(
            bool(owner and (items.count() or self.s.chat_search.text()))
        )

    def reset_query(self):
        box = self.s.chat_search
        box.blockSignals(True)
        box.clear()
        box.blockSignals(False)

    @staticmethod
    def proposal(reply):
        tag = "```triorelay-task"
        if reply.count(tag) != 1:
            return ""
        match = re.search(r"(?m)^```triorelay-task[ \t]*\r?\n([\s\S]+?)\n```\s*\Z", reply)
        goal = match[1].strip() if match else ""
        return goal if "```" not in goal and len(goal) <= 5000 else ""

    def jobs(self):
        if not self.flow:
            return []
        rows = self.db.execute("""
            SELECT m.mid, j.uid, j.status,
                (SELECT detail FROM activity WHERE uid=j.uid AND
                    (kind IN ('send','testing','report','ledger','stale')
                     OR detail LIKE '组队讨论 · %' OR detail LIKE '主管已确定 · %'
                     OR detail LIKE '本机测试 %' OR detail LIKE '% 提议 · %')
                 ORDER BY rowid DESC LIMIT 1),
                (SELECT detail FROM activity WHERE uid=j.uid AND kind='report'
                 ORDER BY rowid DESC LIMIT 1),
                (SELECT detail FROM activity WHERE uid=j.uid AND detail LIKE '本机测试 %'
                 ORDER BY rowid DESC LIMIT 1)
            FROM chat_messages m JOIN chat_jobs l ON l.mid=m.mid JOIN jobs j ON j.uid=l.uid
            WHERE m.cid=? ORDER BY m.mid""", (self.cid,)).fetchall()
        result = []
        for mid, uid, status, detail, report, check in rows:
            status = self.s.visible_status(uid, status)
            if status not in ("运行中", "待运行"):
                detail = "\n".join(dict.fromkeys(x for x in (detail, check, report) if x))
            result.append((mid, status, detail))
        return sorted(result + self.flow.rows(self))

    def progress(self, *_):
        if self.cid and self.active() and self.jobs():
            self.render()

    def render(self):
        self.sync()
        self.blank.setVisible(not self.cid)
        self.view.setVisible(bool(self.cid))
        if not self.cid:
            self.view.clear()
            return
        scroll = self.view.verticalScrollBar()
        old = scroll.value()
        follow = scroll.maximum() - old < 50
        self.view.clear()
        cursor = QTextCursor(self.view.document())
        features = QTextDocument.MarkdownFeature
        flags = features.MarkdownDialectGitHub | features.MarkdownNoHTML
        jobs = {mid: (status, detail) for mid, status, detail in self.jobs()}
        for mid, prompt, model, count, reply, state in self.db.execute(
            "SELECT mid,prompt,model,images,reply,state FROM chat_messages WHERE cid=? ORDER BY mid",
            (self.cid,),
        ):
            marker = f"图片 × {count}　" if count else ""
            if cursor.position():
                cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
            if re.search(r"(?m)^ {0,3}(?:#{1,6} |[-*+] |[>] |```|\|? *:?-{3,}:? *\|)|\*\*.+?\*\*", prompt):
                cursor.insertHtml('<span style="color:#74747d">你</span>')
                cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
                cursor.insertMarkdown((marker + "\n\n" if marker else "") + prompt, flags)
                cursor.movePosition(QTextCursor.End)
            else:
                body = escape(re.sub(r"\n{2,}", "\n", prompt)).replace("\n", "<br>")
                cursor.insertHtml(
                    f'<p align="right" style="margin:10px 0;line-height:125%"><span style="background:#f1f1f3">{marker}{body}</span></p>'
                )
            tag = "" if state == "完成" else " · " + escape(state)
            cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
            cursor.insertHtml(
                f'<p style="color:#828288;font-size:12px;margin:8px 0 2px">{escape(model)}{tag}</p>'
            )
            cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
            goal = self.proposal(reply)
            if goal:
                reply = reply.split("```triorelay-task")[0] + "\n\n**任务方案**\n\n" + goal
            try:
                plan = self.flow.parse(reply) if self.flow else None
            except ValueError:
                plan = None
            if plan:
                preamble = reply.split("```triorelay-plan", 1)[0].strip()
                if preamble:
                    cursor.insertMarkdown(preamble, flags)
                    cursor.insertBlock()
                cursor.insertText(self.flow.describe(plan))
            else:
                cursor.insertMarkdown(reply, flags)
            cursor.movePosition(QTextCursor.End)
            if mid in jobs:
                status, detail = jobs[mid]
                cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
                cursor.insertHtml("<b>团队进度 · " + escape(status) + "</b>")
                if detail:
                    cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
                    if plan:
                        cursor.insertText(detail[:6000])
                    else:
                        cursor.insertMarkdown(detail[:6000], flags)
                    cursor.movePosition(QTextCursor.End)
                    if len(detail) > 6000:
                        cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
                        cursor.insertText("内容较长，完整报告见任务详情。")
            cursor.movePosition(QTextCursor.End)
        scroll.setValue(scroll.maximum() if follow else old)

    def clear(self):
        self.input.clear()
        self.photos.clear()
        self.thumbnails()

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择图片", "", "图片 (*.png *.jpg *.jpeg)"
        )
        for path in paths:
            self.add_image(path)

    def add_image(self, source):
        if self.busy:
            return
        if self.profile and not any(
            m[0] == self.model and m[2] for m in self.profile["models"]
        ):
            self.status.setText("请先选择支持图片的模型")
            return
        if len(self.photos) >= 4:
            self.status.setText("每条消息最多 4 张图片")
            return
        try:
            self.photos.append(picture(source))
            self.thumbnails()
            self.status.setText("只发送预览中的图片，点击缩略图可移除")
        except rpc.ChatError as exc:
            self.status.setText(str(exc))
        except OSError:
            self.status.setText("无法添加。请用 16 MB、2400 万像素以内的 PNG 或 JPEG")

    def thumbnails(self):
        while self.strip.count():
            item = self.strip.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for index, (im, _) in enumerate(self.photos):
            b = QPushButton()
            b.setFixedSize(86, 86)
            b.setIconSize(b.size())
            from PySide6.QtGui import QIcon

            b.setIcon(
                QIcon(
                    QPixmap.fromImage(
                        im.scaled(84, 84, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    )
                )
            )
            b.setToolTip("移除此图片")
            b.setAccessibleName("移除图片 " + str(index + 1))
            b.clicked.connect(lambda checked=False, i=index: self.remove(i))
            self.strip.addWidget(b)
        self.strip.addStretch()

    def remove(self, i):
        if i < len(self.photos):
            self.photos.pop(i)
            self.thumbnails()
            if not self.photos:
                self.status.clear()

    def models(self):
        if not self.profile:
            self.accounts()
            return
        from model_picker import Picker

        self.picker = Picker(self)
        self.picker.open_at(self.choose)

    def startup(self):
        self.check_workers()
        self.restore_account()

    def check_workers(self):
        if self.checking_workers:
            return
        self.worker_retry.stop()
        self.checking_workers = True
        for i in (2, 3):
            self.account_errors.pop(i, None)
        self.update_pane()
        root = self.root

        def check():
            from account_usage import inspect_workers
            try:
                result, error = inspect_workers(root), ""
            except rpc.ChatError as exc:
                result, error = {}, str(exc)
            except Exception:
                result, error = {}, "无法读取协作工具状态，请检查 Agent Bridge。"
            try:
                self.workers_checked.emit(result, error)
            except RuntimeError:
                # The application may close during the read-only check.
                pass

        threading.Thread(target=check, daemon=True).start()

    def finish_workers(self, result, error):
        self.checking_workers = False
        self.workers = result
        self.workers_updated = time.monotonic()
        for i in (2, 3):
            if error:
                self.observed.pop(i, None)
                self.account_errors[i] = error
            else:
                self.account_errors.pop(i, None)
                self.observed[i] = datetime.now().strftime("%H:%M")
        if error and self.s.isVisible():
            self.worker_retry.start(60000)
        self.sync()

    def accounts(self):
        if self.pane:
            return
        if self.flow and self.workers_updated is not None and time.monotonic() - self.workers_updated >= 300:
            self.check_workers()
        dlg = self.pane = Accounts(self)
        self.update_pane()
        dlg.exec()
        if self.busy == "login":
            self.cancel.set()
        self.pane = None
        dlg.deleteLater()

    def create_profile(self, text):
        name = text.strip()[:18]
        if not name or name in self.names:
            raise ValueError("请使用不同的账号别名")
        slot = len(self.names)
        with self.db:
            self.db.execute("insert into chat_names values(?,?)", (slot, name))
        self.names.append(name)
        return slot

    def rename(self, i, text):
        if text.strip():
            self.names[i] = text.strip()
            with self.db:
                self.db.execute(
                    "insert or replace into chat_names values(?,?)", (i, self.names[i])
                )
            self.sync()

    def update_pane(self):
        if not self.pane:
            return
        self.pane.refresh()

    def set_switch(self, enabled):
        self.auto_switch = bool(enabled)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO chat_settings VALUES('auto_switch',?)",
                            (int(self.auto_switch),))

    def saved(self):
        return [row for row in self.db.execute(
            "SELECT slot,binary,digest,owner FROM chat_accounts ORDER BY slot")
            if row[0] not in (2, 3) and 0 <= row[0] < len(self.names)]

    def route(self, reason):
        records = [row for row in self.saved() if row[0] != self.slot]
        if not records or (reason != "restore" and not self.auto_switch):
            return False
        records.sort(key=lambda row: row[0] < self.slot)
        self.route_reason = reason
        self.route_draft = (self.cid, self.input.toPlainText(), len(self.photos), self.model)
        self.work("route", self.slot, (self.profile.get("identity"), records, reason))
        return True

    def routed(self, result):
        profiles, errors, selected = result
        for i, profile in profiles.items():
            self.profiles[i] = profile
            self.account_errors.pop(i, None)
            self.observed[i] = datetime.now().strftime("%H:%M")
        self.account_errors.update(errors)
        reason = self.route_reason
        if reason == "restore" and (not self.auto_switch or
                rpc.quota_state(self.profile) != "empty"):
            self.status.setText(self.restore_error or "已恢复 · " + self.names[self.slot])
            self.sync()
            return
        if selected is None:
            self.status.setText("额度已用尽，没有已核验且有余量的备用账号。未自动重发。")
            self.sync()
            return
        cid, draft, images, model = self.route_draft
        unchanged = self.route_draft == (self.cid, self.input.toPlainText(), len(self.photos), self.model)
        if not unchanged:
            self.status.setText("草稿或对话已变化，未发送")
            self.sync()
            return
        if selected != self.slot:
            info = profiles[selected]
            self.slot = selected
            self.cid = self.remote = None
            self.reset_query()
            self.restore_error = ""
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO chat_resume VALUES(1,?,?,?,?)",
                                (selected, *self.binary, info["identity"]))
            if not any(m[0] == model for m in info["models"]):
                self.auto_model = True
                self.model = next((m[0] for m in info["models"] if m[3]), info["models"][0][0])
            self.history()
            self.render()
            self.status.setText("额度已用尽，已切换到" + self.names[selected] +
                                "。原聊天留在原账号，未转发历史或附件。")
            if reason != "send" or cid or images or model != self.model:
                return
        if reason == "send":
            self.submit(checked=True)

    def retry_saved(self):
        if (not self.busy and not self.profile and not self.input.toPlainText()
                and not self.photos and self.s.isVisible()):
            self.restore_account()

    def restore_account(self):
        row = self.db.execute("SELECT slot,binary,digest,owner FROM chat_resume WHERE id=1").fetchone()
        if not row:
            row = next(iter(self.saved()), None)
        if not row or self.busy:
            return
        slot, path, stamp, owner = row
        if type(slot) is not int or slot in (2, 3) or not 0 <= slot < len(self.names):
            return
        try:
            verified = rpc.verified_client(path, stamp)
        except rpc.ChatError as exc:
            self.binary = None
            self.restore_error = str(exc)
            self.account_errors[slot] = str(exc)
            self.status.setText(str(exc))
            self.sync()
            return
        self.slot = slot
        self.binary = verified
        self.reconnect.stop()
        self.restoring = owner
        self.restore_retry = True
        self.work("inspect", slot)

    def request(self, slot):
        if slot in (2, 3):
            self.check_workers()
            return
        self.reconnect.stop()
        if self.busy == "login" and slot == self.target:
            self.cancel.set()
            self.status.setText("正在取消登录")
            self.update_pane()
            return
        if self.busy:
            return
        if slot != self.slot and (self.input.toPlainText() or self.photos):
            self.status.setText("请先清空当前草稿及附件，再切换账号")
            if self.pane:
                self.pane.feedback.setText(self.status.text())
                self.pane.feedback.show()
            return
        try:
            path = rpc.executable()
            trusted = rpc.fingerprint(path)
        except rpc.ChatError as e:
            self.status.setText(str(e))
            self.account_errors[slot] = str(e)
            self.update_pane()
            return
        if trusted != self.binary:
            if (
                QMessageBox.question(
                    self.pane or self,
                    "连接官方客户端",
                    f"请确认这是可信的 Codex 程序：\n{path}\n将读取登录状态、可用模型和额度。"
                    "发送聊天时会将文字和所选图片交给该服务，可能消耗额度。",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self.binary = trusted
        self.work("login" if self.profiles.get(slot) == {} else "inspect", slot)

    def submit(self, *, checked=False):
        if self.busy:
            self.cancel.set()
            self.status.setText("正在停止…")
            return
        if not self.profile:
            self.accounts()
            return
        text = self.input.toPlainText().strip()
        if not text and not self.photos:
            return
        if len(text) > 50000:
            self.status.setText("请把长消息分成多条发送")
            return
        model = next((m for m in self.profile["models"] if m[0] == self.model), None)
        if not model or (self.photos and not model[2]):
            self.status.setText("请选择支持当前输入的模型")
            return
        if not checked and self.route("send"):
            return
        try:
            self.cid, self.mid = rpc.begin(
                self.db,
                self.slot,
                self.profile["identity"],
                self.cid,
                text,
                self.model,
                len(self.photos),
            )
        except rpc.ChatError as e:
            self.status.setText(str(e))
            return
        jobs = self.jobs()
        if jobs:
            # Return only the state, never automatically upload local reports.
            status = jobs[-1][1].split(" · ", 1)[0]
            text = f"【TrioRelay 最近一次已派任务状态：{status}】\n" + text
            plan = self.flow.current(self) if self.flow else None
            if plan:
                facts = self.flow.context(self.db, plan[0], compact=True)
                text = f"【本对话已确认计划和验收摘要，仅作背景，不授权执行】\n{facts}\n【用户消息】\n" + text
        args = (
            self.profile["identity"],
            self.model,
            self.remote,
            text,
            [data for _, data in self.photos],
        )
        self.clear()
        self.buffer = ""
        from model_picker import current

        self.work("talk", self.slot, (*args, current(self)[1]))
        self.history()
        self.render()
        self.flush.start()

    def work(self, op, slot, args=()):
        if op not in ("talk", "route"):
            self.account_errors.pop(slot, None)
        self.busy = op
        self.target = slot
        self.cancel = stop = threading.Event()
        self.status.setText(
            {
                "login": "请在官方浏览器页面登录",
                "talk": "正在生成…",
                "inspect": "读取账号与模型…",
                "route": "核验已保存账号和额度…",
            }[op]
        )
        self.sync()
        emit = self.event.emit
        root, binary = self.root, self.binary

        def run():
            try:
                if op == "route":
                    result = rpc.route_accounts(root, binary, slot, *args, stop)
                else:
                    with rpc.Server(slot, root, binary) as server:
                        if op == "talk":
                            if self.accounts_only:
                                server.chat_only = True
                            result = server.talk(
                                *args[:-1], emit, stop, effort=args[-1]
                            )
                        elif op == "inspect":
                            result = server.inspect()
                        else:
                            result = server.login(
                                lambda url: emit("login_url", url), stop
                            )
                emit("done", result)
            except rpc.QuotaError as exc:
                emit("limit", str(exc))
            except rpc.AuthorizationError as exc:
                emit("auth_error", str(exc))
            except rpc.ChatError as exc:
                emit("error", str(exc))
            except Exception:
                emit(
                    "error",
                    "Codex 连接异常，请检查客户端、网络及授权。",
                )

        threading.Thread(target=run, daemon=True).start()

    def save(self):
        if self.mid is not None and self.buffer:
            with self.db:
                self.db.execute(
                    "UPDATE chat_messages SET reply=reply||? WHERE mid=?",
                    (self.buffer, self.mid),
                )
            self.buffer = ""
            if self.active():
                self.render()

    def process(self, kind, value):
        if kind == "retrying":
            if self.busy == "talk" and not self.cancel.is_set():
                self.status.setText(value)
            return
        if kind == "login_url":
            if not self.cancel.is_set():
                QDesktopServices.openUrl(QUrl(value))
            return
        if kind == "delta":
            self.buffer += value
            return
        if kind == "thread":
            self.remote = value
            with self.db:
                self.db.execute(
                    "UPDATE chats SET remote=? WHERE cid=?", (value, self.cid)
                )
            return
        exhausted = kind == "limit"
        if exhausted:
            kind = "error"
        auth_failed = kind == "auth_error"
        if auth_failed:
            kind = "error"
        op = self.busy
        self.busy = None
        if op == "route":
            if self.cancel.is_set() or kind != "done":
                self.status.setText("已取消，未发送" if self.cancel.is_set() else str(value))
                self.sync()
                return
            self.routed(value)
            return
        if op != "talk":
            if kind == "error" and not self.cancel.is_set():
                self.account_errors[self.target] = value
            if kind == "done":
                self.observed[self.target] = datetime.now().strftime("%H:%M")
        self.status.setText(value if kind == "error" else "")
        if op == "talk":
            self.flush.stop()
            self.save()
            with self.db:
                self.db.execute(
                    "UPDATE chat_messages SET state=? WHERE mid=?",
                    (value if kind == "done" else "未完成", self.mid),
                )
            mid, self.mid = self.mid, None
            self.history()
            if exhausted and not self.cancel.is_set():
                self.route("limit")
            if self.flow and kind == "done" and value == "完成" and mid is not None and self.active():
                reply = self.db.execute("SELECT reply FROM chat_messages WHERE mid=? AND cid=?",
                                        (mid, self.cid)).fetchone()
                goal = self.proposal(reply[0]) if reply else ""
                if reply and "```triorelay-plan" in reply[0]:
                    try:
                        plan = self.flow.parse(reply[0])
                        self.render()
                        self.flow.offer(self, mid, plan)
                    except Exception as exc:
                        self.status.setText(str(exc))
                elif goal:
                    self.render()
                    result = self.s.dispatch_chat(mid, goal)
                    self.status.setText("" if result == "已派单" else result)
                elif reply and "```triorelay-task" in reply[0]:
                    self.status.setText("拟单格式不完整或超过 5000 字，未派单。请让 GPT 重新拟单。")
        elif op in ("inspect", "login"):
            restoring, self.restoring = self.restoring, None
            if restoring and self.restore_retry and (kind == "error" or not value) and not auth_failed and not self.cancel.is_set():
                self.restore_retry = False
                self.restoring = restoring
                self.work("inspect", self.target)
                self.status.setText("正在重新检查已保存的账号…")
                return
            if restoring and kind == "error":
                self.restore_error = "账号记录已保留。" + str(value)
                if not auth_failed and not self.cancel.is_set() and not self.profile:
                    self.reconnect.start(60000)
                    self.restore_error += " 一分钟后自动重试。"
                self.status.setText(self.restore_error)
            if restoring and kind == "done" and value and value["identity"] != restoring:
                self.restore_error = "客户端账号已切换，请在订阅账号中确认后连接"
                self.account_errors[self.target] = self.restore_error
                self.status.setText(self.restore_error)
                self.sync()
                return
            if kind == "error" and self.profiles.get(self.target):
                # A failed refresh cannot establish an account change.
                # Keep the draft; talk() independently checks the live identity.
                self.sync()
                return
            old = self.profile.get("identity")
            previous_slot = self.slot
            self.profiles[self.target] = value if kind == "done" else None
            if kind == "done" and value:
                self.slot = self.target
                self.restore_error = ""
                if self.binary:
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO chat_resume VALUES(1,?,?,?,?)",
                                        (self.slot, *self.binary, value["identity"]))
                        self.db.execute("INSERT OR REPLACE INTO chat_accounts VALUES(?,?,?,?)",
                                        (self.slot, *self.binary, value["identity"]))
                    self.remembered.add(self.slot)
                if old != value["identity"] or self.slot != previous_slot:
                    if old or self.slot != previous_slot:
                        self.clear()
                    self.cid = self.remote = None
                    self.reset_query()
                models = value["models"]
                if (
                    old != value["identity"]
                    or self.slot != previous_slot
                    or self.model not in {m[0] for m in models}
                ):
                    self.auto_model = True
                    self.model = next(
                        (m[0] for m in models if m[3]), models[0][0] if models else None
                    )
                self.status.setText("已连接 · " + self.names[self.slot])
                if self.pane and (not old or self.slot != previous_slot):
                    self.pane.accept()
                if not restoring:
                    self.shell.stack.setCurrentWidget(self)
            elif self.target == self.slot:
                self.cid = self.remote = self.model = None
                self.reset_query()
                if old:
                    self.clear()
            if kind == "done" and not value:
                message = "官方客户端未返回已登录账号，请在订阅账号中点击「官方登录」"
                if restoring:
                    self.restore_error = message
                self.status.setText(message)
            self.history()
            if restoring and kind == "done" and value and not self.cancel.is_set():
                self.route("restore")
        self.render()
