"""Local browser bridge. Only loopback clients with the current session key can run jobs."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 96 * 1024 * 1024
FILES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/icons.js": ("icons.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'none'")


def error(text):
    return {"ok": False, "error": text}


def terminate_tree(job):
    if job.poll() is not None:
        return
    try:
        if os.name == "nt":
            tool = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
            subprocess.run([str(tool), "/PID", str(job.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(job.pid, signal.SIGKILL)
    except (OSError, KeyError, subprocess.TimeoutExpired):
        pass
    if job.poll() is None:
        job.kill()


class Workbench(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root=ROOT):
        super().__init__(("127.0.0.1", 0), Handler)
        self.root = root
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.key = secrets.token_urlsafe(32)
        self.jobs = set()
        self.pending_preview = None
        self.lock = threading.Lock()
        self.closing = False

    def handle_error(self, request, client_address):
        # Avoid writing sensitive request details to terminal or logs.
        pass

    def cancel(self, closing=False):
        with self.lock:
            self.closing |= closing
            self.pending_preview = None
            running = list(self.jobs)
        for job in running:
            terminate_tree(job)
        return len(running)

    def execute(self, data):
        options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
                   if os.name == "nt" else {"start_new_session": True})
        env = dict(os.environ, PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        for name in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(name, None)
        with self.lock:
            if self.closing:
                return error("工作台正在关闭。")
            request=json.loads(data)
            action=request["action"]
            request.pop("hostNonce",None)
            if action in ("preview","lookupPreview"):
                self.pending_preview=secrets.token_hex(32)
                request["hostNonce"]=self.pending_preview
            elif action in ("model","lookup"):
                request["hostNonce"]=self.pending_preview
                self.pending_preview=None
            elif action not in ("boot","needStatus"):
                self.pending_preview=None
            data=json.dumps(request,ensure_ascii=False,allow_nan=False).encode()
            job = subprocess.Popen([sys.executable, "-B", str(self.root / "scripts" / "desktop.py")],
                                   cwd=self.root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, **options)
            self.jobs.add(job)
        try:
            try:
                output, _ = job.communicate(data, timeout=1800)
            except subprocess.TimeoutExpired:
                terminate_tree(job)
                job.communicate()
                return error("处理超时，已停止本次任务。")
            if job.returncode and not output:
                return error("本次任务已停止，请检查运行环境。")
            if len(output) > LIMIT:
                return error("处理结果超过 96 MB，请分批处理。")
            result = json.loads(output.decode("utf-8"))
            if isinstance(result, dict) and isinstance(result.get("ok"), bool):
                return result
            return error("本机处理程序返回格式异常。")
        finally:
            with self.lock:
                self.jobs.discard(job)


class Handler(BaseHTTPRequestHandler):
    timeout = 60
    server_version = "CreditDesk"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.respond(error("无效请求。"), code)

    def respond(self, body, status=200, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(body)

    def local(self, api=False):
        if self.headers.get_all("Host") != [self.server.host]:
            return False
        origins = self.headers.get_all("Origin")
        if origins is None and not api:
            return True
        return origins == [self.server.origin]

    def do_GET(self):
        if not self.local():
            return self.respond(error("仅允许本地页面访问。"), 403)
        asset = FILES.get(self.path.partition("?")[0])
        if not asset:
            return self.respond(error("资源不存在。"), 404)
        try:
            content = (self.server.root / "web" / asset[0]).read_bytes()
        except OSError:
            return self.respond(error("页面资源缺失，请重新解压。"), 404)
        self.respond(content, 200, asset[1])

    def do_POST(self):
        if self.path != "/api":
            return self.respond(error("接口不存在。"), 404)
        keys = self.headers.get_all("X-Session-Key", [])
        if (not self.local(api=True) or len(keys) != 1 or not keys[0].isascii()
                or not secrets.compare_digest(self.server.key, keys[0])):
            return self.respond(error("会话已失效，请使用本次启动的页面。"), 403)
        if self.headers.get_content_type() != "application/json":
            return self.respond(error("请求须使用 JSON。"), 415)
        lengths = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                or not lengths[0].isascii() or not lengths[0].isdecimal()):
            return self.respond(error("无效的请求长度。"), 400)
        if len(lengths[0]) > 12 or int(lengths[0]) > LIMIT:
            return self.respond(error("单次请求不能超过 96 MB，请分批导入。"), 413)
        try:
            size = int(lengths[0])
            data = self.rfile.read(size)
            doc = json.loads(data.decode("utf-8"))
            if (len(data) != size or not isinstance(doc, dict) or not isinstance(doc.get("action"), str)
                    or not doc["action"] or not isinstance(doc.get("payload"), dict)):
                raise ValueError()
        except (ValueError, RecursionError, TimeoutError):
            return self.respond(error("请求内容不完整或格式有误。"), 400)
        if doc["action"] == "cancel":
            return self.respond({"ok": True, "result": {"cancelled": self.server.cancel()}})
        del doc
        try:
            self.respond(self.server.execute(data))
        except (OSError, ValueError, RecursionError):
            self.respond(error("本机处理失败，请检查工作台安装是否完整。"), 500)


def setup():
    """Reuse a prepared interpreter. Never call a package index at startup."""
    from importlib.util import find_spec
    if all(find_spec(name) for name in ("docx","lxml","openpyxl","PIL","pypdfium2")):
        run()
        return 0
    requirements = ROOT / "requirements.txt"
    revision = hashlib.sha256(requirements.read_bytes()).hexdigest()[:16]
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    folder = base / "BankCreditWorkbench" / f"{sys.implementation.cache_tag}-{revision}"
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    ready = folder / ".ready"
    if not (python.is_file() and ready.is_file()):
        sys.exit("缺少本地依赖。请使用已配好 requirements.txt 的 Python 环境，或随附的 Mac 应用。工作台不会自动安装软件。")
    args = [str(python), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve())]
    if os.name == "nt":
        return subprocess.call(args)
    os.execv(args[0], args)


def run():
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, stop)
    with Workbench() as server:
        url = server.origin + "/#" + server.key
        print("授信报告与反馈已启动。请保留此窗口，使用完毕后按 Ctrl+C 退出。", flush=True)
        try:
            if not webbrowser.open(url, new=2):
                print("请在本机浏览器打开以下一次性会话地址，请勿转发。", flush=True)
                print(url, flush=True)
            server.serve_forever()
        finally:
            server.cancel(closing=True)


if __name__ == "__main__":
    try:
        if sys.version_info < (3, 10):
            sys.exit("请先安装 Python 3.10 或更高版本。")
        if sys.argv[1:] == ["--setup"]:
            sys.exit(setup())
        run()
    except KeyboardInterrupt:
        print("\n工作台已停止。")
    except (OSError, subprocess.CalledProcessError):
        sys.exit("启动失败。请确认文件已完整解压，并使用备妥依赖的 Python 环境。")
