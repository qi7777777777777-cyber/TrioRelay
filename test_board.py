import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import board
import workflow as w


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "test.db"
        self.db = w.connect(self.file)
        self.addCleanup(self.db.close)
        board.setup(self.db)
        self.p = board.project(self.db, "搜索")
        self.stop = threading.Event()

    def add(self, goal, deps=()):
        return board.add(self.db, self.p, goal, deps)

    def run_plan(self):
        board.run(self.db, self.p, self.stop)

    def test_failed_branch(self):
        a = self.add("接口")
        self.add("界面", [a])
        self.add("独立")
        with patch.object(w, "execute", side_effect=["测试失败", "通过"]) as run:
            self.run_plan()
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            [t["state"] for t in board.tasks(self.db, self.p)],
            ["测试失败", "等待依赖", "通过"],
        )

    def test_revise_and_late(self):
        a = self.add("搜索")
        b = self.add("界面", [a])
        self.add("交付", [a, b])
        with patch.object(w, "execute", return_value="通过"):
            self.run_plan()
        old = board.tasks(self.db, self.p)[0]
        board.revise(self.db, self.p, a, "支持中文")
        self.assertFalse(board.finish(self.db, old, "通过"))
        rows = board.tasks(self.db, self.p)
        self.assertEqual([r["rev"] for r in rows], [2, 2, 2])
        self.assertTrue(all(not r["uid"] for r in rows))
        self.assertNotIn("模拟通过", board.report(self.db, self.p))

    def test_project_boundaries(self):
        a = self.add("保密项目")
        p = board.project(self.db, "另一个")
        with self.assertRaises(ValueError):
            board.add(self.db, p, "错误", [a])
        self.assertNotIn("保密项目", board.report(self.db, p))
        with self.assertRaises(ValueError):
            board.revise(self.db, p, a, "越界")
        with self.assertRaises(ValueError):
            self.add("不存在", [999])

    def test_two_projects(self):
        self.add("左")
        q = board.project(self.db, "并行")
        board.add(self.db, q, "右")
        barrier = threading.Barrier(2, timeout=5)

        def work(db, uid, stop):
            barrier.wait()
            return "通过"

        def run(p):
            with closing(w.connect(self.file)) as db:
                board.run(db, p, self.stop)

        with patch.object(w, "execute", side_effect=work):
            threads = [threading.Thread(target=run, args=(p,)) for p in [self.p, q]]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        for p in [self.p, q]:
            self.assertEqual(board.tasks(self.db, p)[0]["state"], "通过")

    def test_pause_and_restart(self):
        self.add("暂停")

        def pause(*args):
            self.stop.set()
            raise ValueError("模拟已发送")

        with patch.object(w, "execute", side_effect=pause):
            self.run_plan()
        before = board.tasks(self.db, self.p)[0]
        self.assertEqual(before["state"], "已暂停")
        self.stop.clear()
        with (
            closing(w.connect(self.file)) as db,
            patch.object(self.stop, "wait", return_value=False),
        ):
            board.run(db, self.p, self.stop)
            self.assertEqual(board.tasks(db, self.p)[0]["uid"], before["uid"])
            self.assertIn("模拟通过", board.report(db, self.p))

    def test_conflict_and_baseline(self):
        import subprocess

        root = self.file.parent / "演示"
        root.mkdir()
        test = root / "test_demo.py"
        test.write_text(
            "import unittest\nclass T(unittest.TestCase):\n def test_x(self): assert True\n"
        )
        for args in [
            ("init", "-q"),
            ("add", "."),
            (
                "-c",
                "user.name=Tests",
                "-c",
                "user.email=t@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ),
        ]:
            subprocess.run(["git", *args], cwd=root, check=True)
        self.p = board.project(self.db, "真实测试", str(root))
        with self.assertRaisesRegex(ValueError, "重叠"):
            board.project(self.db, "冲突", str(root))
        child = root / "子项目"
        child.mkdir()
        with self.assertRaisesRegex(ValueError, "重叠"):
            board.project(self.db, "子项目", str(child))
        self.add("完成")
        data = self.file.parent / "isolated"
        data.mkdir()
        pool = data / "scratch"
        with (
            patch.object(w, "DB", self.file),
            patch.multiple(w.space, DATA=data, POOL=pool, ROOTS=(data,)),
            patch.object(w.api, "preflight"),
            patch.object(w.api, "bridge", return_value={"task_id": "fake"}),
            patch.object(
                w.api,
                "answer",
                side_effect=lambda q, *_: "result\n" + q["tag"] + " DONE",
            ),
        ):
            self.run_plan()
        uid = board.tasks(self.db, self.p)[0]["uid"]
        for part in ("shared", "codex", "antigravity", "claude"):
            self.assertTrue((pool / uid / "temp" / part).is_dir())
        report = board.report(self.db, self.p)
        self.assertIn("退出码 0", report)
        self.assertIn("已通过 1/1", report)
        self.add("继续")
        old = board.info(self.db, self.p)[2]
        (root / "extra.py").write_text("# external")
        with self.assertRaisesRegex(ValueError, "文件已变化"):
            self.run_plan()
        board.rebase(self.db, self.p, old, board.fingerprint(str(root)))
        self.assertEqual(board.tasks(self.db, self.p)[0]["state"], "待重新验证")

    def test_qt(self):
        import time
        from PySide6.QtWidgets import QApplication, QWidget
        from board_ui import Board

        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        parent.db = self.db
        a = self.add("示例")
        self.add("下游", [a])
        dialog = Board(parent, include_fixtures=True)
        alerts = patch("board_ui.QMessageBox.warning")
        warning = alerts.start()
        self.addCleanup(alerts.stop)
        dialog.show()
        app.processEvents()
        self.assertEqual(dialog.table.item(1, 4).text(), "等待依赖")
        dialog.start.click()
        deadline = time.monotonic() + 20
        while dialog.live and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.02)
        warning.assert_not_called()
        self.assertFalse(dialog.live)
        self.assertEqual(dialog.table.item(1, 4).text(), "模拟通过")
        dialog.close()
        parent.close()

    def test_unknown_receipt_manual_close(self):
        a = self.add("原派单")
        self.add("独立项")
        with patch.object(w, "execute", side_effect=TimeoutError("未知")):
            self.run_plan()
        row = board.tasks(self.db, self.p)[0]
        with self.assertRaises(ValueError):
            board.revise(self.db, self.p, a, "重复派单")
        with self.assertRaises(ValueError):
            board.resolve(self.db, self.p, a, "错误编号")
        board.resolve(self.db, self.p, a, row["uid"])
        with self.assertRaisesRegex(ValueError, "人工终止"):
            w.execute(self.db, row["uid"], self.stop)
        with patch.object(w, "execute", return_value="通过") as submit:
            self.run_plan()
        self.assertEqual(submit.call_count, 1)
        self.assertEqual(board.tasks(self.db, self.p)[0]["state"], "人工终止")
        self.assertFalse(board.finish(self.db, row, "通过"))

    def test_commit_boundary(self):
        self.add("崩溃边界")

        def crash(*args, **kwargs):
            create(*args, **kwargs)
            raise SystemExit()

        create = w.create
        with (
            patch.object(w, "create", side_effect=crash),
            self.assertRaises(SystemExit),
        ):
            self.run_plan()
        first = board.tasks(self.db, self.p)[0]
        self.assertEqual(first["state"], "执行中")
        with patch.object(w, "execute", return_value="通过"):
            self.run_plan()
        self.assertEqual(first["uid"], board.tasks(self.db, self.p)[0]["uid"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)

    def test_inflight_rebase(self):
        self.add("前置")
        self.add("在途")
        with patch.object(w, "execute", side_effect=["通过", ValueError("中断")]):
            self.run_plan()
        with self.db:
            self.db.execute(
                "UPDATE plans SET folder='example',seal='old' WHERE pid=?", (self.p,)
            )
        with patch.object(board, "fingerprint", return_value="new"):
            board.rebase(self.db, self.p, "old", "new", inflight=True)
        self.assertEqual(board.tasks(self.db, self.p)[0]["state"], "通过")
