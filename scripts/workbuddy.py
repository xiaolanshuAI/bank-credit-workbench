"""WorkBuddy Code CLI / WorkBuddy Open API adapter. No SDK or persisted token.
https://www.codebuddy.cn/docs/cli/headless
https://www.codebuddy.cn/docs/cli/cli-reference
https://open.workbuddy.cn/docs/openapi
"""
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

_TASKS = "https://www.workbuddy.cn/openapi/v2/tasks"


def _windows_command(bins):
    # Do not invoke .bat, .cmd, PowerShell shims or a shell.
    for base in bins:
        for exe in ("codebuddy.exe", "codebuddy-code.exe"):
            path = Path(base) / exe
            if path.is_file():
                return [str(path)]
    node = next((Path(b) / "node.exe" for b in bins if (Path(b) / "node.exe").is_file()), None)
    if node is None:
        return []
    for base in bins:
        folder = Path(base) / "node_modules/@tencent-ai/codebuddy-code"
        try:
            meta = json.loads((folder / "package.json").read_text(encoding="utf-8"))
            if meta.get("name") != "@tencent-ai/codebuddy-code":
                continue
            entry = meta["bin"]
            if isinstance(entry, dict):
                entry = entry.get("codebuddy") or entry.get("codebuddy-code")
            script = (folder / entry).resolve()
            if script.is_relative_to(folder.resolve()) and script.suffix in (".js", ".cjs", ".mjs") and script.is_file():
                return [str(node), str(script)]
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
            continue
    return []


def _locate():
    # Desktop launchers do not generally inherit interactive shell initialisation.
    home = Path.home()
    bins = [p for p in os.get_exec_path() if os.path.isabs(p)
            and os.path.realpath(p) != os.path.realpath(os.getcwd())]
    if os.name == "nt":
        local = Path(os.getenv("LOCALAPPDATA", home / "AppData/Local"))
        npm = Path(os.getenv("APPDATA", home / "AppData/Roaming")) / "npm"
        bins += [str(local / "codebuddy/bin"), str(npm),
                 str(Path(os.getenv("ProgramFiles", "C:/Program Files")) / "nodejs")]
        bins = [b for b in bins if os.path.isabs(b)]
        return _windows_command(bins), os.pathsep.join(dict.fromkeys(bins))
    bins += ["/opt/homebrew/bin", "/usr/local/bin",
             str(home / ".local/bin"), str(home / ".npm-global/bin"),
             str(home / ".codebuddy/bin"), str(home / ".volta/bin")]
    bins += [str(p) for p in sorted(home.glob(".nvm/versions/node/*/bin"), reverse=True)]
    path = os.pathsep.join(dict.fromkeys(bins))
    for name in ("codebuddy", "codebuddy-code", "cbc"):
        for base in bins:
            exe = Path(base) / name
            if exe.is_file() and os.access(exe, os.X_OK):
                # "cbc" may also be the unrelated COIN-OR solver.
                if name != "cbc" or "codebuddy" in os.path.realpath(exe).lower():
                    return [str(exe)], path
    return [], path


def available():
    """Detect the local CLI without sending data or checking credentials."""
    return bool(_locate()[0])


def _local(prompt, model):
    if model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,150}", model):
        raise ValueError("请填写 WorkBuddy 的模型标识，或留空使用默认模型。")
    binary, path = _locate()
    if not binary:
        raise RuntimeError("本机未找到 WorkBuddy Code CLI。请先安装并登录 codebuddy，或配置 WorkBuddy 开放平台授权。")
    args = [*binary, "-p", "--input-format", "text", "--output-format", "json",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--tools", "", "--no-session-persistence"]
    if model:
        args.extend(["--model", model])
    env = dict(os.environ, PATH=path, NO_COLOR="1")
    for k in ("OPENAI_API_KEY", "ARK_API_KEY", "WORKBUDDY_ACCESS_TOKEN", "ANTHROPIC_API_KEY"):
        env.pop(k, None)
    try:
        with tempfile.TemporaryDirectory(prefix="wb-") as d:
            result = subprocess.run(args, input=prompt.encode("utf-8"), stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, cwd=d, env=env, timeout=300)
    except subprocess.TimeoutExpired:
        raise RuntimeError("WorkBuddy Code CLI 在 5 分钟内没有返回。请检查任务状态后再试。") from None
    except OSError:
        raise RuntimeError("WorkBuddy Code CLI 无法启动，请检查安装路径和 Node.js 运行环境。") from None
    if result.returncode:
        raise RuntimeError("WorkBuddy Code CLI 调用失败，请检查登录状态、模型权限和版本。")
    try:
        response = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise RuntimeError("WorkBuddy Code CLI 未返回有效结果，请核实 CLI 版本及登录状态。") from None
    if isinstance(response, dict) and not response.get("is_error"):
        answer = response.get("result") or response.get("response")
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
    raise RuntimeError("WorkBuddy Code CLI 未给出完整答复，请核对模型权限。")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(url, token, body=None, conn=None, stream=False):
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
        raise ValueError("WorkBuddy 令牌格式无效。")
    headers = {"Authorization": "Bearer " + token,
               "Accept": "text/event-stream" if stream else "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if conn:
        headers["Acp-Connection-Id"] = conn
    req = urllib.request.Request(url, data=data, headers=headers)
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=120 if stream else 35)


TASK_START = {"name": "授信资料分析", "prompt": "准备接收文本分析任务。请等待下一条指令。"}


def _task(token, task_id=""):
    # Use a generic title and initial state. The actual evidence is sent once,
    # in session/prompt after the dedicated session is connected.
    url = _TASKS + ("/" + task_id if task_id else "")
    body = None if task_id else TASK_START
    with _open(url, token, body) as res:
        obj = json.loads(res.read(1024 * 1024))
    if obj.get("code", 0) != 0:
        raise RuntimeError("WorkBuddy 云端任务创建或查询失败，请检查令牌权限。")
    return obj.get("data", obj)


def _connection(token, task_id, state):
    until = time.monotonic() + 50
    while True:
        if str(state.get("task_id")) != task_id or state.get("status") in ("failed", "deleted", "archived"):
            raise RuntimeError("WorkBuddy 云端任务不可用。")
        if state.get("link") and state.get("token"):
            url = urllib.parse.urlsplit(state["link"])
            host = url.hostname or ""
            if (url.scheme != "https" or url.port not in (None, 443) or url.username is not None
                    or url.password is not None or url.fragment or not
                    (host == "acp.workbuddy.cn" or host.endswith(".agentos-run.net")
                     or host.endswith(".workbuddy.cn"))):
                raise RuntimeError("WorkBuddy 返回的 ACP 域名或协议不符合预期，已停止发送。")
            return state["link"], state["token"]
        if time.monotonic() > until:
            raise RuntimeError("WorkBuddy 云端任务启动超时。")
        time.sleep(1.5)
        state = _task(token, task_id)


def _events(stream):
    parts = []
    deadline = time.monotonic() + 300
    size = 0
    for line in stream:
        if time.monotonic() > deadline:
            raise TimeoutError
        size += len(line)
        if size > 16 * 1024 * 1024:
            raise RuntimeError("WorkBuddy 响应超出限制，请缩小单批资料量。")
        line = line.decode("utf-8-sig").rstrip("\r\n")
        if line.startswith("data:"):
            parts.append(line[5:].lstrip(" "))
        elif not line and parts:
            payload = "\n".join(parts)
            parts = []
            if payload.lstrip().startswith("{"):
                yield json.loads(payload)
    raise RuntimeError("WorkBuddy 云端连接提前中断，未收到完整答复。")


def _chat(url, ticket, task_id, stream, prompt):
    conn = stream.headers.get("Acp-Connection-Id")
    if not conn:
        raise RuntimeError("WorkBuddy 未返回有效的 ACP 连接标识。")
    events = _events(stream)
    fragments = []
    methods = [
        ("initialize", {"protocolVersion": 1,
                        "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}}}),
        ("session/load", {"sessionId": task_id, "cwd": "/workspace", "mcpServers": []}),
        ("session/prompt", {"sessionId": task_id, "prompt": [{"type": "text", "text": prompt}]}),
    ]

    def send(req):
        with _open(url, ticket, {"jsonrpc": "2.0", **req}, conn):
            pass

    for number, (method, params) in enumerate(methods, 1):
        send({"id": number, "method": method, "params": params})
        for obj in events:
            op = obj.get("method", "")
            if op and "id" in obj:
                # Never grant tool permissions or answer a user questionnaire.
                if op == "session/request_permission":
                    send({"id": obj["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                else:
                    send({"id": obj["id"], "error": {"code": -32601, "message": "Method unavailable"}})
                raise RuntimeError("WorkBuddy 请求额外操作，工作台未授权。请在 WorkBuddy 中核查任务。")
            if op == "session/update" and number == 3:
                payload = obj.get("params", {})
                if payload.get("sessionId", task_id) != task_id:
                    continue
                update = payload.get("update", {})
                if update.get("sessionUpdate") == "agent_message_chunk":
                    block = update.get("content", {})
                    if block.get("type") == "text":
                        fragments.append(block["text"])
            elif not op and obj.get("id") == number:
                if "error" in obj:
                    raise RuntimeError("WorkBuddy 云端会话返回错误，请核对任务和权限。")
                if number == 3:
                    if obj.get("result", {}).get("stopReason") != "end_turn":
                        raise RuntimeError("WorkBuddy 提前结束了本轮任务，请检查资料长度和可用额度。")
                    text = "".join(fragments).strip()
                    if not text:
                        raise RuntimeError("WorkBuddy 已结束本轮任务，但没有返回文本。")
                    return text
                break
    raise RuntimeError("WorkBuddy 缺少完整答复。")


def _cloud(prompt, token):
    try:
        state = _task(token)
        task_id = str(state["task_id"])
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", task_id):
            raise ValueError
        url, ticket = _connection(token, task_id, state)
        try:
            stream = _open(url, ticket, stream=True)
        except urllib.error.HTTPError as e:
            # The actual prompt has not yet been sent. Refresh the ticket only once.
            if e.code != 401:
                raise
            e.close()
            url, ticket = _connection(token, task_id, _task(token, task_id))
            stream = _open(url, ticket, stream=True)
        with stream:
            return _chat(url, ticket, task_id, stream, prompt)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (401, 403):
            raise RuntimeError("WorkBuddy 授权无效或已过期。请更新开放平台访问令牌并确认任务读写权限。") from None
        raise RuntimeError(f"WorkBuddy 请求失败（HTTP {e.code}），请查看已有任务后再试。") from None
    except (OSError, http.client.HTTPException):
        raise RuntimeError("WorkBuddy 网络连接超时或中断，请核查云端任务状态。") from None
    except (TypeError, ValueError, AttributeError, KeyError):
        raise RuntimeError("WorkBuddy 令牌或云端响应格式不正确。") from None


def run(prompt: str, config: dict) -> str:
    """With 'token', use the Open Platform. Otherwise invoke local CLI with optional 'model'."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("请输入待分析的资料。")
    token = str(config.get("token") or "").strip()
    return _cloud(prompt, token) if token else _local(prompt, str(config.get("model") or "").strip())
