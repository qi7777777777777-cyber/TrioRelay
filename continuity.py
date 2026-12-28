"""Bind confirmed work to a Codex thread, never to an account or a folder."""

import json
import hashlib
import time
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import task_memory

THREAD = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


def valid(value):
    return isinstance(value, str) and bool(re.fullmatch(THREAD, value))


def ensure_free(db, thread, uid=None):
    if not valid(thread):
        return
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='thread_memory'"
    ).fetchone():
        return
    old = db.execute(
        "SELECT uid FROM thread_memory WHERE thread=?", (thread,)
    ).fetchone()
    if old and old[0] != uid:
        state = db.execute(
            "SELECT status FROM jobs WHERE uid=? UNION ALL SELECT status FROM chat_plans WHERE pid=?",
            (old[0], old[0]),
        ).fetchone()
        if not state or state[0] not in {
            "通过",
            "模拟通过",
            "已完成",
            "人工终止",
            "已替换",
            "遇阻",
            "无进展",
            "测试失败",
            "达到上限",
            "重复意见",
        }:
            raise ValueError("该聊天已有未结束的任务，请先核对原任务。")


def can_resume(db, uid, multi):
    state = db.execute(
        "SELECT status FROM chat_plans WHERE pid=?"
        if multi
        else "SELECT status FROM jobs WHERE uid=?",
        (uid,),
    ).fetchone()
    if not state or state[0] not in {"已暂停", "等待超时", "需核查", "待运行"}:
        return False
    owner = "uid IN (SELECT uid FROM nodes WHERE pid=?)" if multi else "uid=?"
    return not any(
        db.execute(
            f"SELECT 1 FROM {table} WHERE {owner} AND (task IS NULL OR task='') LIMIT 1",
            (uid,),
        ).fetchone()
        for table in ("sends", "council")
    )


def snapshot(db, thread, uid, *, bind=False):
    if not valid(thread):
        return
    with db:
        if bind:
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            ensure_free(db, thread, uid)
            db.execute("""CREATE TABLE IF NOT EXISTS thread_memory(
                thread TEXT PRIMARY KEY, uid TEXT NOT NULL, summary TEXT NOT NULL)""")
        data = task_memory.handoff(db, uid)
        if not data:
            return
        summary = json.dumps(dict(data, task_id=uid), ensure_ascii=False)
        if bind:
            db.execute(
                "INSERT INTO thread_memory VALUES(?,?,?) ON CONFLICT(thread) DO UPDATE SET uid=excluded.uid,summary=excluded.summary",
                (thread, uid, summary),
            )
        else:
            db.execute(
                "UPDATE thread_memory SET summary=? WHERE thread=? AND uid=? AND summary!=?",
                (summary, thread, uid, summary),
            )


def restore(thread):
    path = Path(os.environ["LOCALAPPDATA"]) / "TrioRelay-Agents" / "team.db"
    if not valid(thread) or not path.is_file():
        return None
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("BEGIN")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='thread_memory'"
        ).fetchone():
            return None
        row = db.execute(
            "SELECT uid,summary FROM thread_memory WHERE thread=?", (thread,)
        ).fetchone()
        if not row:
            return None
        uid, saved = row
        current = task_memory.handoff(db, uid)
        if not current:
            return None
        # Prefer the live journal if the desktop closed between two GUI updates.
        current["task_id"] = uid
        return current


def record_event(event, outcome):
    """No prompts, credentials or raw thread identifiers in the receipt."""
    sid = event.get("session_id")
    if not valid(sid) or event.get("hook_event_name") not in (
        "SessionStart",
        "UserPromptSubmit",
    ):
        return
    path = Path(os.environ["LOCALAPPDATA"]) / "TrioRelay-Agents" / "team.db"
    if not path.is_file():
        return
    try:
        with (
            closing(
                sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.4)
            ) as db,
            db,
        ):
            db.execute(
                "CREATE TABLE IF NOT EXISTS hook_receipts(thread_hash TEXT,event TEXT,outcome TEXT,stamp INTEGER)"
            )
            db.execute(
                "INSERT INTO hook_receipts VALUES(?,?,?,?)",
                (
                    hashlib.sha256(sid.encode()).hexdigest(),
                    event["hook_event_name"],
                    outcome,
                    int(time.time()),
                ),
            )
            db.execute(
                "DELETE FROM hook_receipts WHERE rowid <= (SELECT max(rowid)-128 FROM hook_receipts)"
            )
    except sqlite3.Error:
        pass


def hook(event):
    if event.get("agent_id") or event.get("parent_thread_id"):
        return {}
    name = event.get("hook_event_name")
    if name == "SessionStart":
        if event.get("source") not in ("resume", "compact"):
            return {}
    elif name == "UserPromptSubmit":
        if (
            not str(event.get("prompt", ""))
            .strip()
            .lstrip("\ufeff")
            .strip()
            .startswith(
                (
                    "请继续执行中断前尚未完成的任务",
                    "继续执行中断前尚未完成的任务",
                    "请继续上次中断的任务",
                )
            )
        ):
            return {}
    else:
        return {}
    data = restore(event.get("session_id"))
    if not data or data["status"] in {
        "通过",
        "人工终止",
        "已替换",
        "已完成",
        "模拟通过",
    }:
        if data:
            record_event(event, "finished_skip")
        return {}
    context = (
        "TrioRelay 本线程的已确认任务快照，仅供核对。运行中先查状态，勿重复启动；已完成、暂停或等待审批时不得自动重派。\n"
        + json.dumps(data, ensure_ascii=False)
    )
    record_event(event, "context_prepared")
    return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": context}}
