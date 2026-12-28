"""Offline safety checks using disposable Git repos, without any dispatch."""

import json
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import project_flow as f
import workflow as w
import board


def spec():
    return dict(
        name="检索",
        decision="只改副本",
        steps=[
            dict(title="匹配", goal="实现匹配", files=["match.py"]),
            dict(title="检索", goal="实现检索", files=["history.py"]),
        ],
    )


def block(p):
    return "```triorelay-plan\n" + json.dumps(p) + "\n```"


class PlanTests(unittest.TestCase):
    def test_format(self):
        text = block(spec())
        self.assertEqual(f.parse("讨论\n" + text), spec())
        self.assertIsNone(f.parse("普通讨论"))
        for s in [
            text + text,
            text + " 继续讨论",
            text.replace("match.py", "../file"),
            text.replace("match.py", "C:/file"),
        ]:
            with self.assertRaises(ValueError):
                f.parse(s)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = w.connect(self.root / "db")
        self.addCleanup(self.db.close)
        f.setup(self.db)

    def start(self):
        self.src = self.root / "src"
        self.src.mkdir()
        self.dest = self.root / "dest"
        f.git(self.src, "init")
        (self.src / "test_base.py").write_text("import unittest\n")
        f.git(self.src, "add", "test_base.py")
        f.git(
            self.src,
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-m",
            "test: 验证初始文件",
        )
        self.head = f.git(self.src, "rev-parse", "HEAD")
        pid = f.create(self.db, 1, spec(), self.src, self.dest, 1, 24, self.head)
        f.git(self.dest, "config", "user.name", "Tester")
        f.git(self.dest, "config", "user.email", "test@example.invalid")
        return pid

    def test_guard(self):
        pid = self.start()
        for action in (
            lambda: board.run(self.db, pid, threading.Event()),
            lambda: board.add(self.db, pid, "再加一项"),
        ):
            with self.assertRaises(ValueError):
                action()
        self.db.execute("UPDATE nodes SET goal='改范围'")
        with self.assertRaisesRegex(ValueError, "重新确认"):
            f.check(self.db, pid)

    def test_dispatch_budget(self):
        pid = self.start()
        with self.assertRaises(ValueError), self.db:
            f.reserve(self.db, pid, "expired", time.time() + 86401)
        with self.db:
            f.recovery.start(self.db, "first", pid)
        with self.assertRaises(ValueError), self.db:
            self.db.execute("INSERT INTO council VALUES('x',1,'a','second',NULL)")
            f.recovery.start(self.db, "second", pid)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM council").fetchone()[0], 0
        )
        self.assertEqual(
            self.db.execute("SELECT rid FROM receipts").fetchall(), [("first",)]
        )
        self.assertEqual(
            self.db.execute("SELECT rid FROM plan_calls").fetchall(), [("first",)]
        )

        f.extend(self.db, pid, 240, 24)
        count, seconds = f.remaining_budget(self.db, pid)
        self.assertEqual(count, 240)
        self.assertGreater(seconds, 23 * 3600)
        with self.assertRaises(ValueError):
            f.extend(self.db, pid, 240, 24)

    def test_replan_only_after_known_terminal(self):
        pid = self.start()
        p = spec()
        p["steps"][0]["goal"] = "匹配新规则"
        with self.db:
            self.db.execute("INSERT INTO jobs VALUES('j','{}','遇阻')")
            self.db.execute("UPDATE nodes SET uid='j',state='遇阻' WHERE id=1")
            self.db.execute("INSERT INTO sends VALUES('j',0,'r','sent')")
        with self.assertRaises(ValueError):
            f.prior(self.db, pid, p)
        (self.dest / "match.py").write_text("unfinished=True")
        with self.db:
            self.db.execute("INSERT INTO receipts(rid,raw) VALUES('r','stop')")
        before = f.prior(self.db, pid, p)
        new = self.root / "clean"
        f.create(self.db, 2, p, self.dest, new, 100, 12, before[2], pid, before)
        self.assertFalse((new / "match.py").exists())
        self.assertTrue((self.dest / "match.py").exists())

    def test_empty_search_skips_bodies(self):
        import chat_rpc
        import chat_search
        import sqlite3

        chat_rpc.setup(self.db)
        chat_rpc.begin(self.db, 0, "owner", None, "主题", "model", 0)
        expected = chat_rpc.history(self.db, 0, "owner")

        def titles_only(op, table, field, *_):
            if (
                op == sqlite3.SQLITE_READ
                and table == "chat_messages"
                and field in ("prompt", "reply")
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(titles_only)
        self.assertEqual(
            chat_search.search_history(self.db, 0, "owner", "　 "), expected
        )

    def test_chat_cancel(self):
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QSpinBox
        from PySide6.QtCore import QTimer
        import studio, chat_rpc

        app = QApplication.instance() or QApplication([])
        with (
            patch.object(w, "DB", self.root / "ui.db"),
            patch.object(w.api, "bridge", side_effect=AssertionError),
        ):
            s = studio.Studio()
            self.addCleanup(s.db.close)
            self.addCleanup(s.close)
            s.add.click()
            v = s.shell.live
            v.cid, mid = chat_rpc.begin(v.db, 0, "owner", None, "执行", "model", 0)
            with v.db:
                v.db.execute(
                    "UPDATE chat_messages SET state='完成',reply=?",
                    ("商讨正文\n" + block(spec()),),
                )
            self.start()
            s.folder.setText(str(self.src))
            v.render()
            self.assertIn("商讨正文", v.view.toPlainText())
            self.assertEqual(v.project_button.text(), "查看计划")
            budgets = []

            def cancel():
                d = app.activeModalWidget()
                budgets.extend(x.value() for x in d.findChildren(QSpinBox))
                d.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click()

            QTimer.singleShot(0, cancel)
            v.project_button.click()
            self.assertEqual(budgets, [240, 24])
            self.assertIsNone(f.current(v))
            self.assertEqual(v.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
            s.close()
            app.processEvents()

    def test_unconfirmed_draft(self):
        from types import SimpleNamespace
        import chat_rpc

        chat_rpc.setup(self.db)
        cid, mid = chat_rpc.begin(self.db, 0, "owner", None, "执行", "model", 0)
        with self.db:
            self.db.execute(
                "UPDATE chat_messages SET state='完成',reply=?", (block(spec()),)
            )
        v = SimpleNamespace(db=self.db, cid=cid, busy=None)
        self.assertEqual(f.pending(v), (mid, spec()))
        v.cid = "different"
        self.assertIsNone(f.pending(v))
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_two_process_stops(self):
        pid = self.start()
        worker = r"""
import json, os, sys, threading
import project_flow as f
db=f.w.connect(sys.argv[1])
pid,point=sys.argv[2:]
def offline(db,uid,*args):
    if point=="attached":
        os._exit(71)
    assert point=="committed"
    folder=f.Path(f.board.info(db,pid)[1])
    (folder/"match.py").write_text("result=True\n")
    head,digest,_=f.w.verification.snapshot(folder)
    proof=json.dumps(dict(head=head,digest=digest,count=1,passed=True))
    with db:
        db.execute("INSERT INTO checks VALUES(?,0,?)",(uid,proof))
        db.execute("UPDATE jobs SET status='通过' WHERE uid=?",(uid,))
    return "通过"
f.w.execute=offline
f.board.log=lambda *args:os._exit(72)
f.run(db,pid,threading.Event(),lambda:None)
"""
        for point, expected in (("attached", 71), ("committed", 72)):
            result = subprocess.run(
                [sys.executable, "-B", "-c", worker, str(self.root / "db"), pid, point],
                cwd=Path(__file__).parent,
                timeout=60,
            )
            self.assertEqual(result.returncode, expected)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1
            )
        stop = threading.Event()
        with patch.object(w, "execute", side_effect=AssertionError):
            self.assertEqual(f.run(self.db, pid, stop, stop.set), "已暂停")
        self.assertEqual(f.git(self.dest, "rev-list", "--count", "HEAD"), "2")
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM plan_versions").fetchone()[0], 1
        )
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)

    def test_chain(self):
        pid = self.start()
        stop = threading.Event()
        calls = []

        def execute(db, uid, *args):
            i = len(calls)
            calls.append(uid)
            self.assertEqual(
                db.execute("SELECT count(*) FROM plan_versions").fetchone()[0], i
            )
            path = self.dest / ("match.py", "history.py")[i]
            path.write_text("result=True\n")
            head, digest, _ = w.verification.snapshot(self.dest)
            proof = json.dumps(dict(head=head, digest=digest, count=1, passed=True))
            with db:
                db.execute("INSERT INTO checks VALUES(?,0,?)", (uid, proof))
                db.execute("UPDATE jobs SET status='通过' WHERE uid=?", (uid,))
            return "通过"

        with patch.object(w, "execute", execute):
            with (
                self.assertRaises(InterruptedError),
                patch.object(f.board, "log", side_effect=InterruptedError),
            ):
                f.run(self.db, pid, stop, lambda: None)
            self.assertEqual(len(calls), 1)
            self.assertEqual(f.run(self.db, pid, stop, lambda: None), "通过")
            self.assertEqual(f.run(self.db, pid, stop, lambda: None), "通过")
        self.assertEqual(len(calls), 2)
        self.assertEqual(f.git(self.dest, "rev-list", "--count", "HEAD"), "3")
        self.assertEqual(f.git(self.dest, "remote"), "")
        self.assertEqual(f.git(self.src, "rev-parse", "HEAD"), self.head)
        self.assertFalse((self.src / "match.py").exists())
        self.assertIn("匹配", f.context(self.db, pid))
        follow = spec()
        follow["decision"] = "新任务"
        self.assertEqual(
            f.prior(self.db, pid, follow)[3], f.git(self.dest, "rev-parse", "HEAD")
        )
        change = spec()
        change["steps"][1]["goal"] = "增加正文搜索"
        approved = f.prior(self.db, pid, change)
        self.assertEqual(len(approved[-1]), 1)
        new = self.root / "next"
        nxt = f.create(
            self.db, 2, change, self.dest, new, 240, 24, approved[2], pid, approved
        )
        self.assertTrue((new / "match.py").exists())
        self.assertFalse((new / "history.py").exists())
        self.assertTrue((self.dest / "history.py").exists())
        self.assertEqual(
            [t["state"] for t in board.tasks(self.db, nxt)], ["通过", board.PENDING]
        )
        with self.assertRaises(ValueError):
            f.check(self.db, pid)
        change["decision"] = "全新约束"
        self.assertEqual(f.compare(self.db, nxt, change)[1], 0)
