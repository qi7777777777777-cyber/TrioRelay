"""Chat-approved serial projects. Durable facts are local, never raw transcripts."""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import threading
import time
import uuid

import board
import recovery
import workflow as w


def setup(db):
    board.setup(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS chat_plans(
      pid TEXT PRIMARY KEY,mid INTEGER UNIQUE NOT NULL, spec TEXT, branch TEXT,
      cap INTEGER, deadline REAL, approved TEXT, status TEXT);
    CREATE TABLE IF NOT EXISTS plan_calls(pid TEXT,rid TEXT PRIMARY KEY,stamp REAL);
    CREATE TABLE IF NOT EXISTS plan_versions(pid TEXT,node INTEGER,uid TEXT UNIQUE,
      commit_id TEXT,tests INTEGER, PRIMARY KEY(pid,node));
    """)


def clean(value, size):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > size
        or "\0" in value
    ):
        raise ValueError("计划字段为空或过长")
    return value.strip()


def parse(reply):
    if "```triorelay-plan" not in reply:
        return
    m = re.search(r"(?ms)^```triorelay-plan[ \t]*\r?\n(.+?)\n```\s*\Z", reply)
    if not m or reply.count("```") != 2:
        raise ValueError("请让 GPT 仅输出一份完整的连续计划")
    p = json.loads(m[1])
    if not isinstance(p, dict) or set(p) != {"name", "decision", "steps"}:
        raise ValueError("计划应包含名称、约定和步骤")
    clean(p["name"], 80)
    clean(p["decision"], 1000)
    if not isinstance(p["steps"], list) or not 2 <= len(p["steps"]) <= 36:
        raise ValueError("连续计划需要 2–36 个步骤")
    for step in p["steps"]:
        if not isinstance(step, dict) or set(step) != {"title", "goal", "files"}:
            raise ValueError("步骤应包含标题、目标和文件")
        clean(step["title"], 80)
        clean(step["goal"], 2200)
        files = step["files"]
        if not isinstance(files, list) or not 1 <= len(files) <= 12:
            raise ValueError("每步需列出 1–12 个可修改文件")
        for f in files:
            clean(f, 160)
            if (
                not re.fullmatch(r"[\w./ -]+", f)
                or PureWindowsPath(f).is_reserved()
                or any(
                    not x or x.startswith(("-", ".", " ")) or x.endswith((" ", "."))
                    for x in f.split("/")
                )
            ):
                raise ValueError("只接受项目内明确的相对文件名")
    return p


def describe(p):
    parts = [p["name"], p["decision"]]
    for i, t in enumerate(p["steps"], 1):
        parts.append(
            f"{i}. {t['title']}  ·  "
            + ("依赖上一步" if i > 1 else "起点")
            + "\n"
            + t["goal"]
            + "\n可改文件  "
            + ", ".join(t["files"])
        )
    return "\n\n".join(parts)


def git(folder, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    p = subprocess.run(
        [shutil.which("git") or "git", *args],
        cwd=folder,
        env=env,
        capture_output=True,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if p.returncode:
        raise ValueError("Git " + args[0] + " 失败，请核对仓库、签名设置和提交钩子")
    return p.stdout.decode("utf8").rstrip("\r\n")


def seal(db, pid):
    row = db.execute(
        """SELECT folder,spec,branch,cap,deadline FROM chat_plans JOIN plans USING(pid)
                      WHERE pid=?""",
        (pid,),
    ).fetchone()
    nodes = db.execute(
        "SELECT id,goal,deps,rev FROM nodes WHERE pid=? ORDER BY id", (pid,)
    ).fetchall()
    return hashlib.sha256(json.dumps([row, nodes]).encode()).hexdigest()


def check(db, pid):
    row = db.execute(
        "SELECT approved,deadline,cap FROM chat_plans WHERE pid=?", (pid,)
    ).fetchone()
    if (
        not row
        or row[0] != seal(db, pid)
        or db.execute("SELECT status FROM chat_plans WHERE pid=?", (pid,)).fetchone()[0]
        == "已替换"
    ):
        raise ValueError("计划变更，需要重新确认")
    return row[1], row[2]


def reserve(db, pid, rid, now):
    # Called inside the transaction writing the durable dispatch intent.
    deadline, cap = check(db, pid)
    if (
        now >= deadline
        or db.execute("SELECT count(*) FROM plan_calls WHERE pid=?", (pid,)).fetchone()[
            0
        ]
        >= cap
    ):
        raise ValueError("项目预算已到，暂停新派单")
    db.execute("INSERT INTO plan_calls VALUES(?,?,?)", (pid, rid, now))
    # Budget limits new dispatches. A stalled worker has a separate receipt window.
    return now + 1800


def create(db, mid, p, source, dest, cap, hours, head, previous=None, expected=None):
    base = head
    versions = []
    if previous:
        if expected != prior(db, previous, p):
            raise ValueError("原计划已变化，请重新确认")
        _, source, head, base, versions = expected
    if not (1 <= cap <= 2000 and 1 <= hours <= 168):
        raise ValueError("预算超出允许范围")
    if (
        dest.exists()
        or (not previous and git(source, "status", "--porcelain"))
        or git(source, "rev-parse", "HEAD") != head
    ):
        raise ValueError("源项目发生变化或副本已存在，请重新确认")
    pid = uuid.uuid4().hex
    branch = "trio/" + pid[:12]
    git(
        source,
        "clone",
        "--no-local",
        "--single-branch",
        "--no-tags",
        "--",
        str(source),
        str(dest),
    )
    git(dest, "remote", "remove", "origin")
    git(dest, "switch", "-c", branch, base)
    fingerprint = board.fingerprint(str(dest))
    if json.loads(fingerprint)[0] != base or git(dest, "status", "--porcelain"):
        raise ValueError("副本基线不一致，暂停")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if previous:
            if expected != prior(db, previous, p):
                raise ValueError("原计划有变化，请重新确认")
            db.execute("UPDATE chat_plans SET status='已替换' WHERE pid=?", (previous,))
        db.execute(
            "INSERT INTO plans VALUES(?,?,?,?)",
            (pid, p["name"], str(dest), fingerprint),
        )
        db.execute(
            "INSERT INTO chat_plans VALUES(?,?,?,?,?,?,?,?)",
            (
                pid,
                mid,
                json.dumps(p, ensure_ascii=False),
                branch,
                cap,
                time.time() + hours * 3600,
                "",
                "待执行",
            ),
        )
        deps = []
        for i, step in enumerate(p["steps"]):
            node = db.execute(
                "INSERT INTO nodes(pid,goal,deps,rev,state) VALUES(?,?,?,1,?)",
                (pid, step["goal"], json.dumps(deps), board.PENDING),
            ).lastrowid
            if i < len(versions):
                commit, n = versions[i]
                db.execute(
                    "INSERT INTO plan_versions VALUES(?,?,NULL,?,?)",
                    (pid, node, commit, n),
                )
                db.execute(
                    "UPDATE nodes SET state='通过',note=? WHERE id=?", (commit, node)
                )
            deps = [node]
        db.execute("UPDATE chat_plans SET approved=? WHERE pid=?", (seal(db, pid), pid))
    return pid


def context(db, pid, compact=False):
    p = json.loads(
        db.execute("SELECT spec FROM chat_plans WHERE pid=?", (pid,)).fetchone()[0]
    )
    facts = db.execute(
        "SELECT commit_id,tests FROM plan_versions WHERE pid=? ORDER BY node", (pid,)
    ).fetchall()
    if compact:
        return (
            p["decision"]
            + "\n已通过 "
            + ", ".join(f"{i + 1}:{c[:10]}({n}测)" for i, (c, n) in enumerate(facts))
        )
    return "\n".join(
        f"{i + 1}. {p['steps'][i]['title']} · {n} 项测试通过 · {c[:10]}"
        for i, (c, n) in enumerate(facts)
    )


def guard_files(folder, branch, head, files):
    if (
        git(folder, "branch", "--show-current") != branch
        or git(folder, "rev-parse", "HEAD") != head
    ):
        raise ValueError("分支或基线变化，已暂停")
    if git(folder, "diff", "--cached", "--name-only"):
        raise ValueError("暂存区已有改动，需核查")
    names = git(
        folder, "ls-files", "-z", "--modified", "--others", "--exclude-standard"
    ).split("\0")
    changed = sorted(set(names) - {""})
    if not set(changed) <= set(files):
        raise ValueError("变更超出本步授权，保留现场")
    return changed


def archive(db, pid, t, branch, folder, files, notify):
    check(db, pid)
    proof = board.evidence(db, t["uid"])
    head, digest, tests = w.verification.snapshot(folder)
    if (
        not proof.get("passed")
        or not proof.get("count")
        or digest != proof.get("digest")
    ):
        raise ValueError("验收内容变化，请核查")
    base = proof["head"]
    if base != json.loads(board.info(db, pid)[2])[0]:
        raise ValueError("验收期间原提交已变更，保留副本待核查")
    message = f"feat(项目计划): 完成第{t['id']}项并记录验收版本"
    marker = "TrioRelay-Job: " + t["uid"]
    if head == base:
        changes = guard_files(folder, branch, base, files)
        if not changes:
            raise ValueError("未产生可存档的功能变更")
        git(
            folder, "commit", "--only", "-m", message, "-m", marker, "--", *changes
        ) if all(git(folder, "ls-files", "--", f) for f in changes) else commit_new(
            folder, changes, message, marker
        )
        head = git(folder, "rev-parse", "HEAD")
    if (
        git(folder, "branch", "--show-current") != branch
        or git(folder, "rev-parse", "HEAD^") != base
        or marker not in git(folder, "log", "-1", "--format=%B").splitlines()
        or git(folder, "status", "--porcelain")
        or w.verification.snapshot(folder)[:2] != (head, digest)
    ):
        raise ValueError("提交与验收不符，请核查")
    with db:
        db.execute(
            "INSERT INTO plan_versions VALUES(?,?,?,?,?)",
            (pid, t["id"], t["uid"], head, proof["count"]),
        )
        db.execute("UPDATE nodes SET state='通过',note=? WHERE id=?", (head, t["id"]))
        db.execute(
            "UPDATE plans SET seal=? WHERE pid=?", (json.dumps([head, digest]), pid)
        )
        board.log(db, t, "验收通过 " + head)
    notify()


def commit_new(folder, changes, message, marker):
    git(folder, "add", "--intent-to-add", "--", *changes)
    git(folder, "commit", "--only", "-m", message, "-m", marker, "--", *changes)


def run(db, pid, stop, notify):
    with recovery.exclusive("plan-" + pid):
        check(db, pid)
        spec, branch = db.execute(
            "SELECT spec,branch FROM chat_plans WHERE pid=?", (pid,)
        ).fetchone()
        p = json.loads(spec)
        for i, t in enumerate(board.tasks(db, pid)):
            if t["state"] == "通过":
                if not db.execute(
                    "SELECT 1 FROM plan_versions WHERE pid=? AND node=? AND commit_id=?",
                    (pid, t["id"], t["note"]),
                ).fetchone():
                    raise ValueError("已通过步骤缺少存档记录，请核查")
                continue
            if stop.is_set():
                return "已暂停"
            deadline, cap = check(db, pid)
            folder = board.info(db, pid)[1]
            base = board.info(db, pid)[2]
            step = p["steps"][i]
            files = step["files"]
            if t["uid"] is None:
                if (
                    time.time() >= deadline
                    or db.execute(
                        "SELECT count(*) FROM plan_calls WHERE pid=?", (pid,)
                    ).fetchone()[0]
                    >= cap
                ):
                    return "预算已到"
                if board.fingerprint(folder) != base or guard_files(
                    folder, branch, json.loads(base)[0], files
                ):
                    raise ValueError("项目基线已变化，请核查")
                goal = (
                    f"仅执行第{i + 1}步：{t['goal']}\n仅可修改 "
                    + ", ".join(files)
                    + "。仅在隔离副本实施，不得跨项目。不要提交，由协调端验收后存档。不得改既有测试。\n已确认约定与已通过事实：\n"
                    + context(db, pid, True)
                )

                def attach(uid):
                    t["uid"] = uid
                    db.execute(
                        "UPDATE nodes SET uid=?,state='执行中' WHERE id=?",
                        (uid, t["id"]),
                    )

                w.create(
                    db,
                    goal,
                    folder,
                    False,
                    2,
                    verify=True,
                    auto_team=True,
                    bind=attach,
                    project_id=pid,
                )
            status = db.execute(
                "SELECT status FROM jobs WHERE uid=?", (t["uid"],)
            ).fetchone()[0]
            if status != "通过":
                guard_files(folder, branch, json.loads(base)[0], files)
                notify()
                status = w.execute(db, t["uid"], stop, notify)
                if status != "通过":
                    with db:
                        db.execute(
                            "UPDATE nodes SET state=? WHERE id=?", (status, t["id"])
                        )
                    return status
            archive(db, pid, t, branch, folder, files, notify)
        _, folder, base = board.info(db, pid)
        if (
            board.fingerprint(folder) != base
            or git(folder, "branch", "--show-current") != branch
        ):
            raise ValueError("项目与最终验收版本不符")
        return "通过"


def current(v):
    return v.db.execute(
        """SELECT pid,status FROM chat_plans p JOIN chat_messages m USING(mid)
                         WHERE m.cid=? ORDER BY mid DESC LIMIT 1""",
        (v.cid,),
    ).fetchone()


def rows(v):
    result = []
    for mid, pid, status, cap in v.db.execute(
        """SELECT mid,pid,status,cap FROM chat_plans
                       JOIN chat_messages USING(mid) WHERE cid=?""",
        (v.cid,),
    ):
        calls = v.db.execute(
            "SELECT count(*) FROM plan_calls WHERE pid=?", (pid,)
        ).fetchone()[0]
        if status == "执行中" and v.s.active != pid:
            status = "待恢复"
        detail = [
            context(v.db, pid),
            f"团队调用 {calls}/{cap}",
            "隔离副本  " + board.info(v.db, pid)[1],
        ]
        tasks = board.tasks(v.db, pid)
        for i, t in enumerate(tasks, 1):
            if t["uid"] and t["state"] != "通过":
                last = v.db.execute(
                    """SELECT detail FROM activity WHERE uid=?
                                ORDER BY rowid DESC LIMIT 1""",
                    (t["uid"],),
                ).fetchone()
                detail.append(
                    f"第 {i}/{len(tasks)} 步 · " + (last[0] if last else t["state"])
                )
        result.append((mid, status, "\n".join(filter(None, detail))))
    return result


def launch(v, pid):
    s = v.s
    if s.active:
        raise ValueError("已有任务运行")
    with v.db:
        check(v.db, pid)
        v.db.execute("UPDATE chat_plans SET status='执行中' WHERE pid=?", (pid,))
    s.active = pid
    stop = s.stop = threading.Event()
    s.controls()
    v.render()

    def worker():
        status = "需核查"
        try:
            db = w.connect()
            try:
                status = run(db, pid, stop, s.changed.emit)
            except Exception as exc:
                status = "已暂停" if stop.is_set() else "需核查 · " + str(exc)[:180]
                with db:
                    db.execute(
                        "UPDATE nodes SET state=? WHERE pid=? AND state='执行中'",
                        (status.split(" · ")[0], pid),
                    )
            with db:
                db.execute("UPDATE chat_plans SET status=? WHERE pid=?", (status, pid))
            db.close()
        finally:
            s.finished.emit(status)

    threading.Thread(target=worker, daemon=True).start()


def remaining_budget(db, pid):
    deadline, cap = check(db, pid)
    used = db.execute("SELECT count(*) FROM plan_calls WHERE pid=?", (pid,)).fetchone()[
        0
    ]
    return cap - used, deadline - time.time()


def extend(db, pid, calls, hours):
    if (
        type(calls) is not int
        or type(hours) is not int
        or not 1 <= calls <= 2000
        or not 1 <= hours <= 168
    ):
        raise ValueError("新增预算无效")
    with recovery.exclusive("plan-" + pid), db:
        db.execute("BEGIN IMMEDIATE")
        count, seconds = remaining_budget(db, pid)
        if count > 0 and seconds > 0:
            raise ValueError("预算仍有效，无需追加")
        db.execute(
            "UPDATE chat_plans SET cap=cap-?+?,deadline=? WHERE pid=?",
            (count, calls, time.time() + hours * 3600, pid),
        )
        db.execute("UPDATE chat_plans SET approved=? WHERE pid=?", (seal(db, pid), pid))
        db.execute(
            "INSERT INTO plan_log(pid,detail) VALUES(?,?)",
            (pid, f"确认新预算 {calls} 次，{hours} 小时"),
        )


def compare(db, pid, p):
    import difflib

    old = json.loads(
        db.execute("SELECT spec FROM chat_plans WHERE pid=?", (pid,)).fetchone()[0]
    )
    delta = "\n".join(
        difflib.unified_diff(
            describe(old).splitlines(),
            describe(p).splitlines(),
            "上次计划",
            "当前计划",
            lineterm="",
            n=1,
        )
    )
    verified = db.execute(
        "SELECT count(*) FROM plan_versions WHERE pid=?", (pid,)
    ).fetchone()[0]
    prefix = 0
    if old["decision"] == p["decision"]:
        for a, b in zip(old["steps"][:verified], p["steps"]):
            if a != b:
                break
            prefix += 1
    return delta, prefix


def prior(db, pid, p):
    check(db, pid)
    failed = False
    for t in board.tasks(db, pid):
        if t["uid"] and t["state"] != "通过":
            state = db.execute(
                "SELECT status FROM jobs WHERE uid=?", (t["uid"],)
            ).fetchone()[0]
            if (
                state not in board.FINAL - {"通过"}
                or db.execute(
                    """
              SELECT 1 FROM (SELECT rid FROM sends WHERE uid=? UNION SELECT rid FROM council WHERE uid=?)
              LEFT JOIN receipts USING(rid) WHERE raw IS NULL""",
                    (t["uid"], t["uid"]),
                ).fetchone()
            ):
                raise ValueError("前一计划有未完成任务，请回原单核查，避免重复执行")
            failed = True
    delta, prefix = compare(db, pid, p)
    if not delta or prefix == len(p["steps"]):
        raise ValueError("没有需要新执行的步骤。请继续原计划或新建聊天")
    folder = Path(board.info(db, pid)[1])
    if failed:
        delta = "前次失败的未提交修改只保留在旧副本，不会带入。\n" + delta
    if not failed and board.fingerprint(str(folder)) != board.info(db, pid)[2]:
        raise ValueError("上一版本有外部修改，请核查后再调整计划")
    versions = db.execute(
        "SELECT commit_id,tests FROM plan_versions WHERE pid=? ORDER BY node", (pid,)
    ).fetchall()
    head = git(folder, "rev-parse", "HEAD")
    if head != json.loads(board.info(db, pid)[2])[0] or (
        versions and versions[-1][0] != head
    ):
        raise ValueError("前次验收版本已变更")
    if (
        not prefix
        and versions
        and not failed
        and all(t["state"] == "通过" for t in board.tasks(db, pid))
    ):
        base = head
        delta = "前一计划已完成，本次作为后续计划从已验收版本继续。\n" + delta
    elif prefix:
        base = versions[prefix - 1][0]
    else:
        base = git(folder, "rev-parse", f"HEAD~{len(versions)}")
    return delta, folder, head, base, versions[:prefix]


def pending(v):
    if not v.cid or v.busy:
        return
    latest = v.db.execute(
        """SELECT mid,reply,state FROM chat_messages
                         WHERE cid=? ORDER BY mid DESC LIMIT 1""",
        (v.cid,),
    ).fetchone()
    if (
        not latest
        or latest[2] != "完成"
        or v.db.execute("SELECT 1 FROM chat_plans WHERE mid=?", (latest[0],)).fetchone()
    ):
        return
    try:
        proposal = parse(latest[1])
        if proposal:
            return latest[0], proposal
    except ValueError:
        return


def control(v):
    row = current(v)
    if not v.s.active and (draft := pending(v)):
        try:
            offer(v, *draft)
        except Exception as exc:
            v.status.setText(str(exc))
        return
    if not row:
        return
    pid = row[0]
    if v.s.active == pid:
        v.s.halt()
    elif not v.s.active:
        try:
            left, seconds = remaining_budget(v.db, pid)
            if left <= 0 or seconds <= 0:
                from PySide6.QtWidgets import QMessageBox, QInputDialog

                choice = QMessageBox.question(
                    v.s,
                    "预算已到",
                    "要为后续步骤设置新的调用次数和时长吗？选否仅核对已有回执，不新增派单。",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                    QMessageBox.Cancel,
                )
                if choice == QMessageBox.Cancel:
                    return
                if choice == QMessageBox.Yes:
                    calls, ok = QInputDialog.getInt(
                        v.s,
                        "续期",
                        "新增调用上限",
                        min(check(v.db, pid)[1], 240),
                        1,
                        2000,
                    )
                    if not ok:
                        return
                    hours, ok = QInputDialog.getInt(
                        v.s, "续期", "从现在起的小时数", 24, 1, 168
                    )
                    if not ok:
                        return
                    extend(v.db, pid, calls, hours)
            launch(v, pid)
        except ValueError as exc:
            v.status.setText(str(exc))


def offer(v, mid, p):
    from PySide6.QtWidgets import (
        QDialog,
        QDialogButtonBox,
        QFormLayout,
        QPlainTextEdit,
        QSpinBox,
    )

    s = v.s
    if s.active:
        raise ValueError("已有任务在执行，请稍后再确认")
    from PySide6.QtWidgets import QLabel

    old = current(v)
    previous = old[0] if old else None
    expected = None
    change = ""
    if previous:
        expected = prior(v.db, previous, p)
        delta, source, head, base, versions = expected
        change = f"新副本从 {base} 开始，沿用前 {len(versions)} 项，余下重新执行。旧副本保留。\n{delta}\n\n"
    else:
        if not s.folder.text():
            s.choose()
        if not s.folder.text():
            return
        source = Path(w.allowed(s.folder.text()))
        head = git(source, "rev-parse", "HEAD")
    dest = source.with_name("trio-" + uuid.uuid4().hex[:12])
    d = QDialog(s)
    d.setWindowTitle("确认连续开发计划")
    form = QFormLayout(d)
    preview = QPlainTextEdit()
    preview.setReadOnly(True)
    preview.setPlainText(
        change + f"来源  {source} @ {head}\n隔离副本  {dest}\n"
        "三方共享副本与计划，自动组队、运行本机 Python 测试，每步最多两轮，验收后本地提交，不推送。"
        "仅选择可信仓库。预算包含组队，按自然时间限制新派单，已发任务可能继续。\n\n"
        + describe(p)
    )
    form.addRow(preview)
    form.addRow(
        "本计划最多",
        QLabel(f"{len(p['steps']) * 10} 次团队调用（含每步一次返工，不含聊天）"),
    )
    cap = QSpinBox()
    cap.setRange(1, 2000)
    cap.setValue(240)
    hours = QSpinBox()
    hours.setRange(1, 168)
    hours.setValue(24)
    form.addRow("团队调用上限", cap)
    form.addRow("小时上限", hours)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("确认并连续执行")
    buttons.button(QDialogButtonBox.Cancel).setText("继续讨论")
    buttons.button(QDialogButtonBox.Cancel).setDefault(True)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    form.addRow(buttons)
    d.resize(740, 570)
    if d.exec() and not s.active and v.active():
        launch(
            v,
            create(
                v.db,
                mid,
                p,
                source,
                dest,
                cap.value(),
                hours.value(),
                head,
                previous,
                expected,
            ),
        )
