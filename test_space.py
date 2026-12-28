import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
import space_manager as sm
import workflow as w


class SpaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "app" / "data"
        self.data.parent.mkdir()
        self.project = self.root / "work"
        self.project.mkdir()
        self.uid = "a" * 32
        for m in (
            patch.multiple(
                sm, DATA=self.data, POOL=self.root / "pool", ROOTS=(self.project,)
            ),
            patch.object(sm, "busy", return_value=False),
        ):
            m.start()
            self.addCleanup(m.stop)
        sm.set_auto(True)

    def rows(self):
        with closing(sm.db()) as c:
            return sm.candidates(c)

    def test_task(self):
        with (
            patch.object(w, "DB", self.data / "studio.db"),
            closing(w.connect(self.data / "studio.db")) as d,
            patch.object(w.api, "preflight"),
        ):
            uid = w.create(d, "example", str(self.project), False)

            def bridge(method, folder, **kw):
                self.assertIn(str(sm.owned(uid, "temp")), kw["message"])
                if kw["agent"] == "codex":
                    (sm.owned(uid, "temp") / "throwaway").write_text("x")
                return dict(task_id="test")

            with (
                patch.object(w.api, "bridge", side_effect=bridge),
                patch.object(
                    w.api,
                    "answer",
                    side_effect=lambda q, *_: "ok\n" + q["tag"] + " DONE",
                ),
            ):
                self.assertEqual(w.execute(d, uid, threading.Event()), "待人工验收")
            self.assertTrue((sm.owned(uid, "temp") / "throwaway").exists())

    def test_approval(self):
        p, b = sm.register(self.uid, self.project)
        (p / "junk").write_bytes(b"123")
        (b / "save").write_bytes(b"456")
        sm.set_auto(False)
        sm.complete(self.uid, "通过")
        rows = self.rows()
        self.assertEqual(sum(r["reclaim"] for r in rows), 3)
        sm.clean(rows)
        self.assertFalse(p.exists())
        self.assertTrue(b.exists())
        self.assertFalse(sm.auto_enabled())

    def test_changed_and_fake(self):
        p, _ = sm.register(self.uid, self.project)
        (p / "x").touch()
        sm.finish(self.uid, "通过")
        rows = self.rows()
        (p / "x").write_bytes(b"new")
        sm.clean(rows + [dict(eligible=True, path=str(self.project), seal=None)])
        self.assertTrue(self.project.exists())
        self.assertTrue((p / "x").exists())

    def test_expiry(self):
        for i in range(4):
            uid = f"{i:032x}"
            _, b = sm.register(uid, self.project)
            (b / "save").touch()
            with patch.object(sm.time, "time", return_value=100 + i):
                sm.finish(uid, "通过")
        with patch.object(sm.time, "time", return_value=104):
            valid = [r["uid"] for r in self.rows() if r["eligible"]]
            self.assertEqual(valid, ["0" * 32])
        self.assertEqual(sum(r["eligible"] for r in self.rows()), 4)

    def test_hold(self):
        p, b = sm.register(self.uid, self.project)
        (p / "x").touch()
        (b / "y").touch()
        sm.complete(self.uid, "已暂停")
        self.assertFalse(any(r["eligible"] for r in self.rows()))
        self.assertEqual(sm.register(self.uid, self.project), [p, b])
        sm.complete(self.uid, "达到上限")
        self.assertFalse(any(r["eligible"] for r in self.rows()))
        with patch.object(sm.time, "time", return_value=sm.time.time() + 15 * sm.DAY):
            self.assertTrue(all(r["eligible"] for r in self.rows()))

    def test_links(self):
        p, b = sm.register(self.uid, self.project)
        a = self.project / "original"
        a.write_bytes(b"123")
        (p / "alias").hardlink_to(a)
        (self.project / "alias").hardlink_to(a)
        (b / ".git").mkdir()
        sm.complete(self.uid, "通过")
        self.assertTrue((p / "alias").exists())
        result = sm.scan()
        self.assertEqual((result["total"], result["unique"]), (6, 3))
        self.assertFalse(any(r["eligible"] for r in result["items"]))

    def test_occupied(self):
        p, _ = sm.register(self.uid, self.project)
        (p / "x").touch()
        sm.finish(self.uid, "通过")
        with patch.object(sm, "busy", return_value=True):
            sm.clean(self.rows())
        self.assertTrue(p.exists())
        if os.name == "nt":
            with (p / "x").open("rb"):
                sm.clean(self.rows())
            self.assertTrue(p.exists())
        sm.clean(self.rows())
        self.assertFalse(p.exists())

    def test_never_adopt(self):
        with self.assertRaises(ValueError):
            sm.register("../", self.project)
        target = sm.POOL / self.uid
        target.mkdir(parents=True)
        with self.assertRaises(FileExistsError):
            sm.register(self.uid, self.project)
        self.assertTrue(target.exists())

    def test_live_scratch(self):
        import uuid

        uid = uuid.uuid4().hex
        p, b = sm.register(uid, self.project)
        (p / "temporary.txt").write_text("scratch")
        (b / "old.txt").write_text("previous")
        output = self.project / "result.txt"
        output.write_text("deliver")
        with patch.object(sm, "busy", real_busy):
            sm.complete(uid, "通过")
        self.assertFalse(p.exists())
        self.assertTrue((b / "old.txt").exists())
        self.assertEqual(output.read_text(), "deliver")

    def test_ui(self):
        import space_ui as ui
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        d = ui.SpaceDialog()
        d._initial_scan_started = True
        with patch.object(
            sm, "scan", side_effect=lambda cancel: self.fake_scan(cancel)
        ):
            d.start_scan()
            d.rescan_btn.click()
            for i in range(100):
                app.processEvents()
                if not d._is_running():
                    break
                sm.time.sleep(0.01)
            self.assertFalse(d._is_running())
            self.assertEqual(d.status_pill.text(), "已取消")
        d.start_scan()
        for i in range(100):
            app.processEvents()
            if not d._is_running():
                break
            sm.time.sleep(0.01)
        self.assertFalse(d._is_running())
        self.assertEqual(d.status_pill.text(), "已就绪")
        d.close()

    def fake_scan(self, cancel):
        for i in range(60):
            if cancel():
                raise RuntimeError("已取消扫描")
            sm.time.sleep(0.01)
        return {}


real_busy = sm.busy
