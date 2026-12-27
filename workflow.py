import os

for flag in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING"):
    os.environ[flag] = "false"
import json
import sqlite3
import uuid
from pathlib import Path
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
import adapter as api
import grants as gh_scope
import space_manager as space

ROOT = Path(__file__).resolve().parent
DB = space.DATA / "studio.db"
ROLES = [
    ("codex", "领航实施，按目标执行并测试。"),
    ("antigravity", "只读独立检查，给出证据和改进建议。"),
    ("claude", "只读独立验收。仅通过才写 DONE，有具体修复项写 NEXT。"),
]


def allowed(folder):
    p = Path(folder).resolve(strict=True)
    if not p.is_dir() or not Path(folder).is_absolute():
        raise ValueError("请选择本地项目目录")
    for other in (ROOT, space.DATA):
        other = other.resolve()
        if p.is_relative_to(other) or other.is_relative_to(p):
            raise ValueError("此目录与程序或任务数据重叠，已隔离")
    return str(p)


class Job(TypedDict):
    uid: str
    goal: str
    folder: str
    demo: bool
    limit: int
    step: int
    task: str
    tag: str
    reports: list[str]
    status: str


def connect(file=None):
    if file is None:
        file = DB
    file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(file, timeout=15)
    db.execute("pragma journal_mode=WAL")
    db.executescript("""
    create table if not exists jobs(uid text primary key, initial text, status text);
    create table if not exists sends(uid text,step integer,rid text,task text,primary key(uid,step));
    create table if not exists events(uid text,stamp text,detail text);
    """)
    return db


def create(db, goal, folder="", demo=True, limit=3, grants=None):
    if not goal.strip() or len(goal) > 5000 or not 1 <= limit <= 50:
        raise ValueError("目标需为 1–5000 字，轮数 1–50")
    if not demo:
        folder = allowed(folder)
        for (raw,) in db.execute(
            "select initial from jobs where status not in ('通过','达到上限','遇阻','重复意见')"
        ):
            old = json.loads(raw)
            if not old["demo"] and Path(old["folder"]) == Path(folder):
                raise ValueError("此项目已有任务，请恢复原任务")
    gh_scope.check(folder, grants, demo)
    uid = uuid.uuid4().hex
    j = Job(
        uid=uid,
        goal=goal,
        folder=folder,
        demo=demo,
        limit=limit,
        step=0,
        task="",
        tag="",
        reports=[],
        status="待运行",
    )
    j["grants"] = grants or []
    with db:
        db.execute(
            "insert into jobs values(?,?,?)",
            (uid, json.dumps(j, ensure_ascii=False), "待运行"),
        )
    return uid


def execute(db, uid, stop, notify=lambda: None):
    def event(s):
        with db:
            db.execute(
                "insert into events values(?,datetime('now','localtime'),?)", (uid, s)
            )
        notify()

    def status(s):
        with db:
            db.execute("update jobs set status=? where uid=?", (s, uid))
        notify()

    def send(j):
        api.check(stop)
        step = j["step"]
        agent, role = ROLES[step % 3]
        prior = db.execute(
            "select rid,task from sends where uid=? and step=?", (uid, step)
        ).fetchone()
        if prior:
            rid, task = prior
            if not task:
                raise ValueError("派单回执未知，禁止重发。请核对 " + rid)
        else:
            rid = str(uuid.uuid4())
            if not j["demo"]:
                folder = allowed(j["folder"])
                api.preflight(folder, agent)
                scope = "禁止再次派单，禁止访问项目之外的私人资料、凭据与其他项目。"
                if managed:
                    scope += (
                        "遵守长期清理规则。仅实施者可写入以下任务专属目录。"
                        f"可丢弃的临时文件只放 {temp}，必要回滚副本仅放 {backup}。"
                        "禁止放入成果、报告、原件、凭据、仓库和敏感资料。验收后由监督助手清理，勿自行删除这两个目录。"
                        "报告列出临时文件、备份、保留原因和已停止的测试进程；检查与验收者核对清单及成果已另存。"
                    )
                permissions = ""
                if agent == "codex" and initial.get("grants"):
                    gh_scope.check(folder, initial["grants"])
                    permissions = gh_scope.describe(initial["grants"])
                msg = api.prompt(
                    j["goal"],
                    rid,
                    role
                    + scope
                    + "历史报告仅供参考：\n"
                    + "\n".join(j["reports"][-3:]),
                    permissions,
                )
            api.check(stop)
            with db:
                db.execute("insert into sends values(?,?,?,NULL)", (uid, step, rid))
            task = (
                "demo-" + rid[:8]
                if j["demo"]
                else api.bridge(
                    "dispatch_task",
                    folder,
                    agent=agent,
                    message=msg,
                    cwd=folder,
                    request_id=rid,
                )["task_id"]
            )
            with db:
                db.execute("update sends set task=? where rid=?", (task, rid))
        event(f"第 {step // 3 + 1} 轮 · {agent} · {task}")
        return dict(task=task, tag=rid)

    def collect(j):
        api.check(stop)
        i = j["step"] % 3
        if j["demo"]:
            stop.wait(1)
            api.check(stop)
            raw = (
                [
                    "模拟实施 · 给空列表补上返回值，并增加一个边界测试。",
                    "模拟检查 · 已覆盖空列表，建议再验证单元素输入。",
                    "模拟验收通过 · 边界测试已覆盖。演示未运行实际代码或调用模型。",
                ][i]
                + "\n"
                + j["tag"]
                + (" DONE" if i == 2 else " NEXT")
            )
        else:
            raw = api.answer(
                dict(
                    tag=j["tag"],
                    task=j["task"],
                    agent=ROLES[i][0],
                    cwd=allowed(j["folder"]),
                ),
                stop,
                event,
            )
        body, flag = api.parse(raw, j["tag"])
        event(body)
        report = ROLES[i][0] + " · " + body[-2000:]
        state = "运行中"
        if flag == "BLOCKED":
            state = "遇阻"
        elif i == 2:
            if flag == "DONE":
                state = "通过"
            elif report in j["reports"]:
                state = "重复意见"
            elif j["step"] + 1 >= j["limit"] * 3:
                state = "达到上限"
        return dict(
            reports=(j["reports"] + [report])[-9:], step=j["step"] + 1, status=state
        )

    builder = StateGraph(Job)
    builder.add_node("send", send)
    builder.add_node("collect", collect)
    builder.add_edge(START, "send")
    builder.add_edge("send", "collect")
    builder.add_conditional_edges(
        "collect", lambda j: "send" if j["status"] == "运行中" else END
    )
    cp = sqlite3.connect(
        db.execute("pragma database_list").fetchone()[2],
        check_same_thread=False,
        timeout=15,
    )
    graph = builder.compile(checkpointer=SqliteSaver(cp))
    cfg = {"configurable": {"thread_id": uid}, "recursion_limit": 320}
    snap = graph.get_state(cfg)
    initial = json.loads(
        db.execute("select initial from jobs where uid=?", (uid,)).fetchone()[0]
    )
    managed = (
        not initial["demo"]
        and Path(db.execute("pragma database_list").fetchone()[2]) == DB
    )
    status("运行中")
    try:
        if managed and not (snap.values and not snap.next):
            temp, backup = space.register(uid, initial["folder"])
            event(f"登记任务临时区 {temp} · 回滚副本 {backup}")
        if snap.values and not snap.next:
            out = snap.values
        else:
            out = graph.invoke(None if snap.next else initial, cfg, durability="sync")
        if managed:
            try:
                event("空间管理 · " + space.complete(uid, out["status"]))
            except Exception as e:
                event("空间清理未完成，保留现场：" + str(e)[:160])
        status(out["status"])
        return out["status"]
    except Exception as e:
        status("已暂停" if stop.is_set() else "需核查")
        event(str(e)[:500])
        raise
    finally:
        cp.close()
