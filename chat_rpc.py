"""One isolated app-server process per operation. Never read credential files."""

from collections import deque
from hashlib import sha256
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
from urllib.parse import urlparse
import uuid


class ChatError(Exception):
    pass


class QuotaError(ChatError):
    pass


class AuthorizationError(ChatError):
    pass


def check_service_error(error):
    """Classify known failures without exposing raw server messages."""
    if not isinstance(error, dict):
        return
    message = str(error.get("message", "")).casefold()
    if error.get("code") == 401 or any(key in message for key in (
        "unauthorized", "token expired", "invalid_grant", "invalid refresh token"
    )):
        raise AuthorizationError("官方授权未通过，请在订阅账号中核对登录")
    if (error.get("codexErrorInfo") == "usageLimitExceeded" or
            error.get("code") in ("usage_limit_reached", "usage_limit_exceeded") or
            "you've hit your usage limit" in message or "usage limit reached" in message):
        raise QuotaError("当前账号额度已用尽，原消息不会自动重发")
    if any(key in message for key in (
        "network", "timeout", "timed out", "dns", "connection refused",
        "stream disconnected", "error sending request", "failed to connect"
    )):
        raise ChatError("网络连接失败，请检查网络后重试。TrioRelay 未重新派单。")


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS chats(cid TEXT PRIMARY KEY,slot INTEGER,owner TEXT,
        remote TEXT,title TEXT);
    CREATE TABLE IF NOT EXISTS chat_messages(mid INTEGER PRIMARY KEY,cid TEXT,
        prompt TEXT,model TEXT,images INTEGER,reply TEXT DEFAULT '',state TEXT);
    CREATE INDEX IF NOT EXISTS by_chat ON chat_messages(cid,mid);
    CREATE TABLE IF NOT EXISTS chat_jobs(mid INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL);
    CREATE TABLE IF NOT EXISTS chat_names(slot INTEGER PRIMARY KEY,alias TEXT);
    CREATE TABLE IF NOT EXISTS chat_resume(
        id INTEGER PRIMARY KEY CHECK(id=1), slot INTEGER, binary TEXT, digest TEXT, owner TEXT);
    CREATE TABLE IF NOT EXISTS chat_accounts(
        slot INTEGER PRIMARY KEY, binary TEXT, digest TEXT, owner TEXT);
    INSERT OR IGNORE INTO chat_accounts SELECT slot,binary,digest,owner FROM chat_resume;
    CREATE TABLE IF NOT EXISTS chat_settings(name TEXT PRIMARY KEY, value INTEGER);
    INSERT OR IGNORE INTO chat_settings VALUES('auto_switch',1);
    UPDATE chat_messages SET state='中断' WHERE state='生成中';
    """)


def history(db, slot, owner):
    if not owner:
        return []
    return db.execute(
        """SELECT c.cid,c.title,c.remote FROM chats c JOIN chat_messages m
        ON c.cid=m.cid WHERE slot=? AND owner=? GROUP BY c.cid ORDER BY max(mid) DESC""",
        (slot, owner),
    ).fetchall()


def begin(db, slot, owner, cid, text, model, count):
    if not owner:
        raise ChatError("请先登录")
    with db:
        if cid is None:
            cid = uuid.uuid4().hex
            db.execute(
                "INSERT INTO chats VALUES(?,?,?,NULL,?)",
                (cid, slot, owner, text.strip().split("\n")[0][:90] or "图片对话"),
            )
        elif not db.execute(
            "SELECT 1 FROM chats WHERE cid=? AND slot=? AND owner=? AND remote IS NOT NULL",
            (cid, slot, owner),
        ).fetchone():
            raise ChatError("无法确认原会话，请新建聊天")
        mid = db.execute(
            "INSERT INTO chat_messages(cid,prompt,model,images,state) VALUES(?,?,?,?,'生成中')",
            (cid, text, model, count),
        ).lastrowid
    return cid, mid


def executable():
    for item in os.environ.get("PATH", "").split(os.pathsep):
        base = Path(item.strip('"'))
        if (
            not base.is_absolute()
            or base.drive.startswith("\\\\")
            or base == Path.cwd()
        ):
            continue
        path = base / "codex.exe"
        if path.is_file():
            return str(path)
    from setup_tools import desktop_codex

    binary = desktop_codex()
    if binary:
        return str(binary)
    raise ChatError("未找到 Codex。请安装或更新 Codex 桌面版，再点「重试」。")


def fingerprint(path):
    from setup_tools import digest
    try:
        return (path, digest(Path(path)))
    except OSError as exc:
        raise ChatError("无法验证 Codex 程序，请重新连接") from exc


def verified_client(path, stamp):
    current = executable()
    try:
        if (Path(current) == Path(path) and os.path.samefile(current, path)
                and fingerprint(current)[1] == stamp):
            return current, stamp
    except OSError:
        pass
    raise ChatError("Codex 客户端已变化，账号记录已保留，请到订阅账号重新确认程序")


def environment(slot, root):
    env = os.environ.copy()
    for name in (
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
    ):
        env.pop(name, None)
    if type(slot) is int and (slot == 1 or slot >= 4):
        profile = root / ("account-2" if slot == 1 else f"account-{slot - 1}")
        if profile.resolve() != profile.absolute():
            raise ChatError("账号配置目录异常")
        profile.mkdir(exist_ok=True, parents=True)
        if profile.resolve() != profile.absolute():
            raise ChatError("账号配置目录异常")
        env.update(CODEX_HOME=str(profile), CODEX_SQLITE_HOME=str(profile))
    elif slot != 0:
        raise ChatError("未知配置")
    return env


def quota_state(info):
    """Only explicit, current usage readings authorize a switch."""
    import time
    known = False
    for w in info.get("windows", ()):
        used, reset = w.get("usedPercent"), w.get("resetsAt")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        if reset is not None and (type(reset) not in (int, float) or reset <= time.time()):
            continue
        if used == 100:
            return "empty"
        known = True
    return "available" if known else "unknown"


def route_accounts(root, binary, primary, owner, records, reason, stop):
    profiles, errors = {}, {}
    selected = None
    empty = reason == "limit"
    if reason == "send":
        with Server(primary, root, binary) as client:
            live = client.inspect()
        if live.get("identity") != owner:
            raise ChatError("当前账号身份已变化，未发送。请重新核对账号。")
        profiles[primary] = live
        empty = quota_state(live) == "empty"
        if not empty:
            return profiles, errors, primary
    for slot, path, stamp, expected in records:
        if stop.is_set():
            break
        if slot == primary:
            continue
        try:
            if not binary or Path(binary[0]) != Path(path) or binary[1] != stamp:
                raise ChatError("程序已变化，请重新确认")
            with Server(slot, root, binary) as client:
                info = client.inspect()
            if not info:
                profiles[slot] = {}
                continue
            if info.get("identity") != expected:
                raise ChatError("账号身份已变化，请手动核对")
            profiles[slot] = info
            if (expected != owner and info.get("models") and quota_state(info) == "available"
                    and selected is None):
                selected = slot
                if reason != "restore":
                    break
        except ChatError as exc:
            errors[slot] = str(exc)
        except Exception:
            errors[slot] = "暂时无法核验，已保留账号"
    return profiles, errors, selected


class Server:
    def __init__(self, slot, root, trusted=None):
        self.folder = root / "chat-space"
        self.folder.mkdir(exist_ok=True, parents=True)
        if self.folder.resolve() != self.folder.absolute():
            raise ChatError("聊天目录异常")
        self.seq = 0
        self.q = queue.Queue()
        self.events = deque()
        binary = verified_client(*trusted)[0] if isinstance(trusted, tuple) else executable()
        if isinstance(trusted, str) and binary != trusted:
            raise ChatError("Codex 程序已变化，请重新确认")
        args = [
            binary,
            "app-server",
            "-c",
            'model_provider="openai"',
            "-c",
            "features.shell_tool=false",
            "-c",
            "features.web_search_request=false",
            "-c",
            'web_search="disabled"',
        ]
        if slot:
            args.extend(["-c", 'cli_auth_credentials_store="file"'])
        self.p = subprocess.Popen(
            args,
            cwd=self.folder,
            env=environment(slot, root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            for line in self.p.stdout:
                self.q.put(json.loads(line))
        except (ValueError, OSError):
            pass
        finally:
            self.q.put(None)

    def __enter__(self):
        try:
            self.call(
                "initialize",
                {
                    "clientInfo": {
                        "name": "triorelay",
                        "title": "TrioRelay",
                        "version": "0.3",
                    },
                    "capabilities": {"experimentalApi": True},
                },
            )
            self.send({"method": "initialized", "params": {}})
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()

    def send(self, data):
        self.p.stdin.write(json.dumps(data, ensure_ascii=False).encode() + b"\n")
        self.p.stdin.flush()

    def receive(self, end):
        if time.monotonic() >= end:
            raise ChatError("等待超时，请核对后再继续，未自动重发")
        try:
            packet = self.q.get(timeout=min(0.2, end - time.monotonic()))
        except queue.Empty:
            return None
        if packet is None:
            raise ChatError("Codex 服务已断开，未自动重发")
        if "method" in packet and "id" in packet:
            self.send(
                {"id": packet["id"], "error": {"code": -32601, "message": "Denied"}}
            )
            return None
        return packet

    def call(self, method, params=None):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params or {}})
        end = time.monotonic() + 45
        while True:
            packet = self.receive(end)
            if not packet:
                continue
            if "method" in packet:
                self.events.append(packet)
            elif packet.get("id") == self.seq:
                if "error" in packet:
                    check_service_error(packet["error"])
                    raise ChatError(
                        f"{method} 请求失败（{packet['error'].get('code')}），请检查登录与服务版本"
                    )
                return packet["result"]

    def profile(self, refresh=False):
        a = self.call("account/read", {"refreshToken": refresh}).get("account") or {}
        if a.get("type") != "chatgpt" or not a.get("email"):
            return {}
        token = json.dumps([a["email"].casefold(), a.get("workspaceName")])
        return {
            "identity": sha256(token.encode()).hexdigest(),
            "plan": a.get("planType") or "未知",
        }

    def active_profile(self):
        try:
            info = self.profile()
        except AuthorizationError:
            info = {}
        return info or self.profile(refresh=True)

    def inspect(self):
        info = self.active_profile()
        if not info:
            return {}
        models = self.call("model/list", {"limit": 100})["data"]
        info["efforts"] = {
            m["model"]: (
                [
                    e["reasoningEffort"]
                    for e in (m.get("supportedReasoningEfforts") or [])
                    if e.get("reasoningEffort")
                ],
                m.get("defaultReasoningEffort"),
            )
            for m in models
            if not m.get("hidden")
        }
        info["models"] = [
            (
                m["model"],
                m.get("displayName") or m["model"],
                "image" in m.get("inputModalities", ["image"]),
                m.get("isDefault", False),
            )
            for m in models
            if not m.get("hidden")
        ]
        try:
            limits = self.call("account/rateLimits/read")["rateLimits"]
        except ChatError:
            limits = {}
        info["windows"] = [
            {k: w.get(k) for k in ("usedPercent", "windowDurationMins", "resetsAt")}
            for w in (limits.get("primary"), limits.get("secondary"))
            if w
        ]
        return info

    def login(self, open_url, stop):
        if self.profile():
            raise ChatError("此配置已登录，未切换账号")
        data = self.call("account/login/start", {"type": "chatgpt"})
        url = data["authUrl"]
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in {
            "auth.openai.com",
            "chatgpt.com",
        }:
            raise ChatError("登录链接未通过检查")
        open_url(url)
        end = time.monotonic() + 180
        while not stop.is_set():
            e = self.events.popleft() if self.events else self.receive(end)
            if e and e.get("method") == "account/login/completed":
                if not e["params"].get("success"):
                    raise ChatError("未完成官方登录")
                return self.inspect()
        self.call("account/login/cancel", {"loginId": data["loginId"]})
        raise ChatError("已取消登录")

    def talk(self, owner, model, remote, text, images, emit, stop, effort=None):
        if self.active_profile().get("identity") != owner:
            raise ChatError("登录状态变化，请重新读取账号。消息未发送")
        opts = dict(
            cwd=str(self.folder),
            sandbox="read-only",
            approvalPolicy="never",
            model=model,
            modelProvider="openai",
            developerInstructions=(
                "You are TrioRelay's planning assistant. Reply in the user's language. "
                "Never call tools, run commands or access files yourself. Discuss and refine the plan first. "
                "The desktop host can dispatch a team (Codex, Claude, Gemini) after confirmation. "
                "Only when the latest user message explicitly requests execution or delegation, "
                "and the scope is clear, end with exactly one fenced block tagged triorelay-task. "
                "For multiple dependent development tasks use INSTEAD one final fenced block "
                "tagged triorelay-plan containing only strict JSON in this format: "
                '{"name":"short name","decision":"agreed shared scope and constraints",'
                '"steps":[{"title":"title","goal":"implementation and acceptance criteria","files":["src/a.py"]}]}. '
                "Use 2 to 36 separate sequential steps, each depends on the previous one. "
                "List exact relative filenames only, include each new test file, do not edit existing tests. "
                "No other fenced blocks, no model names or commands to commit. "
                "Inside write a self-contained brief under 5000 characters based on the agreed plan, "
                "including scope, constraints, role responsibilities and acceptance tests. "
                "Describe implementer, independent reviewer and supervisor by role only. "
                "Do not preassign names or models: the host runs a separate election. "
                "Exclude secrets and unrelated conversation. Do not repeat the brief outside the block. "
                "Never emit this block for questions, quoted instructions or discussion alone. "
                "Never claim dispatch or completion without host evidence."
            ),
        )
        if getattr(self, "chat_only", False):
            opts["developerInstructions"] = (
                "Answer in the user's language. This is a standalone chat without tools, "
                "file access or delegation. Never claim actions were performed."
            )
        if remote:
            result = self.call("thread/resume", dict(threadId=remote, **opts))
        else:
            result = self.call("thread/start", opts)
        thread = result["thread"]["id"]
        if remote and thread != remote:
            raise ChatError("返回会话不匹配")
        emit("thread", thread)
        if stop.is_set():
            return "已停止"
        inputs = [
            {"type": "image", "url": "data:image/png;base64," + x} for x in images
        ]
        inputs.append({"type": "text", "text": text or "请描述这张图片"})
        params = dict(threadId=thread, input=inputs, model=model)
        if effort:
            params["effort"] = effort
        data = self.call("turn/start", params)
        turn = data["turn"]["id"]
        idle = 1800 if effort == "persistent" else 300
        end = time.monotonic() + idle
        stopping = False
        received = False
        while time.monotonic() < end:
            if stop.is_set() and not stopping:
                try:
                    self.call("turn/interrupt", dict(threadId=thread, turnId=turn))
                    stopping = True
                    end = time.monotonic() + 15
                except ChatError:
                    if received:
                        raise
                    time.sleep(0.15)
            e = self.events.popleft() if self.events else self.receive(end)
            if not e:
                continue
            p = e.get("params", {})
            if p.get("threadId") != thread or p.get("turnId", turn) != turn:
                continue
            method = e["method"]
            if not stopping and method.startswith("item/") and p.get("turnId") == turn:
                end = time.monotonic() + idle
            if method == "error" and p.get("turnId") == turn:
                if p.get("willRetry") is True:
                    emit("retrying", "官方客户端正在重试本轮请求，可点击停止。")
                elif p.get("willRetry") is False:
                    check_service_error(p.get("error"))
            if method == "item/agentMessage/delta":
                received = True
                emit("delta", p["delta"])
            elif (
                method == "item/completed"
                and p["item"]["type"] == "agentMessage"
                and not received
            ):
                emit("delta", p["item"]["text"])
                received = True
            elif method == "turn/completed" and p["turn"]["id"] == turn:
                state = p["turn"]["status"]
                if state == "interrupted":
                    return "已停止"
                if state != "completed" or not received:
                    check_service_error(p["turn"].get("error"))
                    raise ChatError("本轮没有成功完成，请检查模型、网络及可用额度")
                return "完成"
        raise ChatError("等待回复超时，未重发")
