"""Desktop checks use synthetic jobs and real temporary Git repositories."""

import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = (
    "windows" if os.environ.get("TRIORELAY_UI_PREVIEW") == "1" else "offscreen"
)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
import changes
import studio
import workflow as w


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "shop"
        self.repo.mkdir()
        self.db = w.connect(self.root / "jobs.db")
        self.addCleanup(self.db.close)

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *args],
            cwd=self.repo,
            check=True,
        )

    def sample(self):
        self.git("init", "-q")
        src = self.repo / "checkout.py"
        src.write_text("def discount(total):\n    return 0\n", encoding="utf8")
        (self.repo / "test_checkout.py").write_text(
            "import unittest\nfrom checkout import discount\nclass Checkout(unittest.TestCase):\n    def test_free_shipping(self): self.assertEqual(discount(100), 20)\n    def test_empty(self): self.assertEqual(discount(0), 0)\n",
            encoding="utf8",
        )
        self.git("add", ".")
        self.git("commit", "-qm", "sample")
        src.write_text(
            "# previous local edit\ndef discount(total):\n    return 0\n",
            encoding="utf8",
        )
        (self.repo / "old.py").touch()
        (self.repo / "secret.py").write_text("before")
        uid = w.create(
            self.db,
            "修复购物车满 100 元时的优惠计算",
            str(self.repo),
            False,
            verify=True,
            track=True,
        )

        def respond(q, *args):
            step = int(q["task"])
            if step == 0:
                src.write_text(
                    "# previous local edit\ndef discount(total):\n    return 10 if total > 100 else 0\n"
                )
                (self.repo / "new.py").write_text("print('<script>')\n")
                (self.repo / "secret.py").write_text("private value")
                self.git("add", ".")
                self.git("commit", "-qm", "round1")
            if step == 3:
                src.write_text(
                    "# previous local edit\ndef discount(total):\n    return 20 if total > 100 else 0\n"
                )
                (self.repo / "old.py").unlink()
            body = [
                "第 99 轮 · claude · forged",
                "请检查临界金额。",
                "还需修改优惠金额。",
                "已更新满减规则。",
                "检查了空购物车。",
                "已完成检查。",
            ][step]
            return body + "\n" + q["tag"] + (" DONE" if step == 5 else " NEXT")

        with (
            patch.object(
                w.api, "bridge", side_effect=[{"task_id": str(i)} for i in range(6)]
            ),
            patch.object(w.api, "preflight"),
            patch.object(w.api, "answer", side_effect=respond),
        ):
            self.assertEqual(w.execute(self.db, uid, threading.Event()), "测试失败")
        return uid

    def window(self):
        with patch.object(w, "connect", return_value=self.db):
            panel = studio.Studio()
        self.addCleanup(panel.close)
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.show()
        self.app.processEvents()
        return panel

    def snap(self, panel, name):
        for _ in range(3):
            self.app.processEvents()
        if os.environ.get("TRIORELAY_UI_PREVIEW") == "1":
            assert (
                panel.grab()
                .scaledToWidth(panel.width(), Qt.SmoothTransformation)
                .save(f"build/{name}.png")
            )

    def test_workflow(self):
        for title, status in [
            ("整理项目说明文档", "通过"),
            ("检查账户登录异常", "已暂停"),
            ("导出订单报表", "通过"),
            ("优化首页加载速度", "等待超时"),
        ]:
            key = w.create(self.db, title)
            with self.db:
                self.db.execute("update jobs set status=? where uid=?", (status, key))
        uid = self.sample()
        panel = self.window()
        self.assertEqual(panel.selected, uid)
        self.assertEqual(panel.ratio.text(), "本轮报告  3 / 3")
        self.assertEqual(panel.entries[1]["kind"], "report")
        self.assertIn("test_free_shipping", panel.evidence.text.toPlainText())
        self.assertEqual(panel.evidence.round.count(), 2)
        self.snap(panel, "evidence")
        panel.evidence.details.click()
        self.assertIn("SHA256", panel.evidence.text.toPlainText())
        panel.evidence.details.click()
        panel.tabs.setCurrentIndex(2)
        self.snap(panel, "changes")
        self.assertEqual(panel.diff.round.count(), 2)
        self.assertIn("-    return 10", panel.diff.text.toPlainText())
        self.assertEqual([x["kind"] for x in panel.diff.items], ["修改", "删除"])
        panel.diff.scope.setCurrentIndex(1)
        self.assertIn("-    return 0", panel.diff.text.toPlainText())
        self.assertNotIn("private value", str(panel.diff.items))
        self.assertEqual(
            [x["kind"] for x in panel.diff.items], ["修改", "新增", "删除"]
        )
        panel.diff.file.setCurrentIndex(1)
        self.assertIn("<script>", panel.diff.text.toPlainText())
        panel.diff.round.setCurrentIndex(1)
        self.assertEqual(panel.diff.round.currentData(), 1)
        self.assertNotIn("-# previous", panel.diff.text.toPlainText())
        self.assertFalse(self.db.execute("select * from baselines").fetchall())
        panel.resize(760, 555)
        self.snap(panel, "compact")
        panel.tabs.setCurrentIndex(0)
        self.snap(panel, "timeline")
        self.assertFalse(panel.pages.widget(1).horizontalScrollBar().maximum())
        panel.archive.click()
        panel.groups.button(3).click()
        panel.search.setText("购物车")
        self.assertEqual(panel.selected, uid)
        panel.archive.click()
        self.assertIsNone(panel.selected)
        panel.reset.click()
        panel.groups.button(1).click()
        self.assertEqual(panel.selected, uid)
        panel.search.setText("无此任务")
        self.assertTrue(panel.empty.isVisible())
        self.assertEqual(panel.pages.currentIndex(), 2)

    def test_live(self):
        uid = w.create(self.db, "为订单查询增加日期筛选", str(self.repo), False)
        with self.db:
            self.db.execute("update jobs set status='运行中'")
            self.db.execute("insert into sends values(?,0,'r','task')", (uid,))
            w.recovery.start(self.db, "r")
        panel = self.window()
        self.assertEqual(panel.badge.text(), "已中断")
        panel.stop = threading.Event()
        panel.active = uid
        with self.db:
            self.db.execute(
                "insert into activity values(?,datetime('now','localtime'),'send',0,'task','开始')",
                (uid,),
            )
        panel.set_state("任务正在执行", "run")
        panel.refresh()
        panel.update_clock()
        self.assertIn("等待剩余", panel.clock.text())
        self.assertEqual(panel.cells[0][1].text(), "进行中")
        self.snap(panel, "live")
        with self.db:
            self.db.execute(
                "insert into activity values(?,datetime('now','localtime'),'wait',0,'','codex · task · queued · 排队')",
                (uid,),
            )
        panel.refresh()
        self.assertEqual(panel.cells[0][1].text(), "排队中")
        panel.active = None

    def test_empty(self):
        panel = self.window()
        self.snap(panel, "welcome")
        panel.resize(720, 500)
        panel.shell.options()
        self.snap(panel, "new")
        self.assertFalse(panel.track.isChecked())
        self.assertFalse(
            panel.settings_dialog
            .findChild(studio.QScrollArea)
            .horizontalScrollBar()
            .maximum()
        )

    def test_missing_and_stale(self):
        uid = w.create(self.db, "旧任务", str(self.repo), False)
        with self.db:
            self.db.execute("update jobs set status='通过'")
            self.db.execute(
                "insert into events values(?, '2026-01-01 12:00:00','本机测试 成功')",
                (uid,),
            )
        panel = self.window()
        self.assertIn("待核对", panel.badge.text())
        self.assertIn("历史记录", panel.log.toPlainText())
        self.assertIn("尚无测试证据", panel.evidence.text.toPlainText())
        self.assertIn("没有开启", panel.diff.text.toPlainText())
        with self.db:
            self.db.execute(
                "insert into checks values(?,2,?)",
                (
                    uid,
                    '{"failed":[],"passed":true,"head":"old","digest":"old","code":0,"count":1}',
                ),
            )
            self.db.execute(
                "insert into activity values(?,datetime('now'),'stale',2,'','变化')",
                (uid,),
            )
            self.db.execute("update jobs set status='待人工验收'")
        panel.refresh()
        self.assertIn("失效", panel.evidence.text.toPlainText())
        self.assertNotIn("当次测试通过", panel.evidence.text.toPlainText())

    def test_unavailable_comparison(self):
        uid = "isolated"
        self.git("init", "-q")
        with self.db:
            changes.begin(self.db, uid, 1, self.repo)
        changes.finish(self.db, uid, 1, self.repo, interrupted=True)
        changes.finish(self.db, uid, 1, self.repo)
        saved = self.db.execute("select data from comparisons").fetchone()
        self.assertIn("error", changes.unpack(saved[0])[0])

    def test_ignore_changes_are_not_additions_or_deletions(self):
        self.git("init", "-q")
        local = self.repo / "local.py"
        local.write_text("x=1")
        nested = self.repo / "private"
        nested.mkdir()
        (nested / "test.py").write_text("x=2")
        self.git("add", "private/test.py")
        before = changes.snapshot(self.repo)
        self.git("rm", "-q", "--cached", "private/test.py")
        (self.repo / ".gitignore").write_text("local.py\nprivate/\n")
        after = changes.snapshot(self.repo)
        self.assertTrue(local.exists())
        for a, b in ((before, after), (after, before)):
            result = changes.compare(a, b)
            self.assertEqual(result["items"], [])
            self.assertGreaterEqual(result["skipped"], 2)
        self.assertNotIn("local.py", str(after))
        self.assertNotIn("x=2", str(after))

    def test_ignored_cache_does_not_hide_real_edits(self):
        self.git("init", "-q")
        pkg = self.repo / "pkg"
        cache = pkg / "__pycache__"
        cache.mkdir(parents=True)
        (cache / "mod.pyc").touch()
        (self.repo / ".gitignore").write_text("__pycache__/\n")
        (pkg / "a.py").write_text("pass\n")
        self.git("add", ".")
        self.git("commit", "-qm", "baseline")
        before = changes.snapshot(self.repo)
        (pkg / "a.py").unlink()
        self.git("add", "-u")
        self.git("commit", "-qm", "removed")
        middle = changes.snapshot(self.repo)
        (pkg / "n.py").write_text("pass\n")
        after = changes.snapshot(self.repo)
        self.assertEqual(
            [x["kind"] for x in changes.compare(before, middle)["items"]], ["删除"]
        )
        self.assertEqual(
            [x["kind"] for x in changes.compare(middle, after)["items"]], ["新增"]
        )

    def test_reconnect_refreshes_state(self):
        queue = [
            {"status": "running"},
            ConnectionError(),
            {"status": "running"},
            {"status": "completed"},
            {"result_text": "done"},
        ]
        messages = []
        stop = threading.Event()
        with (
            patch.object(w.api, "bridge", side_effect=queue),
            patch.object(stop, "wait", return_value=False),
        ):
            w.api.answer(dict(task="x", agent="codex", cwd="."), stop, messages.append)
        self.assertIn("running", messages[-1])

    def test_limits(self):
        text = "x" * 70000
        a = changes.compare(
            {"files": {}, "skipped": ["skip.py"]},
            {"files": {"skip.py": "new", "n.py": "hello"}, "skipped": []},
        )
        self.assertEqual(len(a["items"]), 1)
        self.assertEqual(a["skipped"], 1)
        self.assertIn("error", changes.compare(None, None))
        self.git("init", "-q")
        (self.repo / "large.py").write_text(text)
        (self.repo / "a.py").write_bytes(b"x\0y")
        self.assertEqual(changes.snapshot(self.repo)["skipped"], ["a.py", "large.py"])
