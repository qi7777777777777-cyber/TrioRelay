"""Read-only usage adapters. No interactive sessions or inference requests."""

import json
import os
from pathlib import Path
import subprocess


def google_report():
    """Antigravity's non-interactive quota report; only use a signed Google binary."""
    import adapter

    for folder in os.environ.get("PATH", "").split(os.pathsep):
        directory = Path(folder.strip('"'))
        if (
            not directory.is_absolute()
            or directory.drive.startswith("\\\\")
            or directory == Path.cwd()
        ):
            continue
        tool = directory / "agy.exe"
        if not tool.is_file() or tool.resolve() != tool:
            continue
        powershell = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        verify = subprocess.run(
            [
                str(powershell),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$sig=Get-AuthenticodeSignature -LiteralPath $env:TRIORELAY_USAGE_BINARY; "
                "if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Google LLC,'){exit 1}",
            ],
            env=dict(
                os.environ,
                PSModulePath=str(powershell.parent / "Modules"),
                TRIORELAY_USAGE_BINARY=str(tool),
            ),
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            capture_output=True,
        )
        if verify.returncode:
            continue
        return json.loads(adapter.run([tool, "usage", "--json"], tool.parent, 25))
    raise ValueError("未找到签名有效的 Google Antigravity CLI")


def gemini_windows(report):
    groups = report.get("command", {}).get("data", {}).get("groups", [])
    matches = [
        g for g in groups if g.get("name", "").casefold() in ("gemini models", "gemini")
    ]
    if len(matches) != 1:
        return []
    windows = []
    for bucket in matches[0].get("buckets", []):
        minutes = {"5h": 300, "weekly": 10080}.get(bucket.get("window"))
        left = bucket.get("remaining_fraction")
        if minutes and type(left) in (int, float) and 0 <= left <= 1:
            percent = round(100 * left, 1)
            if left and not percent:
                percent = left * 100
            windows.append(
                dict(
                    windowDurationMins=minutes,
                    remaining=percent,
                    resetsAt=bucket.get("reset_time"),
                )
            )
    return windows


def inspect_workers(root):
    import adapter
    import chat_rpc
    from account_panel import bridge_profile

    try:
        adapter.bridge_path()
    except (OSError, ValueError):
        raise chat_rpc.ChatError("请在「工具检测」中确认 Agent Bridge 的位置，再重试。")
    try:
        data = adapter.bridge("list_agents", str(root), timeout=45)
        agents = {a["agent"]: a for a in data["agents"]}
    except (
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        raise chat_rpc.ChatError(
            "无法读取 Bridge 状态，请在「工具检测」中重新检查连接。"
        ) from exc
    result = {
        i: bridge_profile(agents.get(key, {}))
        for i, key in [(2, "claude"), (3, "antigravity")]
    }
    if not result[3]["windows"]:
        try:
            result[3]["windows"] = gemini_windows(google_report())
        except (
            KeyError,
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            subprocess.SubprocessError,
        ):
            result[3]["windows"] = []
    return result
