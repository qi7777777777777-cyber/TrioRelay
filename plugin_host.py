"""Shared stdio MCP entry and independent Windows UI for a packaged plugin."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import re
import sqlite3
from contextlib import closing

ROOT = Path(__file__).resolve().parent.parent
STATUS_TOOL = "triorelay_agent_status"
HANDOFF_TOOL = "triorelay_agent_handoff"
ID_PATTERN = "[0-9a-f]{32}"


def agent_status(task_id, handoff=False):
    """One consistent read without initializing the GUI or workflow engine."""
    path = Path(os.environ["LOCALAPPDATA"]) / "TrioRelay-Agents" / "team.db"
    if not path.is_file():
        return None
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("BEGIN")
        if handoff:
            from task_memory import handoff as read_handoff

            return read_handoff(db, task_id)
        row = db.execute("SELECT status FROM jobs WHERE uid=?", (task_id,)).fetchone()
        if row:
            return dict(task_id=task_id, kind="job", status=row[0])
        row = db.execute(
            "SELECT status FROM chat_plans WHERE pid=?", (task_id,)
        ).fetchone()
        if not row:
            return None
        steps = db.execute(
            "SELECT state FROM nodes WHERE pid=? ORDER BY id", (task_id,)
        )
        return dict(
            task_id=task_id, kind="plan", status=row[0], steps=[s[0] for s in steps]
        )


def status_result(args, handoff=False):
    if (
        not isinstance(args, dict)
        or set(args) != {"task_id"}
        or not isinstance(args["task_id"], str)
        or not re.fullmatch(ID_PATTERN, args["task_id"])
    ):
        message = "请提供协作窗口显示的 32 位任务编号。"
    else:
        try:
            data = agent_status(args["task_id"], handoff)
            if data:
                if handoff:
                    data["task_id"] = args["task_id"]
                return {
                    "content": [
                        {"type": "text", "text": json.dumps(data, ensure_ascii=False)}
                    ]
                }
            message = "未找到任务，请核对编号和当前 Windows 用户。"
        except (
            KeyError,
            OSError,
            sqlite3.Error,
            ValueError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            message = "暂时无法读取协作记录，请稍后重试。"
    return {"isError": True, "content": [{"type": "text", "text": message}]}


def response(req, kind, start):
    if not isinstance(req, dict) or "id" not in req:
        return
    reply = {"jsonrpc": "2.0", "id": req["id"]}
    method = req.get("method")
    params = req.get("params") or {}
    name = "open_triorelay_" + kind.lower()
    if not isinstance(params, dict):
        reply["error"] = {"code": -32602, "message": "Invalid params"}
    elif method == "initialize":
        version = params.get("protocolVersion")
        reply["result"] = {
            "protocolVersion": version
            if version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
            else "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "TrioRelay-" + kind, "version": VERSION},
        }
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        label = "多账号聊天" if kind == "Accounts" else "多 Agent 协作"
        reply["result"] = {
            "tools": [
                {
                    "name": name,
                    "description": "打开本机"
                    + label
                    + "窗口，可预填一段草稿。用户在窗口确认后才发送，不返回聊天记录或凭据。",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"draft": {"type": "string", "maxLength": 5000}},
                        "additionalProperties": False,
                    },
                }
            ]
        }
        if kind == "Agents":
            import continuity

            reply["result"]["tools"][0]["inputSchema"]["properties"]["thread_id"] = {
                "type": "string",
                "pattern": "^" + continuity.THREAD + "$",
                "description": "传入本次 Codex 会话的 CODEX_THREAD_ID，确认后自动关联交接。不要猜测。",
            }
            reply["result"]["tools"].append(
                {
                    "name": STATUS_TOOL,
                    "description": "按协作窗口的任务编号读取已保存状态和各步状态，不派单。运行中不代表进程仍在线。",
                    "annotations": {"readOnlyHint": True, "openWorldHint": False},
                    "inputSchema": {
                        "type": "object",
                        "required": ["task_id"],
                        "properties": {
                            "task_id": {
                                "type": "string",
                                "pattern": "^" + ID_PATTERN + "$",
                            }
                        },
                        "additionalProperties": False,
                    },
                }
            )
            tools = reply["result"]["tools"]
            tools.append(
                dict(
                    tools[-1],
                    name="triorelay_resume_thread",
                    description="切号或中断后按当前 CODEX_THREAD_ID 获取原任务摘要，仅查询，不启动任务。",
                    inputSchema={
                        "type": "object",
                        "required": ["thread_id"],
                        "additionalProperties": False,
                        "properties": {
                            "thread_id": {
                                "type": "string",
                                "pattern": "^" + continuity.THREAD + "$",
                            }
                        },
                    },
                )
            )
            tools.append(
                dict(
                    tools[1],
                    name=HANDOFF_TOOL,
                    description=(
                        "换账号、长对话压缩或继续任务时，按用户指定的编号读取本机交接摘要。"
                        "包含目标、约定、当前步骤和验证记录。仅在用户允许向当前聊天共享该任务时使用。"
                        "不要重发全文，不授予执行权限。"
                    ),
                )
            )
    elif method == "tools/call":
        args = params.get("arguments", {})
        if kind == "Agents":
            import continuity
        if kind == "Agents" and params.get("name") == "triorelay_resume_thread":
            if (
                not isinstance(args, dict)
                or set(args) != {"thread_id"}
                or not continuity.valid(args["thread_id"])
            ):
                reply["error"] = {"code": -32602, "message": "Invalid thread"}
            else:
                try:
                    result = continuity.restore(args["thread_id"])
                    reply["result"] = {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(result, ensure_ascii=False)
                                if result
                                else "此会话无关联任务，不要猜测或重派。",
                            }
                        ]
                    }
                except Exception:
                    reply["result"] = {
                        "isError": True,
                        "content": [
                            {"type": "text", "text": "交接读取失败，请核对原任务。"}
                        ],
                    }
        elif kind == "Agents" and params.get("name") in (STATUS_TOOL, HANDOFF_TOOL):
            reply["result"] = status_result(args, params["name"] == HANDOFF_TOOL)
        elif (
            params.get("name") != name
            or not isinstance(args, dict)
            or set(args) - ({"draft", "thread_id"} if kind == "Agents" else {"draft"})
            or ("thread_id" in args and not continuity.valid(args["thread_id"]))
            or not isinstance(args.get("draft", ""), str)
            or len(args.get("draft", "")) > 5000
        ):
            reply["error"] = {"code": -32602, "message": "Invalid tool or draft"}
        else:
            try:
                message = (
                    start(args.get("draft", ""), args["thread_id"])
                    if "thread_id" in args
                    else start(args.get("draft", ""))
                )
                reply["result"] = {"content": [{"type": "text", "text": message}]}
            except Exception:
                reply["result"] = {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": "启动失败，请检查插件目录和权限。"}
                    ],
                }
    else:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    return reply


def start_window(draft, thread_id=None):
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "triorelay_plugin", "--draft"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=ROOT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    with proc.stdin:
        proc.stdin.write(
            json.dumps([thread_id, draft] if thread_id else draft).encode()
        )
    return (
        "已请求打开本机窗口。已有实例时请切回原窗口，草稿不会覆盖现有内容。未自动发送。"
    )


def main(kind, version):
    global VERSION
    VERSION = version
    if kind == "Agents" and sys.argv[1:] == ["--hook"]:
        import continuity

        event = {}
        try:
            event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
            print(json.dumps(continuity.hook(event)))
        except Exception as exc:
            if isinstance(event, dict):
                continuity.record_event(event, "error_" + type(exc).__name__)
            print("TrioRelay hook: " + type(exc).__name__, file=sys.stderr)
            raise SystemExit(1)
        return
    if sys.argv[1:] == ["--mcp"]:
        for raw in sys.stdin.buffer:
            try:
                result = response(json.loads(raw), kind, start_window)
            except (ValueError, RecursionError):
                result = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
            if result:
                print(json.dumps(result), flush=True)
        return
    if sys.argv[1:] == ["--config"]:
        config = {
            "mcpServers": {
                "triorelay-" + kind.lower(): {
                    "command": sys.executable,
                    "args": ["-I", "-B", "-m", "triorelay_plugin", "--mcp"],
                }
            }
        }
        print(json.dumps(config, ensure_ascii=True, indent=2))
        return
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication([])
    app.setStyleSheet("""
    QWidget {font: 10pt "Microsoft YaHei UI";color:#1b2942;}
    QWidget#plugin {background:#f6f8fc;}
    QLineEdit,QListWidget,QPlainTextEdit,QTextEdit,QComboBox {background:white;border:1px solid #dae2ef;border-radius:8px;padding:7px;}
    QPushButton {padding:7px 12px;background:white;border:1px solid #d3ddeb;border-radius:7px;}
    QPushButton:hover {background:#edf4ff;}
    QPushButton:disabled {color:#8792a5;}
    QPushButton#primary,QPushButton#send {background:#2463ce;color:white;}
    """)
    if kind == "Accounts":
        from plugin_accounts import Window
    else:
        from plugin_agents import Window
    probe = sys.argv[1:] == ["--self-test"]
    with tempfile.TemporaryDirectory() as tmp:
        root = (
            Path(tmp)
            if probe
            else Path(os.environ["LOCALAPPDATA"]) / ("TrioRelay-" + kind)
        )
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / "plugin.lock"))
        if not lock.tryLock(100):
            QMessageBox.information(None, "TrioRelay", "此插件已在运行，请切回原窗口。")
            return
        try:
            window = Window(root)
            window.setObjectName("plugin")
            window.show()
            if probe:
                app.processEvents()
                if kind == "Accounts":
                    from account_panel import Accounts

                    dialog = Accounts(window.live)
                    dialog.refresh()
                    assert not dialog.cards[2] and not dialog.cards[3]
                    assert not window.live.flow
                    dialog.close()
                else:
                    assert window.history.count() == 0
                window.close()
                app.processEvents()
                print(kind, "GUI OK")
                return
            if sys.argv[1:] == ["--draft"]:
                text = json.loads(sys.stdin.buffer.read(64000))
                if kind == "Agents" and isinstance(text, list) and len(text) == 2:
                    import continuity

                    if not continuity.valid(text[0]):
                        raise ValueError("invalid thread")
                    window.origin_thread, text = text
                if not isinstance(text, str) or len(text) > 5000:
                    raise ValueError("invalid draft")
                (window.live.input if kind == "Accounts" else window.goal).setPlainText(
                    text
                )
            window.startup()
            app.exec()
        finally:
            lock.unlock()
