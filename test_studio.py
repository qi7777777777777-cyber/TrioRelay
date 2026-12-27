import unittest
import tempfile
import threading
import os
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import workflow as w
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
        self.assertEqual(w.execute(self.db, uid, self.stop), "通过")
        self.assertEqual(
            [c.kwargs["agent"] for c in self.bridge.call_args_list],
            ["codex", "antigravity", "claude"] * 2,
        )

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
            self.assertEqual(panel.mode.currentIndex(), 0)
            self.assertFalse(panel.resume.isEnabled())
            self.assertEqual(panel.push_targets.text(), "")
            self.assertEqual(panel.reply_targets.text(), "")
            panel.mode.setCurrentIndex(1)
            self.assertFalse(panel.project.isHidden())
            panel.close()


if __name__ == "__main__":
    unittest.main()
