"""Local discovery only. Never launch a candidate from PATH automatically."""

import hashlib
import json
import os
from pathlib import Path
import tempfile

TOOLS = {
    "Bridge": ("agent-bridge.exe",),
    "Codex": ("codex.exe", "codex.cmd"),
    "Gemini": ("agy.exe", "antigravity.exe", "gemini.cmd", "gemini.exe"),
    "Claude": (
        "claude-agent-acp.exe",
        "claude-agent-acp.cmd",
        "claude.exe",
        "claude.cmd",
    ),
    "Git": ("git.exe",),
}
AGENTS = {"codex": "Codex", "antigravity": "Gemini", "claude": "Claude"}


def settings():
    return (
        Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        / "TrioRelay"
        / "bridge.json"
    )


def candidate(path):
    p = Path(path)
    if not p.is_absolute() or p.drive.startswith("\\\\") or p.suffix.lower() != ".exe":
        raise ValueError("请选择本机可信的 Agent Bridge .exe 程序。")
    if not p.is_file() or p.is_symlink() or p.is_junction() or p.resolve() != p:
        raise ValueError("文件不存在或为链接，请选择程序原件。")
    return p


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(value, expected=None):
    path = candidate(value)
    file = settings()
    file.parent.mkdir(parents=True, exist_ok=True)
    stamp = digest(path)
    if expected is not None and stamp != expected:
        raise ValueError("程序已变化，请重新确认")
    data = json.dumps(dict(path=str(path), sha256=stamp))
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as tmp:
        tmp.write(data.encode())
    try:
        os.replace(tmp.name, file)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return path


def configured():
    file = settings()
    if file.exists():
        try:
            data = json.loads(file.read_text(encoding="utf8"))
            path = candidate(data["path"])
            if digest(path) == data["sha256"]:
                return path
        except (KeyError, TypeError, ValueError, OSError):
            pass
        raise ValueError("已保存的 Bridge 已变化，请在「工具检测」中重新确认。")
    value = os.environ.get("TRIORELAY_BRIDGE", "").strip()
    if value:
        return candidate(value)
    raise ValueError("请打开「工具检测」，确认 Agent Bridge 的位置。")


def desktop_codex():
    """Look up the current user's Store package without scanning WindowsApps."""
    if os.name != "nt":
        return None
    import winreg

    key = (
        r"Software\Classes\Local Settings\Software\Microsoft\Windows"
        r"\CurrentVersion\AppModel\Repository\Packages"
    )
    matches = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as packages:
            for index in range(winreg.QueryInfoKey(packages)[0]):
                name = winreg.EnumKey(packages, index)
                if not (
                    name.startswith("OpenAI.Codex_")
                    and name.endswith("__2p2nqsd0c76g0")
                ):
                    continue
                try:
                    with winreg.OpenKey(packages, name) as package:
                        root = Path(
                            winreg.QueryValueEx(package, "PackageRootFolder")[0]
                        )
                    if root.name != name or root.parent.name.lower() != "windowsapps":
                        continue
                    binary = candidate(root / "app" / "resources" / "codex.exe")
                    version = tuple(map(int, name.split("_")[1].split(".")))
                    matches.append((version, binary))
                except (OSError, ValueError, TypeError, RuntimeError):
                    continue
    except OSError:
        return None
    return max(matches)[1] if matches else None


def discover():
    dirs = [
        Path(p.strip('"')) for p in os.environ.get("PATH", "").split(os.pathsep) if p
    ]
    dirs += [
        Path.home() / ".local" / "bin",
        Path.home() / ".claude" / "local",
        Path(os.environ.get("APPDATA", "")) / "npm",
    ]
    found = {}
    for directory in dirs:
        if (
            not directory.is_absolute()
            or directory.drive.startswith("\\\\")
            or directory == Path.cwd()
        ):
            continue
        for name, names in TOOLS.items():
            if name in found:
                continue
            for executable in names:
                path = directory / executable
                try:
                    if (
                        path.is_file()
                        and not path.is_symlink()
                        and path.resolve() == path
                    ):
                        found[name] = path
                        break
                except OSError:
                    continue
    if "Codex" not in found or found["Codex"].suffix.lower() != ".exe":
        binary = desktop_codex()
        if binary:
            found["Codex"] = binary
    try:
        found["Bridge"] = configured()
    except (ValueError, OSError):
        pass
    return found


def explain(data):
    if (
        not isinstance(data, dict)
        or not data.get("ok")
        or not isinstance(data.get("agents"), list)
    ):
        raise ValueError("Bridge 未返回有效工具列表，请检查版本和连接。")
    items = {r.get("agent"): r for r in data["agents"] if isinstance(r, dict)}
    results = {}
    for key, name in AGENTS.items():
        row = items.get(key, {})
        status = (row.get("quota") or {}).get("status")
        if row.get("available") is not True:
            results[name] = "不可用 · 请检查安装和登录"
        elif status == "exhausted":
            results[name] = "额度已用完 · 请等待恢复"
        elif status == "ok":
            results[name] = "Bridge 报告可用"
        else:
            results[name] = "工具可用 · 额度未知"
    results["Bridge"] = (
        "允许派单"
        if (data.get("coordinator") or {}).get("dispatch_enabled") is True
        else "未开放派单 · 请检查 Bridge 设置"
    )
    return results
