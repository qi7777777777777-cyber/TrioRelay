import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QMessageBox
import setup_tools as tools
from setup_ui import ToolsDialog


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "普通 用户"
        self.root.mkdir()
        self.bridge = self.root / "agent-bridge.exe"
        self.bridge.write_bytes(b"not a real program")
        env = {"LOCALAPPDATA": str(self.root), "PATH": str(self.root)}
        for target in (
            patch.object(tools.os, "environ", env),
            patch.object(Path, "home", return_value=self.root),
        ):
            target.start()
            self.addCleanup(target.stop)

    def test_find_without_trust(self):
        (self.root / "codex.cmd").touch()
        found = tools.discover()
        self.assertEqual(found["Bridge"], self.bridge)
        self.assertIn("Codex", found)
        with self.assertRaises(ValueError):
            tools.configured()
        self.assertFalse(tools.settings().exists())

    def test_desktop_without_path(self):
        import chat_rpc

        binary = self.root / "resources" / "codex.exe"
        binary.parent.mkdir()
        binary.touch()
        (self.root / "codex.cmd").touch()
        with patch.object(tools, "desktop_codex", return_value=binary):
            self.assertEqual(chat_rpc.executable(), str(binary))
            self.assertEqual(tools.discover()["Codex"], binary)
        with patch.object(tools, "desktop_codex", return_value=None):
            with self.assertRaises(chat_rpc.ChatError):
                chat_rpc.executable()

    def test_save_change(self):
        tools.save(self.bridge)
        self.assertEqual(tools.configured(), self.bridge)
        self.bridge.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            tools.configured()

    def test_legacy(self):
        os.environ["TRIORELAY_BRIDGE"] = str(self.bridge)
        self.assertEqual(tools.configured(), self.bridge)
        for bad in (
            "agent-bridge.exe",
            r"\\server\fake.exe",
            str(self.root / "codex.cmd"),
        ):
            with self.assertRaises(ValueError):
                tools.candidate(bad)

    def test_dialog(self):
        app = QApplication.instance() or QApplication([])
        panel = ToolsDialog()
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.No),
            patch.object(panel.proc, "start") as launch,
        ):
            panel.check()
            launch.assert_not_called()
        data = {
            "ok": True,
            "coordinator": {"dispatch_enabled": True},
            "agents": [
                {"agent": "codex", "available": True, "quota": {"status": "exhausted"}},
                {"agent": "antigravity", "available": True},
            ],
        }
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
            patch.object(panel.proc, "start") as launch,
            patch.object(
                panel.proc,
                "readAllStandardOutput",
                return_value=json.dumps(data).encode(),
            ),
        ):
            panel.check()
            launch.assert_called_once_with(str(self.bridge), ["call", "list_agents"])
            panel.result(0)
        self.assertEqual(tools.configured(), self.bridge)
        self.assertIn("额度已用完", panel.cells["Codex"].text())
        self.assertIn("额度未知", panel.cells["Gemini"].text())
        self.assertIn("不可用", panel.cells["Claude"].text())
        panel.close()
        app.processEvents()

    def test_invalid(self):
        for value in ({}, None, {"ok": False, "agents": []}, {"ok": True}):
            with self.assertRaises(ValueError):
                tools.explain(value)
