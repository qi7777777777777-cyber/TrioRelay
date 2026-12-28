"""Kill a disposable worker at three durability boundaries, then resume."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

import workflow as w


def child(folder, phase):
    db = w.connect(folder / "test.db")
    uid = w.create(db, "test crash", str(folder), False)
    w.api.preflight = lambda *a: None

    def dispatch(*args, **kw):
        if phase == "intent":
            os._exit(77)
        return {"task_id": "simulated"}

    def answer(q, *args):
        assert 0 < q["remaining"] <= 1800
        (folder / "deadline").write_text(str(q["expires"]))
        if phase == "receipt":
            os._exit(77)
        return "review needed\n" + q["tag"] + " BLOCKED"

    w.api.bridge = dispatch
    w.api.answer = answer
    w.api.parse = lambda *args: os._exit(77)
    w.execute(db, uid, threading.Event())


def resume(folder, phase):
    def reject(*a, **k):
        raise AssertionError("unexpected remote action")

    def read(q, *args):
        assert q["task"] == "simulated"
        assert q["expires"] == float((folder / "deadline").read_text())
        assert 0 < q["remaining"] < 1800
        return "review needed\n" + q["tag"] + " BLOCKED"

    db = w.connect(folder / "test.db")
    try:
        uid = db.execute("select uid from jobs").fetchone()[0]
        with (
            patch.object(w.api, "bridge", reject),
            patch.object(w.api, "answer", read if phase == "receipt" else reject),
        ):
            if phase == "intent":
                try:
                    w.execute(db, uid, threading.Event())
                except ValueError as e:
                    assert "禁止重发" in str(e)
                else:
                    raise AssertionError("missing receipt should block")
            else:
                assert w.execute(db, uid, threading.Event()) == "遇阻"
            assert db.execute("select count(*) from sends").fetchone()[0] == 1
    finally:
        db.close()


if __name__ == "__main__":
    if len(sys.argv) == 3:
        child(Path(sys.argv[1]), sys.argv[2])
    elif len(sys.argv) == 1:
        for phase in ("intent", "receipt", "report"):
            with tempfile.TemporaryDirectory() as td:
                p = subprocess.run(
                    [sys.executable, "-B", __file__, td, phase], timeout=60
                )
                assert p.returncode == 77
                resume(Path(td), phase)
                print(f"Restart PASS: {phase}, 0 redispatches")
