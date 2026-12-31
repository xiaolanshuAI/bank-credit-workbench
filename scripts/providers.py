"""Explicit, one-shot model calls. No configuration files or provider fallback.

https://docs.volcengine.com/docs/ark/chat-api?lang=zh
https://docs.ollama.com/api/openai-compatibility
"""
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

if __package__:
    from . import workbuddy
else:
    import workbuddy

_ARK = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
_MAX_RESULT = 8 * 1024 * 1024


def _windows_codex(bins):
    # Do not pass text to the Windows command interpreter, .bat or .cmd files.
    for base in bins:
        exe = Path(base) / "codex.exe"
        if exe.is_file():
            return [str(exe)]
    node = next((Path(b) / "node.exe" for b in bins if (Path(b) / "node.exe").is_file()), None)
    if node:
        for base in bins:
            folder = Path(base) / "node_modules/@openai/codex"
            try:
                info = json.loads((folder / "package.json").read_text(encoding="utf-8"))
                if info.get("name") != "@openai/codex":
                    continue
                entry = info["bin"]
                if isinstance(entry, dict):
                    entry = entry["codex"]
                js = (folder / entry).resolve()
                if js.is_relative_to(folder.resolve()) and js.suffix in (".js", ".cjs", ".mjs") and js.is_file():
                    return [str(node), str(js)]
            except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                continue
    return []


def _codex_command():
    home = Path.home()
    bins = [p for p in os.get_exec_path() if os.path.isabs(p)
            and os.path.realpath(p) != os.path.realpath(os.getcwd())]
    if os.name == "nt":
        npm = Path(os.getenv("APPDATA", home / "AppData/Roaming")) / "npm"
        bins += [str(npm), str(Path(os.getenv("ProgramFiles", "C:/Program Files")) / "nodejs")]
        bins = [b for b in bins if os.path.isabs(b)]
        command = _windows_codex(bins)
    else:
        bins += ["/opt/homebrew/bin", "/usr/local/bin",
                 str(home / ".local/bin"), str(home / ".npm-global/bin"),
                 str(home / ".volta/bin"), str(home / ".bun/bin")]
        bins += [str(p) for p in sorted(home.glob(".nvm/versions/node/*/bin"), reverse=True)]
        candidates = [Path(b) / "codex" for b in bins]
        for apps in (Path("/Applications"), home / "Applications"):
            candidates += [apps / "ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
                           apps / "Codex.app/Contents/Resources/codex"]
        command = next(([str(c)] for c in candidates if c.is_file() and os.access(c, os.X_OK)), [])
    return command, os.pathsep.join(dict.fromkeys(bins))


def status() -> dict:
    """Check for local executables. No network, credential checks or shell invocations."""
    return {"codex": bool(_codex_command()[0]), "workbuddy": workbuddy.available()}


def _codex(prompt, model):
    if model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,150}", model):
        raise ValueError("请填写有效的 Codex 模型标识，或留空使用默认模型。")
    command, path = _codex_command()
    if not command:
        raise RuntimeError("未找到 Codex CLI。请安装并登录 Codex，确认可在终端运行 codex。")
    env = dict(os.environ, PATH=path, NO_COLOR="1")
    for key in ("ARK_API_KEY", "WORKBUDDY_ACCESS_TOKEN", "ANTHROPIC_API_KEY"):
        env.pop(key, None)
    try:
        with tempfile.TemporaryDirectory(prefix="credit-codex-") as folder:
            options = dict(cwd=folder, env=env, stderr=subprocess.DEVNULL)
            help_result = subprocess.run([*command, "exec", "--help"], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, timeout=20, **options)
            help_text = help_result.stdout.decode("utf-8", "replace")
            if help_result.returncode or "--ephemeral" not in help_text:
                raise RuntimeError("Codex CLI 无法启用临时会话，请检查安装并更新 CLI。")
            args = [*command, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral"]
            for flag in ("--ignore-user-config", "--web-search", "--no-subagents", "--no-read-memories"):
                if flag in help_text:
                    args.append(flag)
                    if flag == "--web-search":
                        args.append("disabled")
            if model:
                args.extend(["--model", model])
            args.extend(["--color", "never", "-o", "result.txt", "-"])
            result = subprocess.run(args, input=prompt.encode("utf-8"), stdout=subprocess.DEVNULL,
                                    timeout=300, **options)
            output = Path(folder) / "result.txt"
            if result.returncode or output.is_symlink() or not output.is_file():
                raise RuntimeError("Codex 调用失败。请检查 codex login status、模型权限、网络或可用额度。")
            if output.stat().st_size > _MAX_RESULT:
                raise RuntimeError("Codex 回复过长，请拆分任务后重试。")
            response = output.read_text(encoding="utf-8-sig").strip()
            if not response:
                raise RuntimeError("Codex 未返回正文，请检查登录状态和可用额度。")
            return response
    except subprocess.TimeoutExpired:
        raise RuntimeError("Codex 启动或生成超时，请检查网络，缩小单次资料量后再试。") from None
    except (OSError, UnicodeError):
        raise RuntimeError("无法启动 Codex 或读取结果，请检查 CLI 安装及临时目录权限。") from None


def _endpoint(base):
    # An origin alone means the conventional /v1. A specified path is the API prefix.
    if not base:
        raise ValueError("请填写兼容接口地址，例如 http://localhost:11434/v1。")
    try:
        url = urllib.parse.urlsplit(base)
        if (not url.hostname or url.username is not None or url.password is not None
                or not base.isascii() or re.search(r"[\x00-\x20\x7f\\?#]", base)
                or not re.fullmatch(r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::[0-9]{1,5})?", url.netloc)
                or url.port == 0):
            raise ValueError
        try:
            loopback = ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            loopback = url.hostname == "localhost"
    except ValueError:
        raise ValueError("接口地址无效，请检查主机名和端口，移除账号、查询参数和片段。") from None
    if url.scheme != "https" and not (loopback and url.scheme == "http"):
        raise ValueError("远程接口必须使用 HTTPS。仅本机环回地址可使用 HTTP。")
    path = url.path.rstrip("/") or "/v1"
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return url._replace(path=path).geturl(), loopback


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _chat(prompt, model, key, base, doubao):
    name = "豆包" if doubao else "兼容接口"
    if doubao and not key:
        raise ValueError("请填写火山方舟 API Key。")
    if not model:
        raise ValueError("请填写豆包模型 ID 或推理接入点 ID。" if doubao else "请填写已部署的模型名称。")
    if key and not re.fullmatch(r"[!-~]+", key):
        raise ValueError("请检查 API Key 格式，不要粘贴 Bearer 前缀或换行。")
    url, local = (_ARK, False) if doubao else _endpoint(base)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "stream": False}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    # Loopback model requests must never travel through an environment-configured proxy.
    handlers = [_NoRedirect()]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=300) as res:
            raw = res.read(_MAX_RESULT + 1)
        if len(raw) > _MAX_RESULT:
            raise RuntimeError(name + "返回内容过大，请拆分任务。")
        choice = json.loads(raw)["choices"][0]
        if choice.get("finish_reason") not in ("stop", "end_turn", None):
            raise RuntimeError(name + "的回复未完整生成，请缩小单次资料量或核对模型限制。")
        text = choice["message"]["content"]
        if isinstance(text, list):
            text = "".join(part["text"] for part in text
                           if isinstance(part, dict) and part.get("type") in ("text", "output_text"))
        if not isinstance(text, str) or not text.strip():
            raise ValueError
        return text.strip()
    except urllib.error.HTTPError as error:
        error.close()
        hints = {400:"请检查模型 ID、输入长度和接口兼容性。", 401:"请检查密钥是否有效。",
                 403:"请检查密钥权限和模型是否已开通。", 404:"请检查接口地址与模型是否存在。",
                 413:"资料过长，请分批处理。", 429:"请求频繁或额度不足，请核查配额。"}
        why = ("已阻止重定向，请填最终接口地址。" if 300 <= error.code < 400
               else hints.get(error.code,"请检查服务状态后重试。"))
        raise RuntimeError(f"{name}请求失败（HTTP {error.code}）。{why}") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
        cause = getattr(error, "reason", error)
        if isinstance(cause, TimeoutError):
            raise RuntimeError(name + "调用超时，请缩小单次资料量后重试。") from None
        if isinstance(cause, ssl.SSLError):
            raise RuntimeError(name + "证书校验或 TLS 连接失败，请检查证书和接口地址。") from None
        raise RuntimeError(name + "连接失败，请检查服务是否已启动、网络及地址是否正确。") from None
    except (ValueError, AttributeError, KeyError, TypeError, IndexError, RecursionError):
        raise RuntimeError(name + "没有返回可读取的对话正文，请核对 Chat Completions 接口与模型。") from None


def run(prompt: str, config: dict) -> str:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("请提供需要处理的资料。")
    if not isinstance(config, dict):
        raise ValueError("请先选择模型服务。")
    provider = config.get("provider")
    model = str(config.get("model") or "").strip()
    if provider == "codex":
        return _codex(prompt, model)
    if provider == "workbuddy":
        return workbuddy.run(prompt, {"model": model, "token": config.get("token")})
    if provider in ("doubao", "custom"):
        return _chat(prompt, model, str(config.get("key") or "").strip(),
                     str(config.get("base") or "").strip(), provider == "doubao")
    if provider == "local":
        raise ValueError("本地填报模式不调用模型，请直接使用本地核对或选择一个模型服务。")
    raise ValueError("请先选择受支持的模型服务。")
