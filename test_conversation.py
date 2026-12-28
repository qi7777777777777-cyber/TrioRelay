import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import studio
import workflow


class ConversationTest(unittest.TestCase):
    def test_saved_accounts_survive_failed_check(self):
        import threading
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp, patch.object(workflow, "DB", Path(tmp) / "state.db"):
            s = studio.Studio()
            v = s.shell.live
            v.binary = ("client", "stamp")
            for slot in (1, 0):
                v.busy, v.target = "inspect", slot
                v.process("done", {"identity":str(slot), "models":[]})
            s.close()
            s.db.close()
            s = studio.Studio()
            try:
                v = s.shell.live
                self.assertEqual(v.remembered, {0, 1})
                v.busy, v.target, v.cancel = "inspect", 0, threading.Event()
                v.restoring, v.restore_retry = "0", True
                with patch.object(v, "work") as work:
                    v.process("error", "暂时超时")
                    work.assert_called_once_with("inspect", 0)
                    v.busy = "inspect"
                    v.process("error", "暂时超时")
                    v.open()
                    self.assertIn("账号记录已保留", v.status.text())
                    self.assertFalse(v.profile)
                    self.assertEqual(s.db.execute("SELECT slot FROM chat_resume").fetchone(), (0,))
                    work.assert_called_once()
            finally:
                s.close()
                s.db.close()

    def test_restart_checks_trusted_account_only(self):
        import chat_ui
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp, patch.object(workflow, "DB", Path(tmp) / "state.db"):
            exe = Path(tmp) / "codex.exe"
            exe.write_bytes(b"confirmed")
            with patch.object(chat_ui.rpc, "executable", return_value=str(exe)):
                s = studio.Studio()
                v = s.shell.live
                with patch.object(chat_ui.QMessageBox, "question", return_value=chat_ui.QMessageBox.Yes), patch.object(v, "work"):
                    v.request(1)
                v.target, v.busy = 1, "inspect"
                v.process("done", {"identity":"one", "models":[]})
                s.close()
                s.db.close()
                s = studio.Studio()
                try:
                    v = s.shell.live
                    with patch.object(v, "work") as work:
                        v.restore_account()
                        work.assert_called_once_with("inspect", 1)
                        work.reset_mock()
                        if os.name == "nt":
                            with patch.object(chat_ui.rpc, "executable", return_value=str(exe).swapcase()):
                                v.restore_account()
                                work.assert_called_once_with("inspect", 1)
                                work.reset_mock()
                        v.slot = 0
                        exe.write_bytes(b"changed")
                        v.restore_account()
                        work.assert_not_called()
                        self.assertEqual(v.slot, 0)
                finally:
                    s.close()
                    s.db.close()

    def test_navigation_and_draft(self):
        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(workflow, "DB", Path(tmp) / "sample.db"),
        ):
            s = studio.Studio()
            try:
                s.setAttribute(Qt.WA_DontShowOnScreen)
                s.show()
                app.processEvents()
                view = s.shell
                self.assertTrue(view.input.isVisible())
                view.input.setPlainText("测试 <script>")
                self.assertEqual(s.goal.toPlainText(), "测试 <script>")
                s.show_new()
                self.assertTrue(s.goal.isVisible())
                self.assertIs(s.goal, view.input)
                view.options()
                self.assertTrue(s.settings_dialog.isVisible())
                s.settings_dialog.accept()
                s.folder.setText(tmp)
                s.goal.setPlainText("修改后的任务")
                view.back()
                self.assertEqual(view.input.toPlainText(), "修改后的任务")
                with patch.object(s, "start") as start:
                    QTest.keyClick(view.input, Qt.Key_Return, Qt.ShiftModifier)
                    start.assert_not_called()
                    QTest.keyClick(view.input, Qt.Key_Return)
                    start.assert_called_once()
                workflow.create(s.db, "隐藏的旧演示")
                uid = workflow.create(s.db, "任务 <script>", tmp, False)
                s.refresh()
                self.assertEqual(s.items.count(), 1)
                s.open_item(s.items.currentItem())
                self.assertEqual(s.selected, uid)
                self.assertIn("任务 <script>", view.thread.toPlainText())
                view.details(2)
                self.assertTrue(s.tabs.isVisible())
                self.assertEqual(s.tabs.currentIndex(), 2)
                view.flip()
                self.assertTrue(view.thread.isVisible())
                view.toggle()
                self.assertTrue(s.side.isHidden())
                view.toggle()
                s.resize(720, 500)
                app.processEvents()
                self.assertTrue(view.writer.isVisible())
                self.assertLessEqual(s.width(), 720)
                s.show_new()
                self.assertEqual(view.title.text(), "协作任务")
            finally:
                s.close()
                s.db.close()
