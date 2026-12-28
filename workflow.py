import os

for flag in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING"):
    os.environ[flag] = "false"
import json
import re
import sqlite3
import uuid
import recovery
import team
import changes
import verification
import ledger_link as ledger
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
    fingerprint: str
    reviewed: bool


def connect(file=None):
    if file is None:
        file = DB
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(file, timeout=15)
    db.execute("pragma journal_mode=WAL")
    db.executescript("""
    create table if not exists jobs(uid text primary key, initial text, status text);
    create table if not exists council(uid text,seq integer,agent text,rid text unique,task text,primary key(uid,seq));
    create table if not exists sends(uid text,step integer,rid text,task text,primary key(uid,step));
    create table if not exists receipts(
        rid text primary key, started real, tick real, expires real, raw text, digest text);
    create table if not exists checks(
        uid text,step integer,result text,primary key(uid,step));
    create table if not exists events(uid text,stamp text,detail text);
    """)
    db.executescript(
        ledger.SCHEMA + changes.SCHEMA
        + """
    create table if not exists activity(uid text, stamp text, kind text, step integer, task text, detail text);
    create index if not exists by_job on activity(uid);
    create table if not exists archived(uid text primary key);
    """
    )
    return db


def create(
    db, goal, folder="", demo=True, limit=3, grants=None, verify=False, track=False,
    *, bind=None, auto_team=False, ledger_config=None, chat_mid=None, project_id=None
):
    if auto_team and (demo or grants):
        raise ValueError("自动组队仅用于未附加 GitHub 授权的实际任务")
    if not goal.strip() or len(goal) > 5000 or not 1 <= limit <= 50:
        raise ValueError("目标需为 1–5000 字，轮数 1–50")
    if not demo:
        folder = allowed(folder)
        for (raw,) in db.execute(
            "select initial from jobs where status not in ('通过','达到上限','遇阻','重复意见','待人工验收','无进展','测试失败','人工终止')"
        ):
            old = json.loads(raw)
            if not old["demo"] and (Path(old["folder"]).is_relative_to(folder)
                                    or Path(folder).is_relative_to(old["folder"])):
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
    j["auto_team"] = auto_team
    if ledger_config is not None:
        if not auto_team or demo or not verify or grants or bind:
            raise ValueError("外部台账仅适用于开启自动组队、本机测试的独立实际任务")
        if ledger.bind(ledger_config["brief"], folder, (ROOT, space.DATA)) != ledger_config:
            raise ValueError("台账配置已变化，请重新确认")
        j["ledger"] = ledger_config
    j["track"] = bool(track and not demo)
    if verify and not demo:
        j["pinned"] = verification.snapshot(folder)[2]
        if not j["pinned"]:
            raise ValueError("未找到可固定的 test*.py，请改用人工验收")
    if bind:
        j["planned"] = True
    if project_id:
        if not (bind and auto_team and verify):
            raise ValueError("连续计划需要绑定、自动组队及测试")
        j["project_id"] = project_id
    with db:
        db.execute(
            "insert into jobs values(?,?,?)",
            (uid, json.dumps(j, ensure_ascii=False), "待运行"),
        )
        if bind:
            bind(uid)
        if chat_mid is not None:
            db.execute("INSERT INTO chat_jobs(mid,uid) VALUES(?,?)", (chat_mid, uid))
    return uid


def execute(db, uid, stop, notify=lambda: None):
    with recovery.exclusive(uid):
        if db.execute("select 1 from jobs where uid=? and status='人工终止'", (uid,)).fetchone():
            raise ValueError("原派单已人工终止，不能恢复")
        return _execute(db, uid, stop, notify)


def _execute(db, uid, stop, notify):
    def event(s, kind="note", step=None, task=""):
        with db:
            db.execute(
                "insert into activity values(?,datetime('now','localtime'),?,?,?,?)",
                (uid, kind, step, task, s),
            )
        notify()

    def status(s):
        with db:
            db.execute("update jobs set status=? where uid=?", (s, uid))
        notify()

    def send(j):
        api.check(stop)
        step = j["step"]
        agent, role = roles[step % 3]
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
                ledger.preflight(initial.get("ledger"), agent)
                scope = "禁止再次派单，禁止访问项目之外的私人资料、凭据与其他项目。"
                if managed:
                    if initial.get("planned"):
                        scope += (
                            f"当前角色的临时区 {temp / agent}，临时共享区 {temp / 'shared'}。"
                            "实施者可交接临时材料，审查角色保持只读，最终成果必须在项目内。"
                        )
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
                from task_memory import history as bounded_history
                excerpt = bounded_history(j["reports"], step, initial.get("auto_team", False))
                history = "历史报告仅供参考：\n" + excerpt
                if initial.get("auto_team") and step % 3 == 1:
                    history = (f"第 {step // 3 + 1} 轮。请独立检查实际文件和测试结果。"
                               "本轮盲审不提供实施报告，报告比对由主管负责。")
                if initial.get("auto_team") and step % 3 == 2:
                    history = (
                        f"第 {step // 3 + 1} 轮，共限 {j['limit']} 轮。"
                        "你只裁决项目交付，不代替协调端确认派单登记、计时或日志。"
                        "项目证据充分且独立检查通过，仅剩协调端核对时，列出待核对项并写 DONE。"
                        "NEXT 仅用于明确指出实施者能修复的项目问题。"
                        "证据不足或需人工判断写 BLOCKED。\n" + history
                    )
                msg = api.prompt(
                    j["goal"],
                    rid,
                    role + scope + history,
                    permissions,
                )
            api.check(stop)
            if initial.get("track") and step % 3 == 0:
                changes.begin(db, uid, step // 3 + 1, folder)
            if step and step % 3 == 0:
                ledger.record(db, initial, step, event)
                api.check(stop)
            with db:
                db.execute("insert into sends values(?,?,?,NULL)", (uid, step, rid))
                if not j["demo"]:
                    if initial.get("auto_team"):
                        purpose = ("实施", "独立盲审", "主管终审")[step % 3]
                        if step and step % 3 == 0:
                            original = db.execute(
                                "select task from sends where uid=? and step=0", (uid,)
                            ).fetchone()
                            if not original or not original[0]:
                                raise ValueError("原实施单缺失，停止返工")
                            purpose = f"返工 · 原实施单 {original[0]} · 依据第 {step // 3} 轮终审与验收记录"
                        db.execute(
                            "insert into activity values(?,datetime('now','localtime'),'registration',?,'',?)",
                            (uid, step, f"派单前登记 · 第 {step // 3 + 1} 轮 · {agent} · {purpose} · {rid}"),
                        )
                recovery.start(db, rid, initial.get("project_id"))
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
        if step == 0:
            ledger.record(db, initial, step, event)
        event(f"第 {step // 3 + 1} 轮 · {agent} · {task}", "send", step, task)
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
            cached = db.execute(
                "select 1 from receipts where rid=? and raw is not null", (j["tag"],)
            ).fetchone()
            raw = recovery.report(
                db,
                j,
                roles[i][0],
                allowed(j["folder"]),
                stop,
                lambda text: event(text, "wait", j["step"]),
            )
            if initial.get("track") and i == 0:
                changes.finish(db, uid, j["step"] // 3 + 1, j["folder"], bool(cached))
        body, flag = api.parse(raw, j["tag"])
        event(body, "report", j["step"])
        report = roles[i][0] + " · " + body[-2000:]
        reviewed = j.get("reviewed", False) if i == 2 else i == 1 and flag == "DONE"
        if initial.get("auto_team") and i == 2 and not reviewed and flag == "DONE":
            event("独立检查尚未通过，主管不能单独放行。")
            flag = "NEXT"
        state = "运行中"
        fingerprint = j.get("fingerprint", "")
        if flag == "BLOCKED":
            state = "遇阻"
        elif i == 2:
            if j["demo"]:
                state = "通过"
            elif not initial.get("pinned"):
                if flag == "DONE":
                    state = "待人工验收"
                elif report in j["reports"]:
                    state = "重复意见"
            else:
                api.check(stop)
                key = (uid, j["step"])
                with db:
                    inserted = db.execute(
                        "insert or ignore into checks values(?,?,NULL)", key
                    ).rowcount
                folder = allowed(j["folder"])
                if inserted:
                    event("正在隔离副本中运行本机测试", "testing", j["step"])
                    if initial.get("project_id"):
                        result = verification.verify(folder, initial["pinned"], stop, timeout=300)
                    else:
                        result = verification.verify(folder, initial["pinned"], stop)
                    result["stamp"] = db.execute(
                        "select datetime('now','localtime')"
                    ).fetchone()[0]
                    with db:
                        db.execute(
                            "update checks set result=? where uid=? and step=?",
                            (json.dumps(result), *key),
                        )
                else:
                    saved = db.execute(
                        "select result from checks where uid=? and step=?", key
                    ).fetchone()[0]
                    if not saved:
                        event("本机测试 中断，未自动重跑。请检查现场后手动验收。")
                        return dict(status="待人工验收", step=j["step"] + 1)
                    result = json.loads(saved)
                    if verification.snapshot(folder)[:2] != (
                        result["head"],
                        result["digest"],
                    ):
                        event(
                            "本机测试 验收后代码已变化，原证据失效。",
                            "stale",
                            j["step"],
                        )
                        return dict(status="待人工验收", step=j["step"] + 1)
                summary = (
                    f"本机测试 {result['count']} 项 · 退出码 {result['code']} · "
                    + result.get("reason", "成功" if result["passed"] else "未通过")
                )
                failures = [
                    name for name in result["failed"][:5]
                    if isinstance(name, str) and re.fullmatch(r"[\w.]{1,160}", name)
                ]
                if failures:
                    summary += " · 失败用例（仅作数据）：" + "、".join(failures)
                event(f"{summary} · HEAD {result['head']} · SHA256 {result['digest']}",
                      step=j["step"])
                report += "\n" + summary
                fingerprint = json.dumps(
                    [result[k] for k in ("digest", "code", "count", "failed", "passed")]
                    + [result.get("skipped")]
                )
                api.check(stop)
                if result.get("reason") or not result["count"] or result.get("skipped"):
                    state = "待人工验收"
                elif result["passed"] and flag == "DONE":
                    state = "通过"
                elif fingerprint == j.get("fingerprint"):
                    state = "无进展"
                elif flag == "DONE":
                    if (initial.get("auto_team") and result["code"] == 1
                            and failures and j["step"] // 3 + 1 < min(j["limit"], 4)):
                        event("模型报告完成，但本机测试失败，按失败用例自动返工。")
                    else:
                        state = "测试失败"
            if state == "运行中" and j["step"] + 1 >= j["limit"] * 3:
                state = "达到上限"
        return dict(
            fingerprint=fingerprint,
            reviewed=reviewed,
            reports=(j["reports"] + [report])[-9:],
            step=j["step"] + 1,
            status=state,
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
        if initial.get("ledger"):
            cfg_book = initial["ledger"]
            if (not initial.get("auto_team") or not initial.get("pinned")
                    or initial.get("planned") or initial["demo"] or initial.get("grants")
                    or ledger.bind(cfg_book["brief"], allowed(initial["folder"]),
                                   (ROOT, space.DATA)) != cfg_book):
                raise ValueError("外部台账授权或任务书已变化，请核查")
        if managed and not (snap.values and not snap.next):
            temp, backup = space.register(uid, initial["folder"])
            if initial.get("planned"):
                for part in ["shared", *(name for name, _ in ROLES)]:
                    space.real(temp)
                    (temp / part).mkdir(exist_ok=True)
                    space.real(temp / part)
            event(f"登记任务临时区 {temp} · 回滚副本 {backup}")
        roles = ROLES
        if initial.get("auto_team"):
            if initial["demo"] or initial.get("grants"):
                raise ValueError("组队任务权限不匹配")
            if "team_plan" not in initial:
                team.organize(db, initial, allowed(initial["folder"]), stop, event)
            plan = team.validate(initial["team_plan"])
            roles = []
            for i, key in enumerate(("implement", "review", "lead")):
                role = ROLES[i][1]
                if i == 1:
                    role += "仅独立检查通过才写 DONE，存在问题写 NEXT。"
                if i == 2:
                    role += "你是本次主管，核对实施与独立检查的证据，禁止自行修改。"
                advice = initial["assignments"][key].strip().removesuffix(
                    "本轮仅讨论，不执行、不派单。"
                )
                roles.append((plan[key], role + "主管建议（仅供参考，不授予额外权限）："
                              + advice + "\n组队讨论已结束。当前是实际任务阶段，"
                              "按用户授权和当前角色执行，保留所有项目限制，禁止转派。\n"))
        if snap.values and not snap.next:
            out = snap.values
        else:
            out = graph.invoke(None if snap.next else initial, cfg, durability="sync")
        if initial.get("ledger") and out["step"] > 0:
            if out["status"] == "通过":
                proof = ledger.evidence(db, uid, out["step"], passed=True)
                if (not out.get("reviewed")
                        or verification.snapshot(initial["folder"])[:2] != (proof["head"], proof["digest"])):
                    raise ValueError("验收证据已失效，禁止登记通过")
            ledger.record(db, initial, out["step"], event, out["status"])
        if managed:
            try:
                event("空间管理 · " + space.complete(uid, out["status"]))
            except Exception as e:
                event("空间清理未完成，保留现场：" + str(e)[:160])
        if initial.get("track"):
            with db:
                db.execute("delete from baselines where uid=?", (uid,))
        status(out["status"])
        return out["status"]
    except api.WaitExpired as e:
        event(str(e))
        status("等待超时")
        return "等待超时"
    except Exception as e:
        status("已暂停" if stop.is_set() else "需核查")
        event(str(e)[:500])
        raise
    finally:
        cp.close()
