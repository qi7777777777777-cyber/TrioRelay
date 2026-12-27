"""Per-job GitHub instructions for the implementation worker. No OS isolation."""

import json
import re
import adapter

TARGET = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*#[1-9][0-9]{0,9}"
)
BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}")


def resolve(folder, pushes="", replies=""):
    actions = {}
    for action, field in (("push", pushes), ("reply", replies)):
        for target in field.split():
            if not TARGET.fullmatch(target) or ".." in target:
                raise ValueError("请按 owner/repo#123 填写，每项以空格分隔")
            key = target.lower()
            if action in actions.setdefault(key, []) or len(actions) > 10:
                raise ValueError("授权重复或超过 10 个 PR")
            actions[key].append(action)
    if not actions:
        return []
    user = adapter.run(["gh", "api", "user", "--jq", ".login"], folder, 20)
    result = []
    for target, ops in actions.items():
        repo, number = target.split("#")
        pr = json.loads(
            adapter.run(["gh", "api", f"repos/{repo}/pulls/{number}"], folder, 25)
        )
        head, base = pr["head"], pr["base"]
        if (
            pr["state"] != "open"
            or pr["user"]["login"] != user
            or base["repo"]["full_name"].lower() != repo
            or str(pr["number"]) != number
        ):
            raise ValueError(f"{target} 不是当前账号的开放 PR")
        entry = dict(target=target, user=user, actions=ops)
        if "push" in ops:
            fork, ref = head["repo"], head["ref"]
            if (
                not fork
                or fork["owner"]["login"] != user
                or not fork["fork"]
                or not BRANCH.fullmatch(ref)
                or ref.lower()
                in {
                    base["ref"].lower(),
                    fork["default_branch"].lower(),
                    "main",
                    "master",
                    "develop",
                }
                or ".." in ref
                or "//" in ref
                or ref.endswith(("/", ".", ".lock"))
            ):
                raise ValueError(f"{target} 仅支持本人 fork 的非主分支")
            entry.update(fork=fork["full_name"], branch=ref, base=base["ref"])
        result.append(entry)
    return result


def check(folder, grants, demo=False):
    if not grants:
        return
    if demo:
        raise ValueError("模拟任务不能授权 GitHub")
    fields = [
        " ".join(g["target"] for g in grants if op in g["actions"])
        for op in ("push", "reply")
    ]
    if resolve(folder, *fields) != grants:
        raise ValueError("GitHub 账号、PR 或授权目标变动，已停止")


def describe(grants):
    lines = []
    for g in grants:
        actions = []
        if "push" in g["actions"]:
            actions.append(f"普通推送至 {g['fork']} 分支 {g['branch']}")
        if "reply" in g["actions"]:
            actions.append("发布技术回复")
        lines.append(f"{g['user']} · {g['target']} · " + "，".join(actions))
    return "\n".join(lines) or "未授权 GitHub 推送或回复"
