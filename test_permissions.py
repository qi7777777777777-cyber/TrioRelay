import json
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import threading
import workflow as w
import grants as g


class Permissions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.db = w.connect(Path(self.folder) / "test.db")
        self.addCleanup(self.db.close)
        self.ref = "perf/ok"
        self.user = "owner"
        pre = patch.object(w.api, "preflight")
        pre.start()
        self.addCleanup(pre.stop)

        def run(args, *_):
            if args[0] != "gh":
                return ""
            if args[2] == "user":
                return self.user
            return json.dumps(
                dict(
                    state="open",
                    number=34,
                    user=dict(login="owner"),
                    head=dict(
                        repo=dict(
                            fork=True,
                            owner=dict(login="owner"),
                            full_name="owner/r",
                            default_branch="master",
                        ),
                        ref=self.ref,
                    ),
                    base=dict(repo=dict(full_name="up/r"), ref="trunk"),
                )
            )

        m = patch.object(w.api, "run", side_effect=run)
        m.start()
        self.addCleanup(m.stop)

    def test_only_implementer(self):
        scope = g.resolve(self.folder, "up/r#34", "up/r#34")
        uid = w.create(self.db, "test", self.folder, False, grants=scope)
        with (
            patch.object(w.api, "bridge", return_value=dict(task_id="mock")) as b,
            patch.object(
                w.api, "answer", side_effect=lambda q, *_: "ok\n" + q["tag"] + " DONE"
            ),
        ):
            self.assertEqual(w.execute(self.db, uid, threading.Event()), "待人工验收")
            a, *rest = [c.kwargs["message"] for c in b.call_args_list]
            self.assertIn("owner/r 分支 perf/ok", a)
            self.assertIn("发布技术回复", a)
            self.assertIn("禁止 --force", a)
            for msg in rest:
                self.assertNotIn("perf/ok", msg)
                self.assertIn(w.api.RULE, msg)

    def test_scope(self):
        self.assertEqual(g.resolve(self.folder), [])
        self.assertNotIn("普通推送", g.describe(g.resolve(self.folder, "", "up/r#34")))
        self.assertNotIn("技术回复", g.describe(g.resolve(self.folder, "up/r#34")))
        for bad in ["up/r#0", "up/r#34 up/r#34", "x#123", "up/r#34;"]:
            with self.assertRaises(ValueError):
                g.resolve(self.folder, bad)
        for ref in ["main", "trunk", "master", "-x", "+a", "a:b", "feat/../main"]:
            self.ref = ref
            with self.assertRaises(ValueError):
                g.resolve(self.folder, "up/r#34")

    def test_resume_keeps_original_permissions(self):
        scope = g.resolve(self.folder, "", "up/r#34")
        uid = w.create(self.db, "test", self.folder, False, 2, scope)
        with (
            patch.object(w.api, "bridge", return_value=dict(task_id="mock")) as b,
            patch.object(w.api, "answer", side_effect=ConnectionError) as a,
        ):
            with self.assertRaises(ConnectionError):
                w.execute(self.db, uid, threading.Event())
            flags = iter(["NEXT", "NEXT", "NEXT", "NEXT", "NEXT", "DONE"])
            a.side_effect = lambda q, *_: "ok\n" + q["tag"] + " " + next(flags)
            self.assertEqual(w.execute(self.db, uid, threading.Event()), "待人工验收")
            self.assertEqual(b.call_count, 6)
            for idx in (0, 3):
                msg = b.call_args_list[idx].kwargs["message"]
                self.assertIn("up/r#34 · 发布技术回复", msg)
                self.assertNotIn("普通推送至", msg)

    def test_recheck(self):
        scope = g.resolve(self.folder, "up/r#34")
        with self.assertRaises(ValueError):
            w.create(self.db, "test", grants=scope)

        uid = w.create(self.db, "test", self.folder, False, grants=scope)
        self.ref = "another"
        with patch.object(w.api, "bridge") as b, self.assertRaises(ValueError):
            w.execute(self.db, uid, threading.Event())
        b.assert_not_called()
        self.user = "other"
        with self.assertRaises(ValueError):
            g.resolve(self.folder, "", "up/r#34")
