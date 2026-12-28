import unittest
import subprocess
import json
import tempfile
import threading
import os
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import workflow as w
from adapter import answer as real_answer, preflight as real_preflight
from studio import Studio, QApplication


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "queue.db"
        self.db = w.connect(self.file)
        self.addCleanup(lambda: self.db.close())
        self.stop = threading.Event()
        for name in ("bridge", "answer", "preflight"):
            mock = patch.object(w.api, name)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)
        self.bridge.return_value = {"task_id": "task_test"}
        self.answer.side_effect = lambda q, *_: "good\n" + q["tag"] + " DONE"

    def live(self):
        return w.create(self.db, "test", str(self.file.parent), False)

    def council(self, review="DONE", verify=False, limit=3):
        uid = (self.project_job(self.sample, auto_team=True, limit=limit) if verify else
               w.create(self.db, "test", str(self.file.parent), False, 1, auto_team=True))
        a = dict(lead="codex", implement="claude", review="antigravity", reason="A")
        b = dict(lead="claude", implement="antigravity", review="codex", reason="B")
        votes = [a,b,b,dict(lead="核对",implement="修复",review="检查")]
        flags = iter(["NEXT",review,"DONE"])
        def answer(q,*args):
            if votes:
                return "```json\n"+json.dumps(votes.pop(0))+"\n```"
            return "evidence\n"+q["tag"]+" "+next(flags)
        self.answer.side_effect = answer
        return uid

    def test_council(self):
        uid = self.council()
        self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")
        calls = self.bridge.call_args_list
        self.assertEqual([c.kwargs["agent"] for c in calls],
                         ["claude","antigravity","codex","claude","antigravity","codex","claude"])
        self.assertIn("修复",calls[4].kwargs["message"])
        w.execute(self.db,uid,self.stop)
        self.assertEqual(self.bridge.call_count,7)

    def test_council_veto(self):
        uid = self.council("NEXT")
        self.assertEqual(w.execute(self.db,uid,self.stop),"达到上限")

    def test_council_blind_review(self):
        uid = self.council()
        w.execute(self.db, uid, self.stop)
        calls = self.bridge.call_args_list
        self.assertNotIn("antigravity · evidence", calls[5].kwargs["message"])
        self.assertIn("antigravity · evidence", calls[6].kwargs["message"])
        self.assertIn("仅剩协调端核对时", calls[6].kwargs["message"])
        self.assertIn("第 1 轮，共限 1 轮", calls[6].kwargs["message"])

    def test_discussion_scope_ends_before_execution(self):
        uid = self.council()
        original = self.answer.side_effect
        def reply(q, *args):
            raw = original(q, *args)
            if self.bridge.call_count == 4:
                return json.dumps(dict(lead="核对证据。本轮仅讨论，不执行、不派单。",
                                       implement="修复", review="检查"))
            return raw
        self.answer.side_effect = reply
        w.execute(self.db, uid, self.stop)
        calls = self.bridge.call_args_list
        self.assertIn("仅描述组队结束后", calls[3].kwargs["message"])
        for call in calls[4:]:
            msg = call.kwargs["message"]
            self.assertIn("组队讨论已结束", msg)
            self.assertNotIn("本轮仅讨论", msg)
        self.assertIn("核对证据", calls[6].kwargs["message"])

    def run_false_done(self, results, limit=3):
        uid = self.council(verify=True, limit=limit)
        first = self.answer.side_effect

        def reply(q, *args):
            if self.bridge.call_count <= 7:
                return first(q, *args)
            return "verified\n" + q["tag"] + " DONE"

        self.answer.side_effect = reply
        with patch.object(w.verification, "verify", side_effect=results):
            return w.execute(self.db, uid, self.stop)

    failure = dict(head="abc", digest="123", code=1, count=1,
                   failed=["sample.Bounds.test_upper"], passed=False)

    def test_council_rework_evidence(self):
        success = dict(self.failure, digest="456", code=0, failed=[], passed=True)
        self.assertEqual(self.run_false_done([self.failure, success]), "通过")
        self.assertIn("sample.Bounds.test_upper", self.bridge.call_args_list[7].kwargs["message"])
        self.assertEqual(self.bridge.call_count, 10)
        steps = self.db.execute(
            "select step from activity where detail like '本机测试 % · HEAD %' order by rowid"
        ).fetchall()
        self.assertEqual(steps, [(2,), (5,)])

    def test_council_false_done_at_limit(self):
        self.assertEqual(self.run_false_done([self.failure], limit=1), "测试失败")
        self.assertEqual(self.bridge.call_count, 7)

    def test_council_false_done_no_progress(self):
        self.assertEqual(self.run_false_done([self.failure] * 2), "无进展")
        self.assertEqual(self.bridge.call_count, 10)

    def test_council_false_done_rework_cap(self):
        failures = [dict(self.failure, digest=str(i)) for i in range(4)]
        self.assertEqual(self.run_false_done(failures, limit=5), "测试失败")
        self.assertEqual(self.bridge.call_count, 16)

    def test_council_exhausted_before_vote(self):
        uid = self.council()
        self.preflight.side_effect = real_preflight
        self.bridge.return_value = {
            "coordinator": {"dispatch_enabled": True},
            "agents": [dict(agent=a, available=True, quota=dict(
                status="exhausted" if a == "claude" else "ok")) for a, _ in w.ROLES],
        }
        with self.assertRaisesRegex(ValueError, "claude.*额度不足"):
            w.execute(self.db, uid, self.stop)
        self.assertEqual([c.args[0] for c in self.bridge.call_args_list], ["list_agents"])

    def test_council_bad_vote(self):
        uid = self.council()
        self.answer.side_effect = lambda *_: "{}"
        for _ in range(2):
            with self.assertRaises(ValueError):
                w.execute(self.db,uid,self.stop)
        self.assertEqual(self.bridge.call_count,1)

    def test_council_interrupted_reason(self):
        uid = self.council()
        original = self.answer.side_effect
        def interrupted(q, *args):
            raw = original(q, *args)
            if self.bridge.call_count == 1:
                vote = raw.splitlines()[1]
                return vote[:-2] + "partial" + vote
            return raw
        self.answer.side_effect = interrupted
        self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")
        self.assertEqual(self.bridge.call_count, 7)

    def test_council_conflicting_fragments(self):
        uid = self.council()
        vote = json.dumps(dict(lead="codex", implement="claude", review="antigravity", reason="ok"))
        self.answer.side_effect = lambda *_: vote[:-2].replace("codex", "claude") + vote
        with self.assertRaisesRegex(ValueError, "格式无效"):
            w.execute(self.db, uid, self.stop)
        self.assertEqual(self.bridge.call_count, 1)

    def test_registration_failure_blocks_rework(self):
        self.db.execute("""create trigger deny_registration before insert on activity
            when new.kind='registration' and new.step=3
            begin select raise(abort,'registration failed'); end""")
        with self.assertRaisesRegex(w.sqlite3.IntegrityError, "registration failed"):
            self.run_false_done([self.failure])
        self.assertEqual(self.bridge.call_count, 7)
        self.assertIsNone(self.db.execute("select task from sends where step=3").fetchone())

    def test_council_unknown(self):
        uid = self.council()
        self.bridge.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            w.execute(self.db,uid,self.stop)
        with self.assertRaisesRegex(ValueError,"禁止重派"):
            w.execute(self.db,uid,self.stop)
        self.assertEqual(self.bridge.call_count,1)

    def test_council_resume(self):
        uid = self.council()
        original = self.answer.side_effect
        self.answer.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            w.execute(self.db,uid,self.stop)
        self.db.close()
        self.db = w.connect(self.file)
        self.answer.side_effect = original
        self.assertEqual(w.execute(self.db,uid,self.stop),"待人工验收")
        self.assertEqual(self.bridge.call_count,7)

    def test_demo(self):
        uid = w.create(self.db, "demo")
        with patch.object(self.stop, "wait", return_value=False):
            self.assertEqual(w.execute(self.db, uid, self.stop), "通过")
        self.bridge.assert_not_called()
        self.preflight.assert_not_called()

    def test_resume(self):
        uid = self.live()
        self.answer.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            w.execute(self.db, uid, self.stop)
        self.db.close()
        self.db = w.connect(self.file)
        self.answer.side_effect = lambda q, *_: "stop\n" + q["tag"] + " BLOCKED"
        self.assertEqual(w.execute(self.db, uid, self.stop), "遇阻")
        self.assertEqual(self.bridge.call_count, 1)

    def test_unknown(self):
        uid = self.live()
        self.bridge.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            w.execute(self.db, uid, self.stop)
        with self.assertRaisesRegex(ValueError, "禁止重发"):
            w.execute(self.db, uid, self.stop)
        self.assertEqual(self.bridge.call_count, 1)

    def test_repair(self):
        uid = self.live()
        flags = iter(["NEXT"] * 5 + ["DONE"])
        self.answer.side_effect = lambda q, *_: (
            "result\n" + q["tag"] + " " + next(flags)
        )
        self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")
        self.assertEqual(
            [c.kwargs["agent"] for c in self.bridge.call_args_list],
            ["codex", "antigravity", "claude"] * 2,
        )

    def test_council_verified(self):
        uid = self.council(verify=True)
        self.assertEqual(w.execute(self.db, uid, self.stop), "通过")
        row = json.loads(self.db.execute("select result from checks").fetchone()[0])
        self.assertEqual((row["code"],row["count"]),(0,1))

    def project_job(self, body, auto_team=False, limit=3):
        root = self.file.parent / "repo"
        root.mkdir()
        self.source = root / "test_sample.py"
        self.source.write_text(body, encoding="utf8")
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Test",
                "-c",
                "user.email=t@example.org",
                "commit",
                "-qm",
                "sample",
            ],
        ):
            subprocess.run(["git", *args], cwd=root, check=True)
        return w.create(self.db, "verify", str(root), False, limit=limit, verify=True, auto_team=auto_team)

    sample = "import unittest\nclass T(unittest.TestCase):\n    def test_sample(self): assert True\n"

    def test_false_done(self):
        uid = self.project_job(self.sample.replace("True", "False"))
        self.assertEqual(w.execute(self.db, uid, self.stop), "测试失败")
        row = json.loads(self.db.execute("select result from checks").fetchone()[0])
        self.assertEqual((row["code"], row["count"]), (1, 1))
        self.assertEqual(len(row["digest"]), 64)
        self.assertTrue(row["failed"])

    def test_verified(self):
        uid = self.project_job(self.sample)
        self.assertEqual(w.execute(self.db, uid, self.stop), "通过")

    def test_empty_suite(self):
        uid = self.project_job("")
        self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")

    def test_changed_test(self):
        uid = self.project_job(self.sample)
        self.source.write_text("# removed")
        self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")

    def test_rephrased_failure(self):
        uid = self.project_job(self.sample.replace("True", "False"))
        self.answer.side_effect = lambda q, *_: f"different {q['tag']}\n{q['tag']} NEXT"
        self.assertEqual(w.execute(self.db, uid, self.stop), "无进展")
        self.assertEqual(self.bridge.call_count, 6)

    def test_running_deadline(self):
        import adapter

        self.bridge.return_value = {"status": "running"}
        with patch.object(adapter, "time") as clock, patch.object(self.stop, "wait"):
            clock.monotonic.side_effect = [0, 1, 2, 3, 4, 1801]
            with self.assertRaises(TimeoutError):
                real_answer(
                    dict(task="original", agent="claude", cwd="."),
                    self.stop,
                    lambda _: None,
                )
        self.assertEqual(self.bridge.call_count, 1)

    def test_expired_reconcile(self):
        uid = self.live()
        self.answer.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            w.execute(self.db, uid, self.stop)
        with self.db:
            self.db.execute("update receipts set expires=started")
        self.db.close()
        self.db = w.connect(self.file)
        self.answer.side_effect = real_answer
        self.bridge.reset_mock()
        self.bridge.return_value = {"status": "running"}
        with patch.object(self.stop, "wait", side_effect=AssertionError):
            self.assertEqual(w.execute(self.db, uid, self.stop), "等待超时")
        self.bridge.assert_called_once()
        self.bridge.side_effect = ConnectionError
        self.assertEqual(w.execute(self.db, uid, self.stop), "等待超时")
        self.assertEqual(self.bridge.call_count, 2)
        rid = self.db.execute("select rid from sends").fetchone()[0]
        self.bridge.side_effect = [
            {"status": "completed"},
            {"result_text": "stop\n" + rid + " BLOCKED"},
        ]
        self.assertEqual(w.execute(self.db, uid, self.stop), "遇阻")
        self.assertEqual(
            [c.args[0] for c in self.bridge.call_args_list],
            ["check_task"] * 3 + ["get_result"],
        )
        self.assertEqual(
            self.db.execute("select expires-started from receipts").fetchone()[0], 0
        )

    def test_legacy_receipt(self):
        uid = self.live()
        self.answer.side_effect = ConnectionError
        with self.assertRaises(ConnectionError):
            w.execute(self.db, uid, self.stop)
        # Recreate the pre-upgrade schema in the disposable fixture.
        self.db.execute("drop table receipts")
        self.db.close()
        self.db = w.connect(self.file)
        self.answer.side_effect = real_answer
        self.bridge.return_value = {"status": "queued"}
        with patch.object(self.stop, "wait", side_effect=AssertionError):
            self.assertEqual(w.execute(self.db, uid, self.stop), "等待超时")
        self.assertEqual(
            [c.args[0] for c in self.bridge.call_args_list],
            ["dispatch_task", "check_task"],
        )

    def test_resume_evidence(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                if changed:
                    self.source.parent.rename(self.file.parent / "old")
                uid = self.project_job(self.sample)

                def halt():
                    if self.db.execute(
                        "select 1 from checks where uid=? and result is not null",
                        (uid,),
                    ).fetchone():
                        self.stop.set()

                with self.assertRaisesRegex(ValueError, "已停止"):
                    w.execute(self.db, uid, self.stop, halt)
                self.stop.clear()
                if changed:
                    (self.source.parent / "change.py").write_text("x=1")
                with (
                    patch.object(w.verification, "verify", side_effect=AssertionError),
                    patch.object(w.api, "answer", side_effect=AssertionError),
                ):
                    self.assertEqual(
                        w.execute(self.db, uid, self.stop),
                        "待人工验收" if changed else "通过",
                    )

    def test_interrupted_check(self):
        uid = self.project_job(self.sample)
        with (
            patch.object(w.verification, "verify", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            w.execute(self.db, uid, self.stop)
        with patch.object(w.verification, "verify", side_effect=AssertionError):
            self.assertEqual(w.execute(self.db, uid, self.stop), "待人工验收")
        self.assertEqual(self.bridge.call_count, 3)

    def test_bad_saved_report(self):
        uid = self.live()
        self.answer.side_effect = lambda *a: "bad"
        with self.assertRaises(ValueError):
            w.execute(self.db, uid, self.stop)
        with self.db:
            self.db.execute("update receipts set raw='changed'")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            w.execute(self.db, uid, self.stop)
        self.answer.assert_called_once()

    def test_isolate(self):
        for p in [w.ROOT, w.ROOT.parent]:
            with self.assertRaises(ValueError):
                w.allowed(p)
        self.live()
        with self.assertRaises(ValueError):
            self.live()

    def test_ui(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(w, "connect", return_value=self.db):
            panel = Studio()
            self.assertFalse(panel.settings_dialog.isVisible())
            self.assertEqual(panel.push_targets.text(), "")
            panel.shell.options()
            app.processEvents()
            self.assertTrue(panel.project.isVisible())
            panel.settings_dialog.accept()
            panel.close()


if __name__ == "__main__":
    unittest.main()
