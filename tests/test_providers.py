import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import io
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import providers as p


def ok_reply(value="完整", stop="stop"):
    return io.BytesIO(json.dumps({"choices": [{"message": {"content": value}, "finish_reason": stop}]}).encode())


class OfflineProviders(unittest.TestCase):
    def test_status_no_external_calls(self):
        with patch("providers._codex_command", return_value=(["dummy"],"")) as locator, \
             patch("providers.workbuddy.available", return_value=False), \
             patch("providers.subprocess.run") as cmd, patch("urllib.request.build_opener") as http:
            self.assertEqual(p.status(), {"codex": True, "workbuddy": False})
            cmd.assert_not_called()
            http.assert_not_called()
            locator.assert_called_once()

    def test_endpoint_paths(self):
        for base, output, local in [
            ("http://localhost:11434", "http://localhost:11434/v1/chat/completions", True),
            ("http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1/chat/completions", True),
            ("http://[::1]/v1/", "http://[::1]/v1/chat/completions", True),
            ("https://gateway.example/dev/", "https://gateway.example/dev/chat/completions", False),
            ("https://gateway.example/v1/chat/completions/", "https://gateway.example/v1/chat/completions", False),
        ]:
            self.assertEqual(p._endpoint(base), (output,local))

    def test_endpoint_rejects_unsafe_or_invalid_addresses(self):
        for entry in ["", "javascript:alert(1)", "https:///credentials", "file:///tmp/foo",
                      "http://192.168.0.1", "http://localhost.example", "http://127.0.0.1.test",
                      "http://localhost@other.example", "http://[::1]@example.com",
                      "http://[::1]example", "http://localhost:65536", "https://a?key=b", 
                      "https://a/foo#fragment", "http://a:42/x\ny", "https://a:abc/b"]:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                p._endpoint(entry)

    def test_custom_no_proxy_no_auth(self):
        with patch("urllib.request.build_opener") as opened:
            opened.return_value.open.return_value = ok_reply([{"type":"text", "text":"您好"}])
            self.assertEqual(p.run("待填", {"provider":"custom","model":"my:7b","base":"http://localhost:11434/v1"}),"您好")
            handlers = opened.call_args.args
            self.assertTrue(any(isinstance(h,urllib.request.ProxyHandler) and h.proxies=={} for h in handlers))
            self.assertTrue(any(isinstance(h,p._NoRedirect) for h in handlers))
            req = opened.return_value.open.call_args.args[0]
            self.assertIsNone(req.get_header("Authorization"))
            self.assertEqual(json.loads(req.data),{"model":"my:7b","messages":[{"role":"user","content":"待填"}],"stream":False})

    def test_doubao(self):
        with patch("urllib.request.OpenerDirector.open",return_value=ok_reply()) as http:
            self.assertEqual(p.run("demo",{"provider":"doubao", "model":"ep-example", "key":"fake", "base":"https://other.example"}),"完整")
            req = http.call_args.args[0]
            self.assertEqual(req.full_url,"https://ark.cn-beijing.volces.com/api/v3/chat/completions")
            self.assertEqual(req.get_header("Authorization"),"Bearer fake")
        with patch("urllib.request.build_opener") as http:
            for config in ({"model":"ep-x"}, {"key":"fake"}, {"model":"abc","key":"bad\nheader"}):
                with self.assertRaises(ValueError):
                    p.run("prompt",dict(config,provider="doubao"))
            http.assert_not_called()

    def test_no_partial_or_secret_in_errors(self):
        config={"provider":"custom","base":"https://example.com","model":"test","key":"FAKE-SECRET"}
        with patch("urllib.request.OpenerDirector.open") as http:
            for code in [301,302,401,403,429,503]:
                http.side_effect=urllib.error.HTTPError("https://example.com",code,"FAKE-SECRET",{},io.BytesIO(b"FAKE-SECRET"))
                with self.assertRaises(RuntimeError) as cm:
                    p.run("prompt",config)
                self.assertNotIn("FAKE-SECRET",str(cm.exception))
                self.assertIn(str(code),str(cm.exception))
            http.side_effect=None
            for failure in (ok_reply("truncated","length"), io.BytesIO(b"FAKE-SECRET"),ok_reply("")):
                http.return_value=failure
                with self.assertRaises(RuntimeError) as cm:
                    p.run("prompt",config)
                self.assertNotIn("FAKE-SECRET",str(cm.exception))
            self.assertIsNone(p._NoRedirect().redirect_request(None,None,301,"",{},"https://other.example"))

    def test_workbuddy_and_local(self):
        with patch("providers.workbuddy.run",return_value="回复") as wb, patch("urllib.request.build_opener") as http:
            config={"model":"t","token":"WB-token","key":"other","provider":"workbuddy"}
            self.assertEqual(p.run("123",config),"回复")
            wb.assert_called_once_with("123", {"model":"t","token":"WB-token"})
            with self.assertRaises(ValueError):
                p.run("123",{"provider":"local"})
            http.assert_not_called()

    def test_windows_selector(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            (d/"codex.cmd").touch()
            (d/"node.exe").touch()
            self.assertEqual(p._windows_codex([d]),[])
            base=d/"node_modules/@openai/codex"
            base.mkdir(parents=True)
            (base/"main.mjs").touch()
            manifest=base/"package.json"
            manifest.write_text(json.dumps({"name":"@openai/codex","bin":{"codex":"./main.mjs"}}))
            self.assertEqual(p._windows_codex([d]),[str(d/"node.exe"),str((base/"main.mjs").resolve())])
            manifest.write_text(json.dumps({"name":"other","bin":"main.mjs"}))
            self.assertEqual(p._windows_codex([d]),[])
            (d/"codex.exe").touch()
            self.assertEqual(p._windows_codex([d]),[str(d/"codex.exe")])

    def test_codex_stdin_and_options(self):
        def fake_run(args, **kwargs):
            self.assertFalse(kwargs.get("shell"))
            self.assertFalse(kwargs.get("start_new_session"))
            self.assertTrue(os.path.basename(kwargs["cwd"]).startswith("credit-codex-"))
            self.assertTrue(kwargs["timeout"]>0)
            self.assertNotIn("待审材料", str(args))
            if "--help" in args:
                return subprocess.CompletedProcess(args,0,b"--ephemeral --ignore-user-config --web-search --no-subagents --no-read-memories")
            self.assertEqual(kwargs["input"].decode(),"待审材料")
            self.assertEqual(args[-1],"-")
            self.assertEqual(args[args.index("--sandbox")+1],"read-only")
            self.assertIn("--no-subagents",args)
            self.assertIn("--ignore-user-config",args)
            self.assertIn("--no-read-memories",args)
            self.assertEqual(args[args.index("--web-search")+1],"disabled")
            self.assertEqual(args[args.index("--model")+1],"test-v1")
            (Path(kwargs["cwd"])/args[args.index("-o")+1]).write_text("草稿",encoding="utf-8")
            return subprocess.CompletedProcess(args,0)
        with patch("providers._codex_command",return_value=(["codex"],"")),patch("providers.subprocess.run",side_effect=fake_run) as cmd:
            self.assertEqual(p.run("待审材料",{"provider":"codex","model":"test-v1"}),"草稿")
            self.assertFalse(Path(cmd.call_args.kwargs["cwd"]).exists())
            self.assertEqual(cmd.call_count,2)
            with self.assertRaises(ValueError):
                p.run("提示", {"provider":"codex","model":"--flag"})
            self.assertEqual(cmd.call_count,2)


if __name__=="__main__":
    unittest.main()
