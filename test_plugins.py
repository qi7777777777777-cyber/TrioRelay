"""Offline plugin integration. No real accounts, commands or dispatch."""

from pathlib import Path
import sys
import os
import json
import sqlite3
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
    def test_budget_and_blind_review(self):
        import task_memory as memory

        reports = [str(i) + "验" * 1990 + "结论" + str(i) for i in range(3)]
        self.assertEqual(memory.history(reports, 4), "")
        for step, budget in [(3, 3600), (5, 6000)]:
            result = memory.history(reports, step)
            self.assertLessEqual(len(result.encode()), budget)
            self.assertIn("结论1", result)
            self.assertIn("结论2", result)
            self.assertEqual("结论0" in result, step == 3)

    def test_handoff_reopens_journal(self):
        path = self.root / "TrioRelay-Agents" / "team.db"
        path.parent.mkdir()
        uid = "e" * 32
        pid = "d" * 32
        with (
            patch.object(w, "DB", path),
            patch.dict(os.environ, LOCALAPPDATA=str(self.root)),
        ):
            db = w.connect()
            try:
                plugin_agents.plans.setup(db)
                with db:
                    db.execute(
                        "INSERT INTO jobs VALUES (?,?,?)",
                        (
                            uid,
                            json.dumps(dict(goal="原目标", folder="PRIVATE")),
                            "已暂停",
                        ),
                    )
                    db.execute(
                        "INSERT INTO sends VALUES (?,3,'private-rid',NULL)", (uid,)
                    )
                    db.execute(
                        "INSERT INTO checks VALUES (?,2,?)",
                        (uid, json.dumps(dict(count=8, passed=False, log="PRIVATE"))),
                    )
                    spec = dict(
                        name="计划",
                        decision="不改接口",
                        steps=[dict(goal="完成"), dict(goal="验收")],
                    )
                    db.execute(
                        "INSERT INTO chat_plans(pid,mid,spec,status) VALUES (?,1,?,'已暂停')",
                        (pid, json.dumps(spec)),
                    )
                    db.execute(
                        "INSERT INTO nodes(id,pid,state) VALUES(1,?,'通过')", (pid,)
                    )
                    db.execute(
                        "INSERT INTO nodes(id,pid,state,uid) VALUES(2,?,'已暂停',?)",
                        (pid, uid),
                    )
                    db.execute(
                        "INSERT INTO plan_versions VALUES(?,1,NULL,'abc123',7)", (pid,)
                    )
                import continuity

                thread = "a" * 8 + "-1111-2222-3333-" + "b" * 12
                continuity.snapshot(db, thread, uid, bind=True)
                with self.assertRaises(ValueError):
                    continuity.snapshot(db, thread, pid, bind=True)
                self.assertEqual(continuity.restore(thread)["task_id"], uid)
                self.assertFalse(continuity.can_resume(db, uid, False))
                with db:
                    db.execute("UPDATE sends SET task='receipt'")
                self.assertTrue(continuity.can_resume(db, uid, False))
                with db:
                    db.execute("UPDATE jobs SET status='运行中'")
                self.assertFalse(continuity.can_resume(db, uid, False))
                with db:
                    db.execute("UPDATE jobs SET status='通过'")
                    db.execute("UPDATE sends SET task=NULL")
                continuity.snapshot(db, thread, pid, bind=True)
                continuity.snapshot(db, thread, uid)
            finally:
                db.close()
            self.assertEqual(continuity.restore(thread)["task_id"], pid)
            self.assertIsNone(continuity.restore(thread.replace("1111", "4444")))
            event = dict(
                session_id=thread, hook_event_name="UserPromptSubmit", prompt="普通聊天"
            )
            self.assertEqual(continuity.hook(event), {})
            event["prompt"] = "请继续执行中断前尚未完成的任务。"
            self.assertIn(
                "不改接口",
                continuity.hook(event)["hookSpecificOutput"]["additionalContext"],
            )
            self.assertEqual(
                continuity.hook(
                    dict(
                        session_id=thread,
                        hook_event_name="SessionStart",
                        source="resume",
                    )
                )["hookSpecificOutput"]["hookEventName"],
                "SessionStart",
            )
            for key in [uid, pid]:
                req = dict(
                    id=1,
                    method="tools/call",
                    params=dict(
                        name="triorelay_agent_handoff", arguments=dict(task_id=key)
                    ),
                )
                launch = Mock()
                result = plugin_host.response(req, "Agents", launch)["result"]
                launch.assert_not_called()
                raw = result["content"][0]["text"]
                self.assertNotIn("PRIVATE", raw)
                data = json.loads(raw)
                self.assertFalse(data["last_dispatch"]["receipt"])
                self.assertFalse(data["last_check"]["passed"])
                if key == uid:
                    self.assertEqual(data["goal"], "原目标")
                else:
                    self.assertEqual(data["decision"], "不改接口")
                    self.assertEqual(data["current"]["goal"], "验收")
                    self.assertEqual(data["verified"][0]["tests"], 7)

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

    def test_status_without_dispatch(self):
        launch = Mock()
        args = {"task_id": "a" * 32}
        req = dict(
            id=3,
            method="tools/call",
            params=dict(name="triorelay_agent_status", arguments=args),
        )

        def query():
            return plugin_host.response(req, "Agents", launch)["result"]

        path = self.root / "TrioRelay-Agents" / "team.db"
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            self.assertTrue(query()["isError"])
            self.assertFalse(path.exists())
            path.parent.mkdir()
            db = sqlite3.connect(path)
            self.addCleanup(db.close)
            plugin_agents.plans.setup(db)
            with db:
                db.execute("CREATE TABLE jobs(uid TEXT, initial TEXT, status TEXT)")
                db.execute(
                    "INSERT INTO jobs VALUES (?, 'private', '运行中')", ("a" * 32,)
                )
                db.execute(
                    "INSERT INTO chat_plans(pid,mid,status) VALUES (?,1,'执行中')",
                    ("b" * 32,),
                )
                for state in ("通过", "等待依赖"):
                    db.execute(
                        "INSERT INTO nodes(pid,state) VALUES (?,?)", ("b" * 32, state)
                    )
            self.assertEqual(
                json.loads(query()["content"][0]["text"]),
                dict(task_id="a" * 32, kind="job", status="运行中"),
            )
            args["task_id"] = "b" * 32
            self.assertEqual(
                json.loads(query()["content"][0]["text"])["steps"], ["通过", "等待依赖"]
            )
            self.assertIn("error", plugin_host.response(req, "Accounts", launch))
            for bad in ("c" * 32, "../", None):
                args["task_id"] = bad
                self.assertTrue(query()["isError"])
            launch.assert_not_called()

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
