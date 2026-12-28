import os
import sqlite3
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import chat_rpc as rpc


class Protocol(unittest.TestCase):
    def test_transient_network_event_does_not_submit_again(self):
        from collections import deque
        from pathlib import Path
        client = rpc.Server.__new__(rpc.Server)
        client.folder = Path(".")
        client.events = deque({"method":"error", "params":{
            "threadId":"t", "turnId":"z", "willRetry":retry,
            "error":{"message":"network timeout private"}}} for retry in (True, False))
        events = []
        with patch.object(client, "profile", return_value={"identity":"mine"}), \
             patch.object(client, "call", side_effect=[{"thread":{"id":"t"}},{"turn":{"id":"z"}}]) as call:
            with self.assertRaisesRegex(rpc.ChatError, "网络"):
                client.talk("mine","model",None,"text",[],lambda k,v:events.append(k),threading.Event())
            self.assertEqual(events, ["thread","retrying"])
            self.assertEqual(call.call_count, 2)

    def test_persistent_wait_uses_matching_turn_activity(self):
        from collections import deque
        from pathlib import Path
        client = rpc.Server.__new__(rpc.Server)
        client.folder = Path(".")
        client.events = deque()
        now = [0]
        deadlines = []
        def receive(end):
            deadlines.append(end)
            now[0] += 700
            self.assertLess(now[0], end)
            base = {"threadId":"t", "turnId":"z"}
            if len(deadlines) == 3:
                return {"method":"turn/completed","params":dict(base, turn={"id":"z","status":"completed"})}
            return {"method":"item/agentMessage/delta","params":dict(base,delta="ok")}
        with patch.object(client, "profile", return_value={"identity":"mine"}), \
             patch.object(client, "call", side_effect=[{"thread":{"id":"t"}},{"turn":{"id":"z"}}]) as call, \
             patch.object(client, "receive", side_effect=receive), \
             patch.object(rpc.time, "monotonic", side_effect=lambda:now[0]):
            self.assertEqual(client.talk("mine","model",None,"text",[],lambda *_:None,
                                         threading.Event(), effort="persistent"),"完成")
            self.assertEqual(deadlines, [1800,2500,3200])
            self.assertEqual(call.call_count, 2)

    def test_explicit_auth_failure_takes_priority_and_refreshes_only_once(self):
        client = rpc.Server.__new__(rpc.Server)
        client.seq = 0
        replies = [{"id": i, "error": {"code": 401, "message": "token timeout secret"}}
                   for i in (1, 2)]
        with patch.object(client, "send") as send, patch.object(client, "receive", side_effect=replies):
            with self.assertRaises(rpc.AuthorizationError) as err:
                client.inspect()
            self.assertNotIn("secret", str(err.exception))
            self.assertEqual([c.args[0]["params"]["refreshToken"] for c in send.call_args_list],
                             [False, True])

    def test_restore_empty_account_refreshes_once(self):
        client = rpc.Server.__new__(rpc.Server)
        account = {"type": "chatgpt", "email": "test@example.invalid"}
        with patch.object(client, "call", side_effect=[
            {"account": None}, {"account": account}, {"data": []}, {"rateLimits": {}}
        ]) as call:
            self.assertTrue(client.inspect().get("identity"))
            self.assertEqual([x.args[1] for x in call.call_args_list if x.args[0]=="account/read"],
                             [{"refreshToken": False}, {"refreshToken": True}])

    def test_account_network_error_is_not_logout(self):
        client = rpc.Server.__new__(rpc.Server)
        client.seq = 0
        with patch.object(client, "send"), patch.object(client, "receive", return_value={
            "id": 1, "error": {"code": -32000, "message": "network timeout secret"}
        }):
            with self.assertRaisesRegex(rpc.ChatError, "网络") as error:
                client.inspect()
            self.assertNotIn("secret", str(error.exception))

    def test_bad_worker_report(self):
        from account_usage import inspect_workers

        with (
            patch("adapter.bridge_path"),
            patch("adapter.bridge", return_value={"agents": [{}]}),
        ):
            with self.assertRaises(rpc.ChatError):
                inspect_workers(".")

    def test_usage_environment(self):
        import adapter

        with (
            patch("adapter.os") as fake_os,
            patch("adapter.subprocess.run") as run,
        ):
            fake_os.environ = {"GEMINI_API_KEY": "dummy"}
            run.return_value.returncode = 0
            adapter.run(["agy.exe", "usage", "--json"], ".", 1)
            self.assertNotIn("GEMINI_API_KEY", run.call_args.kwargs["env"])
            self.assertEqual(fake_os.environ["GEMINI_API_KEY"], "dummy")

    def test_wrong_identity(self):
        client = rpc.Server.__new__(rpc.Server)
        with (
            patch.object(client, "profile", return_value={"identity": "other"}),
            patch.object(client, "call") as call,
        ):
            with self.assertRaises(rpc.ChatError):
                client.talk(
                    "mine",
                    "model",
                    "old",
                    "secret",
                    [],
                    lambda *a: None,
                    threading.Event(),
                )
            call.assert_not_called()

    def test_no_replay(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        rpc.setup(db)
        cid, mid = rpc.begin(db, 0, "a", None, "first", "m", 0)
        rpc.setup(db)
        self.assertEqual(
            db.execute("select state from chat_messages").fetchone()[0], "中断"
        )
        self.assertEqual(rpc.history(db, 1, "a"), [])
        self.assertEqual(rpc.history(db, 0, "b"), [])
        with self.assertRaises(rpc.ChatError):
            rpc.begin(db, 1, "a", cid, "second", "m", 0)

    def test_images(self):
        import base64
        from PySide6.QtGui import QImage
        from chat_ui import picture

        img = QImage(3000, 60, QImage.Format_ARGB32)
        img.fill(0x80102030)
        img.setText("GPS", "private marker")
        _, data = picture(img)
        copy = QImage.fromData(base64.b64decode(data))
        self.assertFalse(copy.textKeys())
        self.assertEqual(copy.width(), 2048)
        self.assertEqual(copy.pixelColor(0, 0).alpha(), 128)
        with self.assertRaises(rpc.ChatError):
            picture(QImage())

    def test_second_slot(self):
        import tempfile
        from pathlib import Path

        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(rpc, "os") as system,
        ):
            system.environ = {"OPENAI_API_KEY": "unused", "CODEX_HOME": "first"}
            env = rpc.environment(1, Path(root))
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotEqual(env["CODEX_HOME"], "first")
            self.assertEqual(env["CODEX_HOME"], env["CODEX_SQLITE_HOME"])
            self.assertEqual(system.environ["CODEX_HOME"], "first")

    def test_stop_and_stray(self):
        from pathlib import Path
        from collections import deque

        client = rpc.Server.__new__(rpc.Server)
        client.folder = Path(".")
        client.events = deque(
            [
                {
                    "method": "item/agentMessage/delta",
                    "params": {"threadId": "other", "delta": "wrong"},
                },
                {
                    "method": "item/agentMessage/delta",
                    "params": {"threadId": "t", "turnId": "z", "delta": "ok"},
                },
                {
                    "method": "turn/completed",
                    "params": {
                        "threadId": "t",
                        "turn": {"id": "z", "status": "interrupted"},
                    },
                },
            ]
        )
        stop = threading.Event()
        seen = []

        def event(k, v):
            if k == "delta":
                seen.append(v)
                stop.set()

        with (
            patch.object(client, "profile", return_value={"identity": "mine"}),
            patch.object(
                client,
                "call",
                side_effect=[{"thread": {"id": "t"}}, {"turn": {"id": "z"}}, {}],
            ) as call,
        ):
            self.assertEqual(
                client.talk(
                    "mine", "model", "t", "text", [], event, stop, effort="low"
                ),
                "已停止",
            )
            self.assertEqual(call.call_args_list[1].args[1]["effort"], "low")
            self.assertEqual(call.call_args.args[0], "turn/interrupt")
            self.assertEqual(seen, ["ok"])

    def test_live_ui(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QImage
        import tempfile
        import studio
        from pathlib import Path

        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio.w, "DB", Path(tmp) / "db"),
        ):
            s = studio.Studio()
            try:
                s.add.click()
                app.processEvents()
                v = s.shell.live
                self.assertTrue(v.active())
                v.input.setPlainText("draft")
                image = QImage(24, 24, QImage.Format_RGB32)
                image.fill(0)
                v.add_image(image)
                v.request(1)
                self.assertIsNone(v.busy)
                self.assertEqual(v.slot, 0)
                v.remove(0)
                self.assertFalse(v.photos)
                v.profiles[0] = {
                    "identity": "a",
                    "models": [("m", "Model", True, True)],
                }
                v.model = "m"
                v.profile["efforts"] = {"m": (["low", "high"], "low")}
                v.profile["models"].append(("n", "Second", True, False))
                v.profile["efforts"]["n"] = (["low", "medium"], "low")
                v.profile["models"].append(("o", "Third", True, False))
                v.profile["efforts"]["o"] = (["low"], "low")
                from model_picker import current

                v.models()
                v.picker.items[1][0].click()
                self.assertFalse(v.auto_model)
                v.picker.slider.setValue(1)
                self.assertEqual(current(v)[1], "high")
                v.picker.items[2][0].click()
                self.assertEqual(current(v)[1], "low")
                v.picker.slider.setValue(1)
                self.assertEqual(current(v)[1], "medium")
                v.picker.items[3][0].click()
                v.picker.slider.setValue(99)
                self.assertTrue(v.picker.slider.isHidden())
                self.assertEqual(current(v)[1], "low")
                v.picker.items[2][0].click()
                self.assertEqual(current(v)[1], "medium")
                v.profile["efforts"]["n"] = (["low"], "low")
                self.assertEqual(current(v)[1], "low")
                v.picker.items[1][0].click()
                self.assertEqual(current(v)[1], "high")
                v.profile["identity"] = "other"
                self.assertEqual(current(v)[1], "low")
                v.profile["identity"] = "a"
                v.picker.close()
                with patch.object(v, "work") as work:
                    v.submit()
                    work.assert_called_once()
                    self.assertEqual(work.call_args.args[-1][-1], "high")
                v.busy = "talk"
                v.process("thread", "remote")
                v.process("delta", "<script>示例</script>")
                v.process("delta", "\n\n## 验收\n\n**已完成**\n\n|项目|状态|\n|---|---|\n|登录|通过|\n\n- 检查\n\n`x ** 2`")
                v.process("done", "完成")
                self.assertIn("<script>示例</script>", v.view.toPlainText())
                output = v.view.toPlainText()
                self.assertIn("x ** 2", output)
                self.assertIn("已完成", output)
                self.assertNotIn("**已完成**", output)
                self.assertNotIn("## 验收", output)
                self.assertIn("<table", v.view.toHtml())
                pasted = "## 原任务\n\n**检查登录**"
                v.db.execute("UPDATE chat_messages SET prompt=? WHERE cid=?", (pasted, v.cid))
                v.render()
                self.assertNotIn("## 原任务", v.view.toPlainText())
                self.assertIn("检查登录", v.view.toPlainText())
                self.assertFalse(v.jobs())
                project = Path(tmp) / "project"
                project.mkdir()
                s.folder.setText(str(project))
                with patch.object(s, "launch") as launch, patch.object(studio.w.api, "bridge_path"), patch.object(s, "confirm", return_value=False) as confirm:
                    for accept in (False, True):
                        confirm.return_value = accept
                        v.input.setPlainText("按方案执行")
                        with patch.object(v, "work"):
                            v.submit()
                        v.busy = "talk"
                        v.process("delta", "好的\n```triorelay-task\n按约定检查登录并补测试\n```")
                        v.process("done", "完成")
                        self.assertEqual(len(v.jobs()), int(accept))
                        self.assertTrue(v.active())
                    launch.assert_called_once()
                    self.assertIn("团队进度", v.view.toPlainText())
                    self.assertNotIn("triorelay-task", v.view.toPlainText())
                    self.assertEqual(confirm.call_args.kwargs["brief"], "按约定检查登录并补测试")
                    uid = launch.call_args.args[0]
                    s.db.execute("UPDATE jobs SET status='运行中' WHERE uid=?", (uid,))
                    s.active = uid
                    for kind, detail in [("note", "组队讨论 · Claude"), ("report", "**主管复核**"),
                                         ("note", "本机测试 3 项"), ("ledger", "外部台账已核实")]:
                        s.db.execute("INSERT INTO activity(uid,kind,detail) VALUES(?,?,?)",
                                     (uid, kind, detail))
                        self.assertEqual(v.jobs()[0][2], detail)
                    s.active = None
                    s.db.execute("UPDATE jobs SET status='通过' WHERE uid=?", (uid,))
                    v.render()
                    for label in ("外部台账已核实", "本机测试 3 项", "主管复核"):
                        self.assertIn(label, v.view.toPlainText())
                    self.assertNotIn("**主管复核**", v.view.toPlainText())
                    launch.assert_called_once()
                self.assertEqual(s.chats.count(), 1)
                v.target = 1
                v.busy = "inspect"
                v.process(
                    "done", {"identity": "b", "models": [("m", "Model", True, True)]}
                )
                self.assertEqual(s.chats.count(), 0)
                self.assertIsNone(v.remote)
            finally:
                s.close()
                s.db.close()

    def test_account_panel(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        import tempfile
        import studio
        from pathlib import Path

        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio.w, "DB", Path(tmp) / "db"),
        ):
            s = studio.Studio()
            try:
                live = s.shell.live
                live.profiles = {
                    0: {
                        "identity": "sample",
                        "plan": "team",
                        "windows": [
                            {
                                "windowDurationMins": 300,
                                "usedPercent": 12,
                                "resetsAt": None,
                            }
                        ],
                    },
                    1: {},
                }
                seen = []

                def check():
                    seen.extend([live.labels[0].text(), live.actions[1].text()])
                    live.pane.reject()

                QTimer.singleShot(50, check)
                live.accounts()
                self.assertIn("88%", seen[0])
                self.assertEqual(seen[1], "官方登录")
                live.busy = "login"
                live.target = 1
                live.cancel = threading.Event()
                QTimer.singleShot(50, check)
                live.accounts()
                self.assertTrue(live.cancel.is_set())
                self.assertEqual(seen[-1], "取消登录")
                live.busy = None
                from PySide6.QtCore import QMimeData
                from PySide6.QtGui import QPixmap

                data = QMimeData()
                pix = QPixmap(12, 12)
                pix.fill()
                data.setImageData(pix)
                live.model = "m"
                live.profile["models"] = [("m", "Model", False, True)]
                live.input.insertFromMimeData(data)
                self.assertFalse(live.photos)
                live.profile["models"] = [("m", "Model", True, True)]
                live.input.insertFromMimeData(data)
                self.assertEqual(len(live.photos), 1)
                live.rename(0, "测试账号")
                self.assertEqual(
                    s.db.execute("select alias from chat_names").fetchone()[0],
                    "测试账号",
                )
                app.processEvents()
            finally:
                s.close()
                s.db.close()

    def test_quota_mapping(self):
        from account_panel import quotas, bridge_profile

        self.assertEqual(
            quotas(
                {
                    "windows": [
                        {"windowDurationMins": 10080, "usedPercent": 0},
                        {"windowDurationMins": 300, "usedPercent": 100},
                    ]
                }
            ),
            [(0, None), (100, None)],
        )
        self.assertEqual(
            quotas(
                {
                    "windows": [
                        {"windowDurationMins": 300, "usedPercent": 18, "resetsAt": 123},
                        {"windowDurationMins": 60, "usedPercent": 50},
                    ]
                }
            ),
            [None, None],
        )
        self.assertEqual(
            quotas(
                bridge_profile(
                    {
                        "quota": {
                            "windows": [{"name": "weekly", "remaining_percent": 62}]
                        }
                    }
                )
            ),
            [None, (62, None)],
        )
        self.assertEqual(
            quotas(
                bridge_profile(
                    {
                        "quota": {
                            "stale": True,
                            "windows": [{"name": "5h", "remaining_percent": 62}],
                        }
                    }
                )
            ),
            [None, None],
        )

    def test_panel_refresh_failure_and_small_screen(self):
        from PySide6.QtWidgets import QApplication, QScrollArea
        import studio
        from account_panel import Accounts
        import tempfile
        from pathlib import Path

        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio.w, "DB", Path(tmp) / "db"),
        ):
            s = studio.Studio()
            v = s.shell.live
            dlg = v.pane = Accounts(v)
            try:
                v.profiles[0] = {
                    "plan": "team",
                    "identity": "example",
                    "models": [],
                    "windows": [
                        {"windowDurationMins": 300, "usedPercent": 91, "resetsAt": 1},
                        {"windowDurationMins": 10080, "usedPercent": 0},
                    ],
                }
                dlg.refresh()
                dlg.resize(610, 420)
                dlg.show()
                app.processEvents()
                meters = dlg.cards[0][3]
                self.assertEqual(meters[0].reset.text(), "待刷新")
                self.assertEqual(meters[1].amount.text(), "100%")
                self.assertGreater(
                    dlg.findChild(QScrollArea).horizontalScrollBar().maximum(), 0
                )
                v.input.setPlainText("draft")
                v.cancel = threading.Event()
                v.busy = "inspect"
                v.target = 0
                v.process("error", "检查失败")
                self.assertEqual(v.input.toPlainText(), "draft")
                self.assertEqual(v.actions[0].text(), "重试")
                self.assertIn(v.names[0], dlg.feedback.text())
                self.assertTrue(meters[1].bar.isHidden())
            finally:
                dlg.reject()
                v.pane = None
                s.close()
                s.db.close()

    def test_google_groups(self):
        from account_usage import gemini_windows
        from account_panel import quotas

        other = {
            "name": "Claude",
            "buckets": [{"window": "5h", "remaining_fraction": 1}],
        }
        gem = {
            "name": "Gemini",
            "buckets": [
                {"window": "5h", "remaining_fraction": 0.347},
                {"window": "weekly", "remaining_fraction": 0},
            ],
        }
        report = {"command": {"data": {"groups": [other, gem]}}}
        self.assertEqual(
            quotas({"windows": gemini_windows(report)}), [(34.7, None), (0, None)]
        )
        self.assertFalse(gemini_windows({"command": {"data": {"groups": [other]}}}))

    def test_extra_profile(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as root:
            self.assertNotEqual(
                rpc.environment(4, Path(root))["CODEX_HOME"],
                rpc.environment(1, Path(root))["CODEX_HOME"],
            )
            with self.assertRaises(rpc.ChatError):
                rpc.environment(2, Path(root))

    def test_add_profile(self):
        from PySide6.QtWidgets import QApplication
        from account_panel import Accounts
        from pathlib import Path
        import tempfile
        import studio

        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio.w, "DB", Path(tmp) / "db"),
        ):
            s = studio.Studio()
            v = s.shell.live
            dlg = v.pane = Accounts(v)
            try:
                with (
                    patch("account_panel.QMenu") as menu,
                    patch(
                        "account_panel.QInputDialog.getText",
                        return_value=("新账号", True),
                    ),
                    patch.object(v, "request") as request,
                ):
                    instance = menu.return_value
                    instance.addAction.side_effect = ["new", "claude", "gemini"]
                    instance.exec.return_value = "new"
                    dlg.add_btn.click()
                    app.processEvents()
                    request.assert_called_once_with(4)
                self.assertEqual(len(dlg.cards), 5)
                self.assertEqual(v.actions[4].text(), "连接")
            finally:
                dlg.reject()
                s.close()
                s.db.close()
            s = studio.Studio()
            try:
                self.assertEqual(s.shell.live.names[4], "新账号")
            finally:
                s.close()
                s.db.close()
