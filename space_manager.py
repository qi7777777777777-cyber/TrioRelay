"""Storage inventory and conservative lifecycle for supervisor-owned scratch only."""

import os
import re
import time
import stat
import sqlite3
import hashlib
import subprocess
import ctypes
from pathlib import Path
from collections import Counter
from contextlib import closing

DATA = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    / "TrioRelay"
)
ROOTS = (DATA,)
POOL = DATA / "scratch"
DAY = 86400
FINAL = {
    "无进展": 14,
    "测试失败": 14,
    "待人工验收": 14,
    "通过": 7,
    "达到上限": 14,
    "遇阻": 14,
    "重复意见": 14,
}
DENY = {".git", ".venv", ".env", ".ssh", "数据", "结果", "报告", "artifacts", "results"}
LOCKED = {
    ".pt",
    ".pth",
    ".ckpt",
    ".onnx",
    ".safetensors",
    ".pem",
    ".key",
    ".kdbx",
    ".ipynb",
}


def db():
    DATA.mkdir(exist_ok=True, parents=True)
    c = sqlite3.connect(DATA / "space.db", timeout=10)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS config(name TEXT PRIMARY KEY, value INTEGER);
    CREATE TABLE IF NOT EXISTS assets(uid TEXT,kind TEXT,project TEXT,identity TEXT,
        finished REAL,state TEXT,seal TEXT,PRIMARY KEY(uid,kind));
    CREATE TABLE IF NOT EXISTS audit(stamp REAL,uid TEXT,kind TEXT,bytes INTEGER,result TEXT);
    """)
    return c


def auto_enabled():
    with closing(db()) as c:
        row = c.execute("SELECT value FROM config WHERE name='auto'").fetchone()
        return bool(row and row[0])


def set_auto(value):
    with closing(db()) as c, c:
        c.execute("INSERT OR REPLACE INTO config VALUES('auto',?)", (int(bool(value)),))


def linked(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 1024)


def real(path):
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or any(linked(x.lstat()) for x in (path, *path.parents))
    ):
        raise ValueError("路径别名或链接")
    return path


def owned(uid, kind):
    if not re.fullmatch("[a-f0-9]{32}", uid) or kind not in ("temp", "backup"):
        raise ValueError("无效登记")
    return POOL / uid / kind


def ident(p):
    st = real(p).stat()
    if not stat.S_ISDIR(st.st_mode) or not st.st_ino:
        raise ValueError("目录身份无法验证")
    return f"{st.st_dev}:{st.st_ino}:{st.st_birthtime_ns if hasattr(st, 'st_birthtime_ns') else 0}"


def register(uid, project):
    """Reserve unique empty directories. Never adopt an existing directory."""
    locations = [owned(uid, k) for k in ("temp", "backup")]
    project = str(Path(project).resolve())
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute(
            "SELECT kind,identity,project,state FROM assets WHERE uid=?", (uid,)
        ).fetchall()
        if rows:
            if len(rows) != 2 or any(
                state != "active" or project != old or ident(owned(uid, k)) != key
                for k, key, old, state in rows
            ):
                raise ValueError("临时区已变化或已结项")
        else:
            real(POOL.parent)
            POOL.mkdir(exist_ok=True)
            real(POOL)
            (POOL / uid).mkdir()
            for p in locations:
                p.mkdir()
                c.execute(
                    "INSERT INTO assets VALUES(?,?,?,?,NULL,'active',NULL)",
                    (uid, p.name, project, ident(p)),
                )
    return locations


def snapshot(p):
    """Reject links, repositories, shared files and protected outputs before deletion."""
    files = []
    folders = []

    def visit(d):
        for f in sorted(d.iterdir()):
            s = f.lstat()
            if linked(s) or f.name.lower() in DENY or f.suffix.lower() in LOCKED:
                raise ValueError("含链接、仓库或受保护文件")
            if stat.S_ISDIR(s.st_mode):
                visit(f)
            elif stat.S_ISREG(s.st_mode) and s.st_nlink == 1:
                files.append((f, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
            else:
                raise ValueError("硬链接或特殊文件")
        folders.append((d, ident(d)))

    visit(real(p))
    token = hashlib.sha256(repr((files, folders)).encode()).hexdigest()
    return token, sum(f[2] for f in files), files, folders


def finish(uid, state):
    if state not in FINAL:
        return
    with closing(db()) as c, c:
        for kind, key in c.execute(
            "SELECT kind,identity FROM assets WHERE uid=? AND state='active'", (uid,)
        ).fetchall():
            p = owned(uid, kind)
            try:
                if ident(p) != key:
                    continue
                seal, size, files, dirs = snapshot(p)
                if not files and len(dirs) == 1:
                    p.rmdir()
                    c.execute("DELETE FROM assets WHERE uid=? AND kind=?", (uid, kind))
                    continue
            except (ValueError, OSError):
                seal = None
            c.execute(
                "UPDATE assets SET state=?,finished=?,seal=? WHERE uid=? AND kind=?",
                (state, time.time(), seal, uid, kind),
            )
        try:
            (POOL / uid).rmdir()
        except OSError:
            pass


def candidates(c):
    counts = Counter()
    items = []
    active = {
        r[0]
        for r in c.execute("SELECT DISTINCT project FROM assets WHERE state='active'")
    }
    for uid, k, project, key, stamp, state, seal in c.execute(
        "SELECT * FROM assets ORDER BY finished DESC"
    ):
        p = owned(uid, k)
        ok = False
        size = 0
        reason = "任务未结项或待恢复"
        if state in FINAL:
            try:
                if ident(p) != key:
                    raise ValueError("目录身份变化")
                token, size, files, _ = snapshot(p)
                if not seal or token != seal:
                    raise ValueError("结项后内容改变，保留")
                age = (time.time() - stamp) / DAY
                if project in active:
                    raise ValueError("同项目有活动或暂停任务")
                if k == "backup" and files and state == "通过":
                    counts[project] += 1
                ok = (
                    (state == "通过" and k == "temp")
                    or age >= FINAL[state]
                    or (k == "backup" and state == "通过" and counts[project] > 3)
                )
                reason = (
                    "已通过的任务临时文件"
                    if k == "temp" and state == "通过"
                    else "已过保留期或超过三份"
                    if ok
                    else f"{state} · 保留 {FINAL[state]} 天"
                )
            except (ValueError, OSError) as e:
                reason = str(e)
        items.append(
            dict(
                path=str(p),
                size=size,
                reclaim=size if ok else 0,
                reason=reason,
                eligible=ok,
                uid=uid,
                kind=k,
                seal=seal,
                project=project,
            )
        )
    return items


def busy(paths):
    if os.name != "nt":
        return True
    out = (
        subprocess.check_output(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); Get-CimInstance Win32_Process -ErrorAction Stop | ForEach-Object {$_.CommandLine}",
            ],
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        .decode("utf-8")
        .lower()
        .replace("/", "\\")
    )
    return any(str(p).lower() in out for p in paths)


def in_use(p):
    if os.name != "nt":
        return True
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    create = api.CreateFileW
    create.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create.restype = wintypes.HANDLE
    handle = create(str(p), 0x80000000, 0, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return True
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle(handle)
    return False


def clean(items):
    """Use only fresh local DB rows. No externally supplied path is used for I/O."""
    requested = {(a["path"], a.get("seal")) for a in items if a.get("eligible")}
    done = amount = 0
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        for row in candidates(c):
            if not row["eligible"] or (row["path"], row["seal"]) not in requested:
                continue
            uid, k = row["uid"], row["kind"]
            p = owned(uid, k)
            result = "已清理"
            try:
                if busy([p.parent]):
                    raise ValueError("进程仍在使用")
                token, size, files, dirs = snapshot(p)
                if token != row["seal"]:
                    raise ValueError("内容已变化")
                if any(in_use(f[0]) for f in files):
                    raise ValueError("有文件仍被占用")
                for f, ino, length, mtime, ctime in files:
                    st = real(f).stat()
                    if (
                        st.st_ino,
                        st.st_size,
                        st.st_mtime_ns,
                        st.st_ctime_ns,
                        st.st_nlink,
                    ) != (ino, length, mtime, ctime, 1):
                        raise ValueError("文件变化")
                    f.unlink()
                for d, key in dirs:
                    if ident(d) != key:
                        raise ValueError("目录变化")
                    d.rmdir()
                try:
                    p.parent.rmdir()
                except OSError:
                    pass
                c.execute("DELETE FROM assets WHERE uid=? AND kind=?", (uid, k))
                done += 1
                amount += size
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                result = "已停止，需核查 " + str(e)[:200]
            c.execute(
                "INSERT INTO audit VALUES(?,?,?,?,?)",
                (time.time(), uid, k, row["size"], result),
            )
    return f"已清理 {done} 项，逻辑大小 {amount / 1048576:.2f} MiB，跳过 {len(requested) - done} 项。"


def complete(uid, state):
    finish(uid, state)
    if state == "通过" and auto_enabled():
        with closing(db()) as c:
            rows = [
                r for r in candidates(c) if r["uid"] == uid or r["kind"] == "backup"
            ]
        return clean(rows)
    return "保留待检查项目，未自动清理。"


def scan(cancelled=None):
    """Logical file sizes; count each physical file ID once per volume."""
    groups = Counter()
    seen = set()
    unique = errors = 0
    protected = []

    def visit(p, group, volume):
        nonlocal unique, errors
        total = 0
        try:
            with os.scandir(p) as entries:
                for entry in entries:
                    if cancelled and cancelled():
                        raise RuntimeError("已取消扫描，未清理任何文件")
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if linked(st):
                            errors += 1
                            continue
                        name = entry.name.lower()
                        if stat.S_ISDIR(st.st_mode):
                            bucket = group
                            if group == "项目及其他":
                                if name.startswith(".venv"):
                                    bucket = "虚拟环境"
                                elif name == ".git":
                                    bucket = "Git 数据"
                                elif name in (
                                    "__pycache__",
                                    ".pytest_cache",
                                    ".mypy_cache",
                                    ".ruff_cache",
                                ):
                                    bucket = "开发缓存"
                                elif name.endswith(".baseline") or name in (
                                    "backup",
                                    "backups",
                                    "backup-v1",
                                ):
                                    bucket = "备份及清单"
                                elif name == POOL.name:
                                    bucket = "托管临时区"
                            size = visit(Path(entry.path), bucket, volume)
                            total += size
                            if (
                                bucket != group
                                and bucket in ("虚拟环境", "备份及清单")
                                and not name.endswith(".baseline")
                            ):
                                protected.append(
                                    dict(
                                        path=entry.path,
                                        reason="未托管 · 保留",
                                        size=size,
                                        reclaim=0,
                                        eligible=False,
                                    )
                                )
                        elif stat.S_ISREG(st.st_mode):
                            total += st.st_size
                            groups[group] += st.st_size
                            inode = entry.inode()
                            if not inode:
                                errors += 1
                            elif (volume, inode) not in seen:
                                seen.add((volume, inode))
                                unique += st.st_size
                    except OSError:
                        errors += 1
        except OSError:
            errors += 1
        return total

    for p in ROOTS:
        try:
            visit(real(p), "项目及其他", p.stat().st_dev)
        except (ValueError, OSError):
            errors += 1
    with closing(db()) as c:
        items = candidates(c)
    return dict(
        total=sum(groups.values()),
        unique=unique,
        errors=errors,
        groups=dict(groups),
        items=items + sorted(protected, key=lambda r: -r["size"]),
    )
