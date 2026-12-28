"""Build standalone Windows plugin archives from allowlisted code and locked dependencies."""

from pathlib import Path
import json
import hashlib
import tempfile
import os
import subprocess
import zipfile
import build_msi as base

PLUGIN_VERSION = "0.4.1-preview.3"

COMMON = {"plugin_host.py", "setup_tools.py"}
MODULES = {
    "Agents": COMMON
    | set(
        "plugin_agents.py continuity.py task_memory.py workflow.py adapter.py recovery.py team.py ledger_link.py changes.py verification.py winjob.py space_manager.py grants.py board.py project_flow.py setup_ui.py".split()
    ),
    "Accounts": COMMON
    | set(
        "plugin_accounts.py chat_rpc.py chat_search.py chat_ui.py model_picker.py account_panel.py".split()
    ),
}


def plugin(kind, target, dest):
    label = "多 Agent 协作" if kind == "Agents" else "多账号切换"
    entry = f"import sys\nfrom pathlib import Path\nsys.path.insert(0,str(Path(sys.prefix).parent/'app'))\nfrom plugin_host import main\nmain({kind!r},{PLUGIN_VERSION!r})\n"
    name = f"TrioRelay-{kind}-{PLUGIN_VERSION}-win-x64"
    manifest = dict(
        id="triorelay-" + kind.lower(),
        version=PLUGIN_VERSION,
        name=label,
        platform="windows-x64",
        launch="Start.cmd",
        mcp={
            "command": "runtime/python.exe",
            "args": ["-I", "-B", "-m", "triorelay_plugin", "--mcp"],
        },
    )
    note = (
        "在「一键配置」中核对并保存 Agent Bridge 路径。需要已登录的 Codex、Claude、Antigravity 和 Git。单任务直接修改所选干净项目，请使用可信副本。连续计划选择 JSON 模式，编辑 example.json 并将全文粘到目标框，确认后在新副本执行。每步自动组队、盲审、终审、测试和本地存档。最多 24 小时、240 次团队调用，限制新派单。"
        if kind == "Agents"
        else "只需本机 Codex 官方客户端。点击「管理账号」核对主账号，按需添加独立登录。新聊天会在可用 GPT 账号间按序切换。旧会话、附件不自动转发。仅影响插件内的请求，不替换其他应用的默认认证。无需 Agent Bridge。"
    )
    intro = f"""# TrioRelay · {label} {PLUGIN_VERSION}

完整解压后双击 Start.cmd。无需安装完整版、系统 Python 或 uv。支持 Windows x64。
{note}

## 可选 MCP 接入

{"换账号或对话压缩后，点击「复制交接指令」并粘到允许访问该项目的聊天。triorelay_agent_handoff 按编号读取原目标、约定、下一步和证据，不读取聊天全文。自动预算仅限制插件派单的历史报告，不能改变宿主已经加载的对话。" if kind == "Agents" else ""}

{"协作任务启动后，可将窗口中的任务编号复制到原聊天，让助手调用 triorelay_agent_status 查询任务状态及各步状态。只读取本机记录，不会重复派单。运行中是上一次保存的状态，不能据此判断进程仍在线。" if kind == "Agents" else ""}

双击 MCP-Config.cmd 查看当前目录对应的配置。复制到支持本地 stdio MCP 的宿主，已有其他服务器时仅合并 mcpServers 下的新条目。移动目录后重新生成。工具 open_triorelay_{kind.lower()} 打开本机界面，可带 draft 文本（最多 5000 字），由用户核对和操作。已打开时请先关闭旧窗口。工具不直接执行任务、转发凭据或返回聊天内容。宿主若不支持 MCP，仍可直接启动。

本机数据位于 %LOCALAPPDATA%\\TrioRelay-{kind}。删除解压目录不会删除项目、记录或官方账号。请勿分享本机数据目录。发布文件未签名。包内校验清单用于完整性核对，接收时请另行向分发者核对 ZIP 哈希。
"""
    files = {}
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as z:

        def put(rel, data):
            if rel in files:
                raise ValueError(rel)
            files[rel] = hashlib.sha256(data).hexdigest()
            z.writestr(name + "/" + rel, data)

        for src in sorted(target.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(target)
            if rel.parts[0] == "app" or rel.name in (
                "triorelay_start.py",
                "TrioRelay.ico",
                "SHA256SUMS.txt",
            ):
                continue
            if (
                kind == "Accounts"
                and rel.parts[:2] == ("Lib", "site-packages")
                and not rel.parts[2].lower().startswith(("pyside6", "shiboken6"))
            ):
                continue
            put("runtime/" + rel.as_posix(), src.read_bytes())
        for app in sorted(MODULES[kind]):
            put("app/" + app, (base.ROOT / app).read_bytes())
        put("runtime/Lib/site-packages/triorelay_plugin.py", entry.encode())
        put("LICENSE", (base.ROOT / "LICENSE").read_bytes())
        put("README.md", intro.encode())
        put("plugin.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode())
        put(
            "Start.cmd",
            b'@echo off\r\nsetlocal\r\ncd /d "%~dp0" || exit /b 1\r\nstart "" "%~dp0runtime\\pythonw.exe" -I -B -m triorelay_plugin\r\n',
        )
        put(
            "MCP-Config.cmd",
            b'@echo off\r\n"%~dp0runtime\\python.exe" -I -B -m triorelay_plugin --config\r\npause\r\n',
        )
        if kind == "Agents":
            example = {
                "name": "文本检索",
                "decision": "仅改列出的文件。先写测试，再实现。不要推送。",
                "steps": [
                    {
                        "title": "字符规范化",
                        "goal": "新增 normalize.py 中的 normalize(text) 做 NFKC 和 casefold，测试全角和大小写。",
                        "files": ["normalize.py", "test_normalize.py"],
                    },
                    {
                        "title": "多词检索",
                        "goal": "使用 normalize 实现 search.py 中的 matches(text,query)，测试空查询及多词全包含。",
                        "files": ["search.py", "test_search.py"],
                    },
                ],
            }
            put(
                "example.json",
                json.dumps(example, ensure_ascii=False, indent=2).encode(),
            )
        z.writestr(
            name + "/SHA256SUMS.txt",
            "".join(f"{value}  {path}\n" for path, value in files.items()),
        )
    return name


def verify(kind, archive, folder):
    with zipfile.ZipFile(archive) as z:
        z.extractall(folder)
    root = folder / archive.stem
    for row in (root / "SHA256SUMS.txt").read_text().splitlines():
        digest, rel = row.split("  ", 1)
        assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == digest
    assert {p.name for p in (root / "app").iterdir()} == MODULES[kind]
    cmd = [root / "runtime/python.exe", "-I", "-B", "-m", "triorelay_plugin"]
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP"}
    }
    env.update(
        PATH=str(Path(os.environ["SystemRoot"]) / "System32"),
        LOCALAPPDATA=str(folder / "隔离"),
        QT_QPA_PLATFORM="offscreen",
    )

    def run(mode, data=b""):
        return subprocess.run(
            [*cmd, mode],
            cwd=root,
            env=env,
            input=data,
            stdout=subprocess.PIPE,
            check=True,
            timeout=70,
        ).stdout

    assert b"GUI OK" in run("--self-test")
    config = json.loads(run("--config"))
    assert Path(next(iter(config["mcpServers"].values()))["command"]) == cmd[0]
    requests = [
        dict(jsonrpc="2.0", method=m, id=i)
        for i, m in enumerate(("initialize", "tools/list", "tools/call"))
    ]
    lines = run(
        "--mcp", b"".join(json.dumps(req).encode() + b"\n" for req in requests)
    ).splitlines()
    assert json.loads(lines[0])["result"]["serverInfo"]["version"] == PLUGIN_VERSION
    assert (
        json.loads(lines[1])["result"]["tools"][0]["name"]
        == "open_triorelay_" + kind.lower()
    )
    assert json.loads(lines[2])["error"]["code"] == -32602
    print(kind, "archive hashes, GUI and MCP PASS", flush=True)


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    for d in ("dist", "build"):
        path = base.ROOT / d
        path.mkdir(exist_ok=True)
        if path.resolve() != path or path.is_junction():
            raise ValueError(path)
    with tempfile.TemporaryDirectory(dir=base.ROOT / "build") as temp:
        root = Path(temp)
        target = root / "runtime"
        base.stage(target)
        for kind in MODULES:
            pending = root / "pending.zip"
            name = plugin(kind, target, pending)
            archive = pending.rename(root / (name + ".zip"))
            verify(kind, archive, root / "独立 验收")
            archive.rename(base.ROOT / "dist" / archive.name)


if __name__ == "__main__":
    main()
