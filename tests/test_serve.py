"""Browser transport tests with a local-only, synthetic desktop worker."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "serve.py").exists() else HERE.parent / "scripts"))
import serve

WORKER = """
from pathlib import Path
import json, subprocess, sys
request = json.load(sys.stdin)
if request["action"] == "sleep":
    subprocess.run([sys.executable,"-c","from pathlib import Path; import time; Path('ready').touch(); time.sleep(1.5); Path('survived').touch()"])
elif request["action"] == "fail":
    print(json.dumps({"ok": False, "error": "测试失败"}))
else:
    print(json.dumps({"ok": True, "result": request["payload"]}, ensure_ascii=False))
"""


class ServerTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "scripts").mkdir()
        (self.root / "scripts/desktop.py").write_text(WORKER, encoding="utf-8")
        (self.root / "web").mkdir()
        for name in ("index.html", "style.css", "icons.js", "app.js"):
            (self.root / "web" / name).write_text(name, encoding="utf-8")
        self.server = serve.Workbench(self.root)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.cancel, closing=True)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.headers = {"Origin": self.server.origin, "Content-Type": "application/json",
                        "X-Session-Key": self.server.key}

    def request(self, method="GET", path="/", data=None, headers=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            conn.request(method, path, body=data, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def action(self, action, payload=None):
        data = json.dumps({"action": action, "payload": payload or {}}).encode()
        status, _, body = self.request("POST", "/api", data, self.headers)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_restricted_static(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertGreater(self.server.server_port, 0)
        self.assertGreaterEqual(len(self.server.key), 32)
        for resource in ("", "index.html", "style.css", "icons.js", "app.js"):
            code, headers, data = self.request(path="/" + resource)
            self.assertEqual(code, 200)
            self.assertEqual(data.decode(), resource or "index.html")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            self.assertIsNone(headers["Access-Control-Allow-Origin"])
        for path in ("/api", "/scripts/desktop.py", "/../requirements.txt", "/%2e%2e/web/../index.html"):
            self.assertEqual(self.request(path=path)[0], 404)
        for headers in ({"Host": "test.invalid"}, {"Origin": "https://test.invalid"}):
            self.assertEqual(self.request(headers=headers)[0], 403)

    def test_post_guards(self):
        for name in ("Origin", "X-Session-Key"):
            stripped = {k:v for k,v in self.headers.items() if k != name}
            self.assertEqual(self.request("POST", "/api", b"{}", stripped)[0], 403)
        for change, expected in (({"Host": "localhost"}, 403), ({"Origin": "null"}, 403),
                                 ({"X-Session-Key": "wrong"}, 403), ({"Content-Type": "text/plain"}, 415),
                                 ({"Content-Length": str(serve.LIMIT + 1)}, 413),
                                 ({"Transfer-Encoding": "chunked"}, 400)):
            headers = {**self.headers, **change}
            self.assertEqual(self.request("POST", "/api", b"{}", headers)[0], expected)
        for body in (b"[1]", b"bad", b'{"action":"x","payload":"not an object"}'):
            self.assertEqual(self.request("POST", "/api", body, self.headers)[0], 400)

    def test_worker_result(self):
        sample = {"企业名称": "演示企业", "序号": "01", "金额": 0, "附件": "A" * 300000}
        self.assertEqual(self.action("echo", sample), {"ok": True, "result": sample})
        self.assertEqual(self.action("fail"), {"ok": False, "error": "测试失败"})

    def test_cancel_stops_descendants(self):
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.action, "sleep")
            for _ in range(250):
                if (self.root / "ready").exists():
                    break
                time.sleep(0.02)
            self.assertTrue((self.root / "ready").exists())
            self.assertEqual(self.action("cancel"), {"ok": True, "result": {"cancelled": 1}})
            self.assertFalse(future.result(timeout=8)["ok"])
            time.sleep(1.6)
            self.assertFalse((self.root / "survived").exists())
            self.assertEqual(self.action("cancel")["result"]["cancelled"], 0)


if __name__ == "__main__":
    unittest.main()
