import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
import studio
import workflow
import chat_rpc as rpc


def profile(owner, used):
    return dict(
        identity=owner,
        windows=[dict(usedPercent=used)],
        models=[("model", "Model", True, True)],
        plan="Team",
    )


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(workflow, "DB", Path(tmp.name) / "app.db")
        db.start()
        self.addCleanup(db.stop)
        self.s = studio.Studio()
        self.addCleanup(self.s.db.close)
        self.addCleanup(self.s.close)
        self.app.processEvents()
        self.v = v = self.s.shell.live
        v.open()
        v.binary = ("binary", "stamp")
        v.cancel = threading.Event()
        for slot in (1, 0):
            v.target, v.busy = slot, "inspect"
            v.process("done", profile(str(slot), 20))

    def test_preflight(self):
        v = self.v
        with patch.object(v, "work") as work:
            v.input.setPlainText("仅新消息")
            v.send.click()
            self.assertEqual(work.call_args.args[0], "route")
            self.assertFalse(v.db.execute("SELECT 1 FROM chat_messages").fetchone())
            v.busy = "route"
            v.process("done", ({0: profile("0", 100), 1: profile("1", 25)}, {}, 1))
            self.assertEqual(work.call_args.args[:2], ("talk", 1))
            self.assertEqual(work.call_count, 2)
            self.assertEqual(v.db.execute("SELECT slot FROM chats").fetchall(), [(1,)])
            self.assertEqual(
                v.db.execute("SELECT slot FROM chat_resume").fetchone(), (1,)
            )
            v.busy = None
            v.flush.stop()

    def test_existing_thread_no_replay(self):
        v = self.v
        v.cid, mid = rpc.begin(v.db, 0, "0", None, "私有历史", "model", 0)
        v.remote = "old"
        v.input.setPlainText("未发送")
        with patch.object(v, "work") as work:
            v.submit()
            v.busy = "route"
            v.process("done", ({0: profile("0", 100), 1: profile("1", 25)}, {}, 1))
            self.assertEqual(work.call_count, 1)
            self.assertEqual(v.slot, 1)
            self.assertIsNone(v.remote)
            self.assertIsNone(v.cid)
            self.assertEqual(v.input.toPlainText(), "未发送")
            self.assertEqual(
                v.db.execute("select count(*) from chat_messages").fetchone()[0], 1
            )

    def test_restoring_other_slots_does_not_select_them(self):
        v = self.v
        v.route_reason = "restore"
        v.routed(({1: profile("1", 10)}, {}, 1))
        self.assertEqual(v.slot, 0)
        self.assertEqual(v.profiles[1]["identity"], "1")
        v.set_switch(False)
        self.assertFalse(v.route("send"))
        self.assertEqual(
            v.db.execute(
                "SELECT value FROM chat_settings WHERE name='auto_switch'"
            ).fetchone(),
            (0,),
        )

    def test_skip_stale_duplicate_and_wrong_identity(self):
        with patch.object(rpc, "Server") as server:
            server.return_value.__enter__.return_value.inspect.side_effect = [
                profile("0", 100),
                profile("0", 10),
                profile("wrong", 20),
                profile("5", None),
                profile("6", 10),
            ]
            _, errors, chosen = rpc.route_accounts(
                self.v.root,
                self.v.binary,
                0,
                "0",
                [
                    (1, "binary", "stamp", "0"),
                    (4, "binary", "stamp", "4"),
                    (5, "binary", "stamp", "5"),
                    (6, "binary", "stamp", "6"),
                ],
                "send",
                threading.Event(),
            )
        self.assertIn(4, errors)
        self.assertEqual(chosen, 6)
        self.assertEqual(
            rpc.quota_state(dict(windows=[dict(usedPercent=100, resetsAt=1)])),
            "unknown",
        )
        self.assertEqual(rpc.quota_state(profile("id", 99.9)), "available")

    def test_quota_reply_never_replays(self):
        v = self.v
        v.cid, v.mid = rpc.begin(v.db, 0, "0", None, "已发请求", "model", 0)
        v.busy = "talk"
        with patch.object(v, "work") as work:
            v.process("limit", "额度用尽")
            work.assert_called_once()
            self.assertEqual(v.route_reason, "limit")
            v.busy = "route"
            v.process("done", ({1: profile("1", 22)}, {}, 1))
            work.assert_called_once()
            self.assertEqual(v.slot, 1)
            self.assertEqual(
                v.db.execute("SELECT state FROM chat_messages").fetchone(), ("未完成",)
            )

    def test_saved_without_resume(self):
        v = self.v
        with v.db:
            v.db.execute("delete from chat_resume")
        with (
            patch.object(rpc, "verified_client", return_value=v.binary),
            patch.object(v, "work") as work,
        ):
            v.restore_account()
            work.assert_called_once_with("inspect", 0)

    def test_no_candidate_keeps_draft(self):
        v = self.v
        v.input.setPlainText("draft")
        with patch.object(v, "work") as work:
            v.submit()
            v.busy = "route"
            v.process("done", ({0: profile("0", 100), 1: profile("1", 100)}, {}, None))
            work.assert_called_once()
            self.assertEqual(v.input.toPlainText(), "draft")
            self.assertEqual(v.slot, 0)

    def test_startup_checks_workers_without_blocking_chat(self):
        v = self.v
        with (
            patch.object(v, "restore_account") as restore,
            patch("chat_ui.threading.Thread") as thread,
        ):
            v.startup()
            v.request(2)
            v.request(3)
            restore.assert_called_once()
            thread.return_value.start.assert_called_once()
            self.assertTrue(v.checking_workers)
            self.assertIsNone(v.busy)
            self.assertFalse(v.input.isReadOnly())
        v.busy = "talk"
        v.finish_workers(
            {2: dict(available=True, windows=[]), 3: dict(available=True, windows=[])},
            "",
        )
        self.assertEqual(v.busy, "talk")
        self.assertTrue(v.workers[2]["available"])
        self.assertIn(3, v.observed)
        v.busy = None

    def test_failed_worker_refresh_clears_stale_state(self):
        v = self.v
        v.finish_workers({2: dict(available=True), 3: dict(available=True)}, "")
        v.finish_workers({}, "无法连接")
        self.assertFalse(v.workers)
        self.assertNotIn(2, v.observed)
        self.assertEqual(v.account_errors[3], "无法连接")
        self.assertEqual(v.profile["identity"], "0")

    def test_explicit_limit_only(self):
        rpc.check_service_error(dict(code=429, message="too many requests"))
        with self.assertRaises(rpc.QuotaError):
            rpc.check_service_error(dict(codexErrorInfo="usageLimitExceeded"))
        with self.assertRaises(rpc.AuthorizationError):
            rpc.check_service_error(dict(code=401, message="usage limit reached"))
