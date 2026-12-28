"""Real Windows processes, only temporary projects and synthetic data."""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import recovery
import verification
import winjob


class Isolation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "repo"
        self.project.mkdir()
        self.output = self.root / "result"

    def prepare(self, body):
        source = self.project / "test_sample.py"
        source.write_text(
            "import unittest,os\nfrom pathlib import Path\nclass Tests(unittest.TestCase):\n    def test_action(self):\n"
            + "".join("        " + line + "\n" for line in body.splitlines()),
            encoding="utf8",
        )
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=T",
                "-c",
                "user.email=t@example.org",
                "commit",
                "-qm",
                "sample",
            ],
        ):
            subprocess.run(["git", *args], cwd=self.project, check=True)
        return verification.snapshot(self.project)[2]

    def test_copy_only(self):
        pinned = self.prepare("""self.assertFalse(Path('.git').exists())
self.assertFalse(Path('ignored').exists())
self.assertNotIn('TRIO_TEST_PRIVATE',os.environ)
self.assertEqual(Path('untracked').read_text(),'ok')
Path('write').write_text('local')
print('z'*2000000)""")
        (self.project / ".gitignore").write_text("ignored")
        (self.project / "ignored").touch()
        (self.project / "untracked").write_text("ok")
        key = "TRIO_TEST_PRIVATE"
        old = os.environ.get(key)
        try:
            os.environ[key] = "private"
            result = verification.verify(self.project, pinned)
        finally:
            if old is None:
                del os.environ[key]
            else:
                os.environ[key] = old
        self.assertTrue(result["passed"], result)
        self.assertFalse((self.project / "write").exists())

    def test_source_drift(self):
        # Controlled external edit in this fixture, outside the copy.
        pinned = self.prepare(f"Path({str(self.project / 'new')!r}).touch()")
        result = verification.verify(self.project, pinned)
        self.assertFalse(result["passed"])
        self.assertIn("变化", result["reason"])

    def test_attach_failure(self):
        with (
            patch.object(winjob, "attach", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            winjob.run("open('ran','w').close()", self.project, self.output, 5)
        self.assertFalse((self.project / "ran").exists())

    def test_tree(self):
        script = """import subprocess, sys, time
from pathlib import Path
child=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(45)'])
Path(sys.argv[1]).write_text(str(child.pid))
time.sleep(45)
"""
        for mode in ("timeout", "pause", "normal"):
            with self.subTest(mode=mode):
                stop = threading.Event()
                if mode == "pause":
                    timer = threading.Timer(1.5, stop.set)
                    timer.start()
                    self.addCleanup(timer.cancel)
                if mode == "normal":
                    self.assertEqual(
                        winjob.run(
                            script.rstrip().rsplit("\n", 1)[0],
                            self.project,
                            self.output,
                            5,
                        ),
                        0,
                    )
                else:
                    with self.assertRaises(
                        TimeoutError if mode == "timeout" else InterruptedError
                    ):
                        winjob.run(script, self.project, self.output, 2.5, stop)
                pid = int(self.output.read_text())
                self.output.unlink()
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.restype = ctypes.c_void_p
                h = kernel.OpenProcess(0x100000, False, pid)
                if h:
                    try:
                        self.assertEqual(
                            kernel.WaitForSingleObject(ctypes.c_void_p(h), 2000), 0
                        )
                    finally:
                        kernel.CloseHandle(ctypes.c_void_p(h))
                else:
                    self.assertEqual(ctypes.get_last_error(), 87)

    def test_double_resume(self):
        with recovery.exclusive(str(self.root)):
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    "import recovery,sys\ntry:\n with recovery.exclusive(sys.argv[1]):sys.exit(1)\nexcept ValueError:sys.exit(0)",
                    str(self.root),
                ],
                cwd=Path(__file__).parent,
                timeout=15,
            )
            self.assertEqual(p.returncode, 0)

    def test_clock(self):
        with patch.object(recovery, "time") as clock:
            clock.time.return_value = 1500
            clock.monotonic.return_value = 710
            self.assertEqual(recovery.remaining(1000, 10, 2800), 1100)
            clock.monotonic.return_value = 2
            self.assertEqual(recovery.remaining(1000, 10, 2800), 1300)
            clock.time.return_value = 2801
            self.assertEqual(recovery.remaining(1000, 10, 2800), 0)
            clock.time.return_value = 900
            self.assertEqual(recovery.remaining(1000, 10, 2800), 0)
