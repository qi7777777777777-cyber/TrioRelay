"""Project scheduler. A plan and its workflow jobs share one atomic SQLite commit."""

from pathlib import Path
import json
import uuid
import recovery
import workflow as w

PENDING = "等待依赖"
RESUME = {"执行中", "已暂停", "需核查", "等待超时"}
FINAL = {
    "通过",
    "模拟通过",
    "遇阻",
    "无进展",
    "测试失败",
    "达到上限",
    "重复意见",
    "待人工验收",
}


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS plans(
      pid TEXT PRIMARY KEY, name TEXT NOT NULL, folder TEXT NOT NULL, seal TEXT);
    CREATE TABLE IF NOT EXISTS nodes(
      id INTEGER PRIMARY KEY, pid TEXT, goal TEXT, deps TEXT, rev INTEGER,
      state TEXT, uid TEXT UNIQUE, note TEXT DEFAULT '');
    CREATE INDEX IF NOT EXISTS planned ON nodes(pid,id);
    CREATE TABLE IF NOT EXISTS plan_log(
      pid TEXT, node INTEGER, rev INTEGER, uid TEXT, detail TEXT,
      stamp TEXT DEFAULT CURRENT_TIMESTAMP);
    """)


def manual_projects(db, *, recent=False):
    query="SELECT pid,name,folder FROM plans WHERE 1"
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='chat_plans'").fetchone():
        query+=" AND pid NOT IN (SELECT pid FROM chat_plans)"
    if recent:
        query+=" AND folder<>'' ORDER BY rowid DESC LIMIT 4"
    else:
        query+=" ORDER BY rowid"
    return db.execute(query)


def manual(db, pid):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='chat_plans'").fetchone() and db.execute(
            "SELECT 1 FROM chat_plans WHERE pid=?", (pid,)).fetchone():
        raise ValueError("连续计划请在原聊天中管理")


def project(db, name, folder=""):
    if not name.strip() or len(name) > 80:
        raise ValueError("请输入 1–80 字项目名")
    pid = uuid.uuid4().hex
    folder = w.allowed(folder) if folder else ""
    with db:
        db.execute("BEGIN IMMEDIATE")
        for (other,) in db.execute("SELECT folder FROM plans WHERE folder<>''"):
            if folder and (
                Path(folder).is_relative_to(other) or Path(other).is_relative_to(folder)
            ):
                raise ValueError("目录与现有项目重叠，请使用原项目")
        db.execute("INSERT INTO plans VALUES(?,?,?,NULL)", (pid, name.strip(), folder))
    return pid


def info(db, pid):
    row = db.execute(
        "SELECT name,folder,seal FROM plans WHERE pid=?", (pid,)
    ).fetchone()
    if not row:
        raise ValueError("未找到项目")
    return row


def tasks(db, pid):
    cursor = db.execute("SELECT * FROM nodes WHERE pid=? ORDER BY id", (pid,))
    return [dict(zip([c[0] for c in cursor.description], row)) for row in cursor]


def validate(goal):
    if not goal.strip() or len(goal) > 5000:
        raise ValueError("任务目标应为 1–5000 字")


def add(db, pid, goal, deps=()):
    manual(db, pid)
    validate(goal)
    with recovery.exclusive("plan-" + pid), db:
        db.execute("BEGIN IMMEDIATE")
        info(db, pid)
        # Edges only point to earlier tasks, preventing cycles by construction.
        if not set(deps) <= {t["id"] for t in tasks(db, pid)}:
            raise ValueError("只能依赖本项目已有任务")
        return db.execute(
            "INSERT INTO nodes(pid,goal,deps,rev,state) VALUES(?,?,?,1,?)",
            (pid, goal.strip(), json.dumps(sorted(set(deps))), PENDING),
        ).lastrowid


def log(db, t, text):
    db.execute(
        "INSERT INTO plan_log(pid,node,rev,uid,detail) VALUES(?,?,?,?,?)",
        (t["pid"], t["id"], t["rev"], t["uid"], text),
    )


def revise(db, pid, node, goal):
    manual(db, pid)
    validate(goal)
    with recovery.exclusive("plan-" + pid), db:
        db.execute("BEGIN IMMEDIATE")
        rows = tasks(db, pid)
        if node not in {t["id"] for t in rows}:
            raise ValueError("请先选择本项目的任务")
        changed = {node}
        for t in rows:
            if t["id"] == node or changed.intersection(json.loads(t["deps"])):
                if t["state"] in RESUME:
                    raise ValueError("先核查并结束原派单，避免重复执行")
                changed.add(t["id"])
                log(db, t, "旧版失效 · " + t["goal"])
                db.execute(
                    """UPDATE nodes SET goal=?, rev=rev+1, state=?, uid=NULL, note=''
                             WHERE id=? AND pid=?""",
                    (goal if node == t["id"] else t["goal"], PENDING, t["id"], pid),
                )


def finish(db, t, state, note="", seal=None):
    with db:
        accepted = db.execute(
            """UPDATE nodes SET state=?,note=? WHERE pid=? AND id=? AND rev=?
               AND uid=? AND state='执行中'""",
            (state, note, t["pid"], t["id"], t["rev"], t["uid"]),
        ).rowcount
        log(db, t, ("" if accepted else "忽略迟到结果 · ") + state)
        if accepted and seal:
            db.execute("UPDATE plans SET seal=? WHERE pid=?", (seal, t["pid"]))
    return bool(accepted)


def fingerprint(folder):
    return (
        json.dumps(w.verification.snapshot(w.allowed(folder))[:2]) if folder else None
    )


def run(db, pid, stop):
    manual(db, pid)
    with recovery.exclusive("plan-" + pid):
        while not stop.is_set():
            _, folder, seal = info(db, pid)
            rows = tasks(db, pid)
            passed = {r["id"] for r in rows if r["state"] == "通过"}
            t = next((r for r in rows if r["state"] in RESUME), None)
            if not t:
                t = next(
                    (
                        r
                        for r in rows
                        if r["state"] == PENDING
                        and set(json.loads(r["deps"])) <= passed
                    ),
                    None,
                )
            if not t:
                return
            before = fingerprint(folder)
            if seal and seal != before:
                raise ValueError("项目文件已变化，请核查差异并重新确认基线")
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not t["uid"]:

                    def attach(uid):
                        t["uid"] = uid
                        db.execute(
                            "UPDATE nodes SET uid=?,state='执行中',note='' WHERE id=?",
                            (uid, t["id"]),
                        )
                        db.execute("UPDATE plans SET seal=? WHERE pid=?", (before, pid))

                    w.create(
                        db,
                        t["goal"],
                        folder,
                        not folder,
                        limit=3,
                        verify=bool(folder),
                        bind=attach,
                    )
                else:
                    db.execute(
                        "UPDATE nodes SET state='执行中',note='' WHERE id=?", (t["id"],)
                    )
            try:
                state = w.execute(db, t["uid"], stop)
                after = fingerprint(folder)
                if state == "通过" and folder:
                    result = evidence(db, t["uid"])
                    if not result.get("passed") or after != json.dumps(
                        [result.get("head"), result.get("digest")]
                    ):
                        state = "待人工验收"
            except Exception as exc:
                finish(db, t, "已暂停" if stop.is_set() else "需核查", str(exc)[:300])
                return
            if not finish(db, t, state, seal=after) or state not in FINAL:
                return


def evidence(db, uid):
    row = db.execute(
        "SELECT result FROM checks WHERE uid=? ORDER BY step DESC LIMIT 1", (uid,)
    ).fetchone()
    return json.loads(row[0]) if row and row[0] else {}


def report(db, pid):
    name, folder, seal = info(db, pid)
    rows = tasks(db, pid)
    done = sum(t["state"] == "通过" for t in rows)
    out = [
        name,
        folder or "模拟项目 · 未调用模型或运行项目测试",
        f"已通过 {done}/{len(rows)} 项 · 以下为各轮验收时记录",
    ]
    for t in rows:
        state = t["state"]
        if not folder and state == "通过":
            state = "模拟通过"
        out.append(f"\n#{t['id']}  第 {t['rev']} 版  {state}  {t['goal']}")
        if t["note"]:
            out.append(t["note"])
        if t["uid"]:
            out.append("任务编号 " + t["uid"])
            sent = db.execute(
                "SELECT step,rid,task FROM sends WHERE uid=? ORDER BY step DESC LIMIT 1",
                (t["uid"],),
            ).fetchone()
            if sent:
                step, rid, external = sent
                out.append(
                    f"最近派单 · {w.ROLES[step % 3][0]} · {external or '回执待核查 ' + rid}"
                )
            r = evidence(db, t["uid"])
            if r:
                out += [
                    f"unittest discover · {r['count']} 项 · 退出码 {r['code']}",
                    f"HEAD {r['head']} · SHA256 {r['digest']}",
                    str(r.get("reason") or r.get("failed") or "无失败项"),
                ]
            elif folder:
                out.append("没有可用的测试证据")
    return "\n".join(out)


def rebase(db, pid, old, new, inflight=False):
    manual(db, pid)
    with recovery.exclusive("plan-" + pid), db:
        db.execute("BEGIN IMMEDIATE")
        _, folder, seal = info(db, pid)
        if old != seal or not folder or new != fingerprint(folder):
            raise ValueError("文件再次变化，请重新检查")
        rows = tasks(db, pid)
        active = any(t["state"] in RESUME for t in rows)
        if active != inflight:
            raise ValueError("在途状态变化，先核查原派单")
        db.execute("UPDATE plans SET seal=? WHERE pid=?", (new, pid))
        for t in rows:
            log(db, t, ("确认在途改动 " if active else "用户核对基线 ") + new)
            if not active and t["state"] == "通过":
                db.execute("UPDATE nodes SET state='待重新验证' WHERE id=?", (t["id"],))


def resolve(db, pid, node, uid):
    manual(db, pid)
    """Only after the operator independently confirms the remote worker stopped."""
    with recovery.exclusive("plan-" + pid), recovery.exclusive(uid), db:
        db.execute("BEGIN IMMEDIATE")
        t = next((r for r in tasks(db, pid) if r["id"] == node), None)
        if not t or t["uid"] != uid or t["state"] not in RESUME:
            raise ValueError("请选中已停下、待核查的原任务")
        db.execute("UPDATE jobs SET status='人工终止' WHERE uid=?", (uid,))
        db.execute(
            "UPDATE nodes SET state='人工终止',note='未通过，已人工核销' WHERE uid=?",
            (uid,),
        )
        log(db, t, "人工确认外部任务已结束，禁止继续原派单")
