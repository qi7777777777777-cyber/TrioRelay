"""Shared stdio MCP entry and independent Windows UI for a packaged plugin."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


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
    elif method == "tools/call":
        args = params.get("arguments", {})
        if (
            params.get("name") != name
            or not isinstance(args, dict)
            or set(args) - {"draft"}
            or not isinstance(args.get("draft", ""), str)
            or len(args.get("draft", "")) > 5000
        ):
            reply["error"] = {"code": -32602, "message": "Invalid tool or draft"}
        else:
            try:
                message = start(args.get("draft", ""))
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


def start_window(draft):
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "triorelay_plugin", "--draft"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=ROOT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    with proc.stdin:
        proc.stdin.write(json.dumps(draft).encode())
    return (
        "已请求打开本机窗口。已有实例时请切回原窗口，草稿不会覆盖现有内容。未自动发送。"
    )


def main(kind, version):
    global VERSION
    VERSION = version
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
                if not isinstance(text, str) or len(text) > 5000:
                    raise ValueError("invalid draft")
                (window.live.input if kind == "Accounts" else window.goal).setPlainText(
                    text
                )
            window.startup()
            app.exec()
        finally:
            lock.unlock()
