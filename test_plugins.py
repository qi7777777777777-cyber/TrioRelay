"""Offline plugin integration. No real accounts, commands or dispatch."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
import plugin_host
import plugin_accounts
import plugin_agents
import workflow as w


class Plugins(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_mcp_draft_only(self):
        for kind in ("Agents", "Accounts"):
            launch = Mock(return_value="ok")
            method = plugin_host.response(
                dict(id=1, method="tools/list"), kind, launch
            )["result"]["tools"][0]["name"]
            args = {"draft": "不执行，只填草稿"}
            req = dict(
                id=2, method="tools/call", params=dict(name=method, arguments=args)
            )
            self.assertIn("result", plugin_host.response(req, kind, launch))
            launch.assert_called_once_with(args["draft"])
            args["send"] = True
            self.assertIn("error", plugin_host.response(req, kind, launch))
            self.assertEqual(launch.call_count, 1)

    def test_account_history_without_team(self):
        import chat_rpc as rpc
        from account_panel import Accounts
        import threading

        with patch.dict(
            sys.modules, {"project_flow": None, "workflow": None, "account_usage": None}
        ):
            window = plugin_accounts.Window(self.root)
            try:
                v = window.live
                v.busy, v.target, v.cancel = "inspect", 0, threading.Event()
                v.process(
                    "done",
                    dict(
                        identity="owner",
                        models=[("model", "Model", True, True)],
                        plan="local",
                    ),
                )
                cid, mid = rpc.begin(v.db, 0, "owner", None, "搜索案例", "model", 0)
                with v.db:
                    v.db.execute("update chats set remote='test'")
                    v.db.execute(
                        "update chat_messages set reply=?,state='完成'", ("示例回复",)
                    )
                window.chat_search.setText("案例")
                self.assertEqual(window.chats.item(0).data(Qt.UserRole), cid)
                v.open(cid)
                self.assertIn("示例回复", v.view.toPlainText())
                self.assertTrue(v.project_button.isHidden())
                dialog = Accounts(v)
                dialog.refresh()
                self.assertTrue(dialog.setup_btn.isHidden())
                self.assertIsNone(dialog.cards[2])
                dialog.close()
            finally:
                window.close()

    def test_agent_cancel_no_job(self):
        with (
            patch.object(w, "DB", self.root / "test.db"),
            patch.object(w.space, "DATA", self.root),
            patch.object(w.space, "ROOTS", (self.root,)),
            patch.object(w.space, "POOL", self.root / "scratch"),
            patch.dict(sys.modules, {"chat_ui": None, "chat_rpc": None}),
        ):
            window = plugin_agents.Window(self.root)
            try:
                window.folder.setText(str(self.root))
                window.goal.setPlainText("不执行")
                with (
                    patch.object(w, "allowed", return_value=str(self.root)),
                    patch.object(plugin_agents.plans, "git", return_value=""),
                    patch.object(window, "confirm", return_value=False) as confirm,
                    patch.object(w, "execute") as execute,
                ):
                    window.start.click()
                    confirm.assert_called_once()
                    execute.assert_not_called()
                self.assertEqual(
                    window.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0
                )
            finally:
                window.close()
