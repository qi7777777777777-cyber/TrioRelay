"""Opt-in local comparisons of source files, independent of the Git index."""

import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zlib

SOURCE = set(
    ".py .js .jsx .ts .tsx .vue .css .html .go .java .kt .cs .cpp .cc .c .h .hpp .rs .swift .rb .php .sql .md .svelte .dart .lua".split()
)
PRIVATE = re.compile(
    r"secret|credential|passwd|password|token|private[._-]?key|api[._-]?key|\.env|settings|config|id_rsa",
    re.I,
)
LIMIT = 1024 * 1024
SCHEMA = """
create table if not exists baselines(uid text, turn integer, data blob, primary key(uid,turn));
create table if not exists comparisons(uid text, turn integer, data blob, primary key(uid,turn));
"""


def pack(value):
    return zlib.compress(json.dumps(value, ensure_ascii=False).encode())


def unpack(data):
    return json.loads(zlib.decompress(data))


def path_key(rel):
    return hashlib.sha256(rel.casefold().encode()).hexdigest()


def snapshot(folder):
    root = Path(folder).resolve(strict=True)
    git = shutil.which("git.exe")
    if not git or not os.path.isabs(git) or not (root / ".git").exists():
        raise ValueError("需要 Git 根目录")

    def listing(*flags):
        return subprocess.check_output(
            [
                git,
                "-c",
                "core.fsmonitor=false",
                "ls-files",
                "-z",
                "--others",
                "--exclude-standard",
                *flags,
            ],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    raw = listing("--cached")
    # Store only path fingerprints, never contents/names of ignored files.
    # Git --directory can collapse an otherwise empty parent containing just
    # caches. Only individual ignored files prove a change in visibility.
    ignored = listing("--ignored")
    if len(raw) + len(ignored) > 8 * 1024 * 1024:
        raise ValueError("文件清单过大")
    hidden = [
        path_key(x.decode("utf8"))
        for x in ignored.split(b"\0")
        if x and Path(x.decode("utf8")).suffix.lower() in SOURCE
    ]
    if len(hidden) > 20000:
        raise ValueError("忽略清单过大")
    private = 0
    files = {}
    skipped = set()
    left = LIMIT
    for name in sorted(set(raw.split(b"\0")) - {b""}):
        rel = name.decode("utf8")
        part = Path(rel)
        if (
            part.is_absolute()
            or part.drive
            or ".." in part.parts
            or part.suffix.lower() not in SOURCE
        ):
            continue
        if PRIVATE.search(rel) or any(p.startswith(".") for p in part.parts):
            private += 1
            continue
        path = root / part
        try:
            if path.resolve() != path or path.is_symlink() or path.is_junction():
                skipped.add(rel)
                continue
            if not path.exists():
                continue
            size = path.stat().st_size
            if (
                not path.is_file()
                or path.stat().st_nlink != 1
                or size > min(left, 65536)
                or len(files) >= 1000
            ):
                skipped.add(rel)
                continue
            with path.open("rb") as stream:
                data = stream.read(65537)
            if len(data) != size or b"\0" in data or data.count(b"\n") > 2000:
                skipped.add(rel)
                continue
            files[rel] = data.decode("utf8")
            left -= size
        except (UnicodeError, OSError, RuntimeError):
            skipped.add(rel)
    return {
        "files": files,
        "skipped": sorted(skipped),
        "hidden": hidden,
        "private": private,
    }


def compare(before, after):
    if before is None or after is None:
        return {"error": "缺少快照，无法比较。请检查 Git、目录或中断记录。"}
    old, new = before["files"], after["files"]
    skipped = set(before["skipped"]) | set(after["skipped"])
    hidden = set(before.get("hidden", [])) | set(after.get("hidden", []))
    for name in old.keys() ^ new.keys():
        if path_key(name) in hidden:
            skipped.add(name)
    items = []
    left = 256 * 1024
    for name in sorted((old.keys() | new.keys()) - skipped):
        if old.get(name) == new.get(name):
            continue
        if len(items) >= 100 or left <= 0:
            skipped.add(name)
            continue
        lines = list(
            difflib.unified_diff(
                old.get(name, "").splitlines(True),
                new.get(name, "").splitlines(True),
                n=3,
                lineterm="",
            )
        )[2:]
        plus = sum(s.startswith("+") for s in lines)
        minus = sum(s.startswith("-") for s in lines)
        body = "\n".join(s.rstrip("\n") for s in lines)
        if not body:
            body = "空文件"
        encoded = body.encode()
        items.append(
            dict(
                name=name,
                kind="新增"
                if name not in old
                else "删除"
                if name not in new
                else "修改",
                plus=plus,
                minus=minus,
                body=encoded[:left].decode(errors="ignore"),
                cut=len(encoded) > left,
            )
        )
        left -= len(encoded)
    return {
        "items": items,
        "skipped": len(skipped),
        "private": bool(before.get("private") or after.get("private")),
    }


def capture(folder):
    try:
        return snapshot(folder)
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
        return None


def begin(db, uid, turn, folder):
    data = pack(capture(folder))
    db.execute("insert or ignore into baselines values(?,?,?)", (uid, turn, data))


def finish(db, uid, turn, folder, interrupted=False):
    if db.execute(
        "select 1 from comparisons where uid=? and turn=?", (uid, turn)
    ).fetchone():
        return

    def baseline(n):
        row = db.execute(
            "select data from baselines where uid=? and turn=?", (uid, n)
        ).fetchone()
        try:
            return unpack(row[0]) if row else None
        except (ValueError, TypeError, zlib.error):
            return None

    after = None if interrupted else capture(folder)
    current = compare(baseline(turn), after)
    total = compare(baseline(1), after) if turn != 1 else current
    with db:
        db.execute(
            "insert or ignore into comparisons values(?,?,?)",
            (uid, turn, pack([current, total])),
        )
        if turn != 1:
            db.execute("delete from baselines where uid=? and turn=?", (uid, turn))
