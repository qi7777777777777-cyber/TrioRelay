"""Terminate only the isolated test child after the send receipt is stored."""

import sys
import os
import tempfile
import subprocess
import threading
from pathlib import Path
import workflow as w

if len(sys.argv) == 2:
    folder = Path(sys.argv[1])
    db = w.connect(folder / "test.db")
    uid = w.create(db, "test crash", str(folder), False)
    w.api.preflight = lambda *a: None
    w.api.bridge = lambda *a, **kw: {"task_id": "simulated"}
    w.api.answer = lambda *a: os._exit(77)
    w.execute(db, uid, threading.Event())
else:
    with tempfile.TemporaryDirectory() as td:
        p = subprocess.run([sys.executable, "-B", __file__, td], timeout=60)
        assert p.returncode == 77
        db = w.connect(Path(td) / "test.db")
        uid = db.execute("select uid from jobs").fetchone()[0]

        def reject(*a, **k):
            raise AssertionError("unexpected dispatch")

        w.api.run = w.api.bridge = reject

        def read(q, *args):
            assert q["task"] == "simulated"
            return "review needed\n" + q["tag"] + " BLOCKED"

        w.api.answer = read
        assert w.execute(db, uid, threading.Event()) == "遇阻"
        assert db.execute("select count(*) from sends").fetchone()[0] == 1
        db.close()
        print("Process restart PASS: 1 receipt, 0 redispatches")
