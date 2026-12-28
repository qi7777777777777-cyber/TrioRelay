import sqlite3
import json
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ledger_link as link
import workflow as w


class LedgerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root = root / "book"
        self.project = root / "case"
        self.project.mkdir()
        self.brief = self.root / "briefs" / "case.md"
        self.brief.parent.mkdir(parents=True)
        self.brief.write_text("- 项目：" + chr(96) + str(self.project) + chr(96), "utf8")
        scripts = self.root / "scripts"
        scripts.mkdir()
        self.pre = scripts / "precheck.py"
        self.pre.write_text("pass", "utf8")
        self.accept = scripts / "accept.py"
        self.accept.write_text(
            "import sys, pathlib\n"
            "a=sys.argv\n"
            "with pathlib.Path('验收记录.md').open('a',encoding='utf8') as f:\n"
            " print('| now |',a[1],'|',a[2],'| 1 |',a[4],'| brief |',a[-1],'| impl | level | |',file=f)\n",
            "utf8")
        self.cfg = link.bind(str(self.brief), self.project)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(link.SCHEMA)

    def post(self):
        return link.post(self.db, self.cfg, "abc", "start", "task_123a",
                         "执行中", "claude", "首单回执", "codex-gpt-default")

    def test_reconcile_after_commit(self):
        self.post()
        self.db.execute("update ledger_ops set done=0")
        self.db.commit()
        self.post()
        self.post()
        self.assertEqual(len((self.root / "验收记录.md").read_text("utf8").splitlines()), 1)

    def test_rejected_write_cannot_retry_blindly(self):
        with patch.object(link, "run", side_effect=RuntimeError("interrupted")):
            with self.assertRaises(RuntimeError):
                self.post()
        with self.assertRaisesRegex(ValueError, "核查"):
            self.post()
        self.assertFalse((self.root / "验收记录.md").exists())

    def test_replaced_script(self):
        self.pre.write_text("pass # replaced")
        with self.assertRaises(ValueError):
            link.preflight(self.cfg, "claude")

    def test_wrong_project(self):
        with self.assertRaises(ValueError):
            link.bind(str(self.brief), self.root)

    def test_precheck_failure(self):
        self.pre.write_text("raise SystemExit(2)")
        with self.assertRaises(ValueError):
            link.preflight(link.bind(str(self.brief), self.project), "claude")

    def test_rejected_process_requires_explicit_retry(self):
        script = self.accept.read_text("utf8")
        self.accept.write_text("if not __import__('pathlib').Path('ready').exists(): raise SystemExit(2)\n" + script, "utf8")
        self.cfg = link.bind(str(self.brief), self.project)
        with self.assertRaisesRegex(ValueError, "退出码"):
            self.post()
        (self.root / "ready").touch()
        with self.assertRaisesRegex(ValueError, "核查"):
            self.post()
        link.authorize_retry(self.db, self.cfg, "abc", "start")
        self.assertTrue(self.post())

    def test_missing_rework_evidence(self):
        self.db.execute("create table sends(uid,step,task)")
        self.db.execute("insert into sends values('abc',0,'task_abc')")
        self.db.execute("create table checks(uid,step,result)")
        job = dict(ledger=self.cfg, uid="abc", team_plan=dict(lead="claude"))
        with self.assertRaisesRegex(ValueError, "证据"):
            link.record(self.db, job, 3, print)
        self.db.execute("insert into checks values('abc',2,?)",
                        (json.dumps(dict(passed=True, digest="sample", code=0)),))
        with self.assertRaisesRegex(ValueError, "证据"):
            link.record(self.db, job, 3, print, "通过")

    def test_duplicate_marker_is_ambiguous(self):
        self.post()
        record = self.root / "验收记录.md"
        record.write_text(record.read_text("utf8") * 2, "utf8")
        self.db.execute("update ledger_ops set done=0")
        with self.assertRaisesRegex(ValueError, "核查"):
            self.post()

    def test_desktop_retry_only_with_consent(self):
        import studio
        app = studio.QApplication.instance() or studio.QApplication([])
        db = w.connect(self.root / "ui.db")
        self.addCleanup(db.close)
        with patch.object(w, "connect", return_value=db):
            panel = studio.Studio()
        self.addCleanup(panel.close)
        with patch.object(w.verification, "snapshot", return_value=("h", "d", ["test.py"])):
            uid = w.create(db, "test", str(self.project), False, 2, verify=True,
                           auto_team=True, ledger_config=self.cfg)
        panel.selected = uid
        with db:
            db.execute("insert into ledger_ops values(?, 'start', 'pending', -1)", (uid,))
        with (patch.object(panel, "confirm", return_value=True),
              patch.object(panel, "launch") as launch,
              patch.object(studio.QMessageBox, "question",
                           side_effect=[studio.QMessageBox.No, studio.QMessageBox.Yes])):
            panel.restore()
            self.assertEqual(db.execute("select done from ledger_ops").fetchone(), (-1,))
            panel.restore()
            self.assertIsNone(db.execute("select done from ledger_ops").fetchone())
            self.assertEqual(launch.call_count, 2)

    def test_changed_brief_and_overlap(self):
        with self.assertRaises(ValueError):
            link.bind(str(self.brief), self.project, [self.root.parent])
        self.brief.write_text(self.brief.read_text("utf8") + "\nchange", "utf8")
        with self.assertRaises(ValueError):
            self.post()

    def test_hard_link(self):
        (self.project / "copy.py").hardlink_to(self.pre)
        with self.assertRaises(ValueError):
            link.preflight(self.cfg, "claude")

    def exercise(self, reject=None):
        db = w.connect(self.root / "test.db")
        self.addCleanup(db.close)
        stop = threading.Event()
        snap = ("head", "digest", {"test.py": "fixed"})
        vote = dict(lead="claude", implement="codex", review="antigravity", reason="test")
        reports = iter([json.dumps(vote)] * 3 + [
            json.dumps(dict(lead="终审", implement="实施", review="检查"))])
        flags = iter(["NEXT"] * 3 + ["DONE"] * 3)
        calls = []
        def dispatch(method, folder, **kw):
            if len(calls) == 7:
                self.assertIn("返工", (self.root / "验收记录.md").read_text("utf8"))
            calls.append(kw["agent"])
            return {"task_id": f"task_{len(calls):02x}"}
        def reply(q, *_):
            if len(calls) <= 4:
                return next(reports)
            return "report\n" + q["tag"] + " " + next(flags)
        def script(cfg, name, *args):
            if name == "accept":
                if args[1] == reject:
                    raise ValueError("拒绝登记")
                actual(cfg, name, *args)
        actual = link.run
        failure = dict(head="head", digest="old", passed=False, count=3,
                       failed=["test.partial"], code=1)
        success = dict(failure, digest="digest", passed=True, failed=[], code=0)
        with (patch.object(w.api, "bridge", dispatch), patch.object(w.api, "answer", reply),
              patch.object(w.api, "preflight"), patch.object(link, "run", script),
              patch.object(w.verification, "snapshot", return_value=snap),
              patch.object(w.verification, "verify", side_effect=[failure, success])):
            uid = w.create(db, "test", str(self.project), False, 2, verify=True,
                           auto_team=True, ledger_config=self.cfg)
            if reject:
                with self.assertRaisesRegex(ValueError, "拒绝登记"):
                    w.execute(db, uid, stop)
                self.assertEqual(db.execute("select status from jobs").fetchone()[0], "需核查")
                with self.assertRaisesRegex(ValueError, "核查"):
                    w.execute(db, uid, stop)
            else:
                for _ in range(2):
                    self.assertEqual(w.execute(db, uid, stop), "通过")
                self.assertEqual(len((self.root / "验收记录.md").read_text("utf8").splitlines()), 3)
        return len(calls)

    def test_workflow_order_and_reopen(self):
        self.assertEqual(self.exercise(), 10)

    def test_redo_rejection(self):
        self.assertEqual(self.exercise("返工"), 7)

    def test_terminal_rejection(self):
        self.assertEqual(self.exercise("验收通过"), 10)

    def test_initial_rejection(self):
        self.assertEqual(self.exercise("执行中"), 5)

