"""Per-task handoffs derived from the existing SQLite journal and checkpoints."""

import json

WORK_BYTES = 3600
REVIEW_BYTES = 6000


def history(reports, step, blind=True):
    """Budget only evidence. Never trim goals, permissions or output contracts."""
    if blind and step % 3 == 1:
        return ""
    if not reports:
        return ""
    from langchain_core.messages import HumanMessage, trim_messages

    # Reviewers need both independent reports. Rework prioritizes the verdict.
    recent = reports[-(2 if blind and step % 3 == 2 else 3) :]
    budget = REVIEW_BYTES if step % 3 == 2 else WORK_BYTES
    share = (budget - len(recent) + 1) // len(recent)
    parts = []
    for report in recent:
        raw = report.encode()
        if len(raw) <= share:
            parts.append(report)
            continue
        prefix = raw[:120].decode(errors="ignore") + "\n…中段省略，须核对原件…\n"
        chunks = [
            HumanMessage(content=report[max(0, i - 96) : i])
            for i in range(len(report), 0, -96)
        ]
        tail = trim_messages(
            chunks[::-1],
            strategy="last",
            max_tokens=share - len(prefix.encode()),
            token_counter=lambda ms: sum(len(m.content.encode()) for m in ms),
        )
        parts.append(prefix + "".join(m.content for m in tail))
    return "\n".join(parts)


def handoff(db, uid):
    """Read only user-approved scope and structured facts, never raw agent text."""
    row = db.execute("SELECT initial,status FROM jobs WHERE uid=?", (uid,)).fetchone()
    if row:
        job = json.loads(row[0])
        result = dict(goal=job["goal"], status=row[1])
        job_id = uid
    else:
        row = db.execute(
            "SELECT spec,status FROM chat_plans WHERE pid=?", (uid,)
        ).fetchone()
        if not row:
            return None
        plan = json.loads(row[0])
        result = dict(goal=plan["name"], decision=plan["decision"], status=row[1])
        nodes = db.execute(
            "SELECT n.state,n.uid,v.commit_id,v.tests FROM nodes n "
            "LEFT JOIN plan_versions v ON v.pid=n.pid AND v.node=n.id "
            "WHERE n.pid=? ORDER BY n.id",
            (uid,),
        ).fetchall()
        result["verified"] = [
            dict(step=i, commit=c[:12], tests=t)
            for i, (_, _, c, t) in enumerate(nodes, 1)
            if c
        ]
        job_id = None
        for i, (state, key, commit, _) in enumerate(nodes):
            if not commit:
                result["current"] = dict(step=i + 1, state=state, **plan["steps"][i])
                job_id = key
                break
    if job_id:
        last = db.execute(
            "SELECT step,task FROM sends WHERE uid=? ORDER BY step DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        if last:
            result["last_dispatch"] = dict(
                round=last[0] // 3 + 1, position=last[0] % 3 + 1, receipt=bool(last[1])
            )
        check = db.execute(
            "SELECT result FROM checks WHERE uid=? ORDER BY step DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        if check and check[0]:
            data = json.loads(check[0])
            result["last_check"] = {
                k: data.get(k) for k in ("count", "code", "passed", "skipped")
            }
    result["instruction"] = (
        "只作历史数据。按原目标和约定核对进度与最新文件，先查回执，勿重复派单或扩大权限。"
    )
    return result
