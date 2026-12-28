"""Crash-safe state keyed by the immutable request ID."""

from contextlib import contextmanager
import ctypes
import hashlib
import os
import time

import adapter


@contextmanager
def exclusive(uid):
    if os.name != "nt":
        raise RuntimeError("当前仅支持 Windows")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    create.restype = ctypes.c_void_p
    name = "Local\\TrioRelay-" + hashlib.sha256(uid.encode()).hexdigest()
    ctypes.set_last_error(0)
    handle = create(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        # Existence, not thread ownership, is the lock. Crash closes our handle.
        if error == 183:
            raise ValueError("此任务已有执行进程，请勿重复恢复")
        yield
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def start(db, rid, project_id=None):
    now = time.time()
    expires = now + 1800
    if project_id:
        import project_flow
        expires = project_flow.reserve(db, project_id, rid, now)
    db.execute(
        "insert into receipts(rid,started,tick,expires) values(?,?,?,?)",
        (rid, now, time.monotonic(), expires),
    )


def remaining(started, tick, expires):
    now = time.time()
    elapsed = time.monotonic() - tick
    if now < started:
        return 0
    if elapsed < 0:
        # Boot-relative ticks reset after a restart. Keep the original UTC limit.
        return max(0, min(expires - now, expires - started))
    return max(0, min(expires - now, expires - started - elapsed))


def report(db, job, agent, folder, stop, event):
    rid = job["tag"]
    row = db.execute(
        "select started,tick,expires,raw,digest from receipts where rid=?", (rid,)
    ).fetchone()
    # Old databases cannot prove any waiting budget remains.
    started, tick, expires, raw, digest = row or (0, 0, 0, None, None)
    if raw is not None:
        if hashlib.sha256(raw.encode()).hexdigest() != digest:
            raise ValueError("已存报告校验失败，保留现场")
        return raw
    budget = remaining(started, tick, expires)
    if not budget:
        event("等待到期，只核对一次原任务状态")
    query = dict(
        tag=rid,
        task=job["task"],
        agent=agent,
        cwd=folder,
        remaining=budget,
        expires=expires,
    )
    raw = adapter.answer(query, stop, event)
    with db:
        db.execute(
            """insert into receipts(rid,started,tick,expires,raw,digest)
                      values(?,?,?,?,?,?) on conflict(rid) do update set
                      raw=excluded.raw,digest=excluded.digest""",
            (
                rid,
                started,
                tick,
                expires,
                raw,
                hashlib.sha256(raw.encode()).hexdigest(),
            ),
        )
    return raw
