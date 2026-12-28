"""Optional local collaboration ledger for verified, auto-team desktop jobs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

SCHEMA = """
create table if not exists ledger_ops(
 uid text, phase text, request text, done integer not null default 0,
 primary key(uid,phase));
"""
# Family identifiers, not claims about a provider's exact serving model.
ACTOR = {"claude": "claude", "codex": "codex-gpt-default",
         "antigravity": "antigravity-gemini-default"}


class Rejected(ValueError):
    """Process exited with an error. Reconcile before considering a manual retry."""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def original(path):
    if (not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts
            or path.resolve(strict=True) != path or not path.is_file()
            or path.stat().st_nlink != 1):
        raise ValueError("台账只允许本地普通文件，不能使用链接")
    return path


def bind(brief, folder, forbidden=()):
    doc = original(Path(brief))
    root = doc.parent.parent
    project = Path(folder).resolve(strict=True)
    if doc.parent.name != "briefs" or doc.suffix.lower() != ".md":
        raise ValueError("请选择可信协作目录 briefs 下的 Markdown 任务书")
    for other in (project, *forbidden):
        other = Path(other).resolve()
        if root.is_relative_to(other) or other.is_relative_to(root):
            raise ValueError("协作目录不可与项目、程序或任务数据重叠")
    header = "- 项目：" + chr(96) + str(project) + chr(96)
    if header not in doc.read_text("utf-8-sig").splitlines()[:10]:
        raise ValueError("任务书项目路径与派单目录不符")
    stamps = {name: digest(original(root / "scripts" / (name + ".py")))
              for name in ("accept", "precheck")}
    return dict(brief=str(doc), project=str(project), sha=digest(doc), scripts=stamps)


def validate(cfg):
    if bind(cfg["brief"], cfg["project"]) != cfg:
        raise ValueError("协作脚本或任务书已变化，已停止，请核查")
    root = Path(cfg["brief"]).parent.parent
    for name in ("验收记录.md", "失败经验.md", "scripts/.accept.lock"):
        target = root / name
        if target.is_symlink() or target.exists():
            original(target)
    return root


def run(cfg, name, *args):
    root = validate(cfg)
    try:
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(root / "scripts" / (name + ".py")), *args],
            cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"协作 {name} 调用异常，请核查原记录") from exc
    if p.returncode:
        raise Rejected(f"协作 {name} 未通过（退出码 {p.returncode}），请核查额度或登记条件")


def preflight(cfg, agent):
    if cfg:
        run(cfg, "precheck", agent)


def task_id(value):
    if not isinstance(value, str) or not re.fullmatch("task_[0-9a-f]+", value):
        raise ValueError("台账缺少有效 Bridge 回执")
    return value


def authorize_retry(db, cfg, uid, phase):
    """Only a confirmed nonzero exit with no matching row may be retried."""
    record = validate(cfg) / "验收记录.md"
    if record.exists() and f"TrioRelay-{uid}-{phase}" in original(record).read_text("utf-8-sig"):
        raise ValueError("已发现登记标识，禁止重写，请核查后直接恢复")
    with db:
        if db.execute("delete from ledger_ops where uid=? and phase=? and done=-1",
                      (uid, phase)).rowcount != 1:
            raise ValueError("未确认脚本拒绝，禁止重写，请核查")


def post(db, cfg, uid, phase, task, state, actor, note, implementer=None):
    """Commit intent first. An unknown write is reconciled only by exact readback."""
    root = validate(cfg)
    marker = f"TrioRelay-{uid}-{phase}"
    args = [task_id(task), state, "--by", actor]
    if implementer:
        args += ["--level", "标准", "--implementer", implementer, "--brief", cfg["brief"]]
    args += ["--note", f"{note} [{marker}]"]
    request = json.dumps(args, ensure_ascii=False)
    with db:
        fresh = db.execute("insert or ignore into ledger_ops(uid,phase,request) values(?,?,?)",
                           (uid, phase, request)).rowcount
    saved, done = db.execute("select request,done from ledger_ops where uid=? and phase=?",
                             (uid, phase)).fetchone()
    if saved != request:
        raise ValueError("登记内容不匹配，请核查原单")
    if done == 1:
        return False
    if fresh:
        try:
            run(cfg, "accept", *args)
        except Rejected:
            with db:
                db.execute("update ledger_ops set done=-1 where uid=? and phase=?", (uid, phase))
            raise
    record = root / "验收记录.md"
    matches = []
    if record.is_file():
        for line in original(record).read_text("utf-8-sig").splitlines():
            if marker in line:
                cols = [c.strip() for c in line.strip("|").split("|")]
                if (len(cols) == 10 and cols[1:3] == [task, state]
                        and cols[4] == actor and cols[6] == args[-1]):
                    matches.append(line)
    if len(matches) != 1:
        raise ValueError(f"外部登记回执不明确，禁止重写，请核查 {task} {marker}")
    with db:
        db.execute("update ledger_ops set done=1 where uid=? and phase=?", (uid, phase))
    return True


def receipt(db, uid, step):
    row = db.execute("select task from sends where uid=? and step=?", (uid, step)).fetchone()
    return task_id(row[0] if row else None)


def evidence(db, uid, step, passed=False):
    row = db.execute("select result from checks where uid=? and step=?", (uid, step-1)).fetchone()
    result = json.loads(row[0]) if row and row[0] else {}
    if (not isinstance(result, dict) or not isinstance(result.get("digest"), str)
            or not result["digest"] or type(result.get("count")) is not int
            or result["count"] < 1 or result.get("skipped") or result.get("reason")
            or not isinstance(result.get("failed"), list)
            or (passed and (result.get("passed") is not True or result.get("code") != 0
                            or result["failed"] or not result.get("head")))):
        raise ValueError("本机验收证据缺失或不一致，禁止登记返工或通过")
    return result


def record(db, job, step, event, outcome=None):
    cfg = job.get("ledger")
    if not cfg:
        return
    uid = job["uid"]
    plan = job["team_plan"]
    task = receipt(db, uid, 0)
    actor = ACTOR[plan["lead"]]
    impl = None
    if outcome is None and step == 0:
        phase, state, note = "start", "执行中", "已收到首轮实施回执"
        impl = ACTOR[plan["implement"]]
    else:
        if step < 1:
            raise ValueError("工作流未完成任何步骤，请核查首单及停止原因")
        if outcome in (None, "通过"):
            result = evidence(db, uid, step, passed=outcome == "通过")
        last = receipt(db, uid, step-1)
        if outcome is None:
            phase, state = f"redo-{step//3}", "返工"
            names = [n for n in result.get("failed", [])[:3]
                     if isinstance(n, str) and re.fullmatch(r"[\w.]{1,120}", n)]
            reason = ",".join(names) or "独立检查或终审未放行"
            note = (f"P1 R01；位置=项目交付；依据=冻结任务书；证据={reason} "
                    f"版本{result['digest'][:16]} 主管单{last}；改法=按该轮复核报告修复并重测")
        elif outcome == "通过":
            phase, state = "final", "验收通过"
            note = (f"独立检查{receipt(db,uid,step-2)} 主管{last} "
                    f"本机{result['count']}项全过 版本{result['digest'][:16]} "
                    f"实施{receipt(db,uid,step-3)}")
        else:
            phase, state = "final", "待交叉验收"
            note = f"工作流停止于{outcome}，请核对末单{last}和项目现状"
    if post(db, cfg, uid, phase, task, state, actor, note, impl):
        event(f"外部台账已核实 · {state} · {task}", "ledger", step)

