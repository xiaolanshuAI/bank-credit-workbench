"""Synthetic consent checks. No real network, CLI, model process or credentials."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "scripts").is_dir():
    ROOT /= "bank-credit-report"
sys.path.insert(0, str(ROOT / "scripts"))
import desktop
import serve


def dispatch(action, data, nonce="testnonce"):
    return desktop.dispatch(action, data, nonce=nonce)


class ConsentTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.socket.connect", "socket.getaddrinfo", "subprocess.Popen"):
            blocker = patch(target, side_effect=AssertionError("禁止真实网络或进程调用"))
            blocker.start()
            self.addCleanup(blocker.stop)
        self.config = {"provider": "custom", "base": "https://model.invalid/v1",
                       "model": "demo", "key": "FAKE-ONLY-FOR-TESTS"}
        self.company = "虚构松桥测试有限公司"
        self.identity = "00000019990101123X"
        self.account = "0000000000000000123"
        self.payload = {
            "case": {"企业与申请": {"企业名称": self.company, "申请金额": "600.25", "期限": "24",
                                  "其他说明": "测试号码 13800000000"}},
            "materials": [{"name": self.company+"-演练.txt",
                           "text": f"身份证号 {self.identity}，银行账号 {self.account}，"
                                   "演练申请金额 600.25 万元，期限 24 个月。"}],
            "config": self.config, "type": "general", "mode": "report",
            "task": "extract", "redact": True,
        }
        self.reply = '{"企业与申请":{"申请金额":"600.25","期限":"24"}}'

    @staticmethod
    def approved(payload, preview):
        return {**payload, "confirmed": True, "ticket": preview["ticket"]}

    def test_exact_preview_matches_http_message_and_keeps_original(self):
        for config in (self.config, {**self.config, "provider": "doubao", "model": "demo-endpoint"}):
            data = {**self.payload, "config": config}
            before = copy.deepcopy(data)
            with self.subTest(service=config["provider"]), patch("urllib.request.build_opener") as build:
                preview = dispatch("preview", data)
                build.assert_not_called()
                self.assertGreaterEqual(preview["masked"], 4)
                for marker in (self.company, self.account, self.identity, "13800000000", config["key"]):
                    self.assertNotIn(marker, json.dumps(preview, ensure_ascii=False))
                self.assertIn("600.25 万元", preview["body"])
                self.assertIn("24 个月", preview["body"])
                response = {"choices": [{"message": {"content": self.reply}, "finish_reason": "stop"}]}
                send = build.return_value.open
                send.return_value = io.BytesIO(json.dumps(response).encode())
                result = dispatch("model", self.approved(data, preview))
                send.assert_called_once()
                request = send.call_args.args[0]
                self.assertIn(request.full_url, preview["target"])
                message = json.loads(request.data)
                self.assertEqual(message, {"model": config["model"], "stream": False,
                                           "messages": [{"role": "user", "content": preview["body"]}]})
                self.assertEqual(result["case"]["企业与申请"]["申请金额"], "600.25")
                self.assertEqual(data, before)

    def test_edit_requires_new_preview_and_reapplies_redaction(self):
        original = copy.deepcopy(self.payload)
        preview = dispatch("preview", self.payload)
        revised = {**self.payload, "override": "仅提取 600.25 万元，银行卡号 "+self.account}
        with patch.object(desktop.providers, "run", return_value=self.reply) as run:
            with self.assertRaises(ValueError):
                dispatch("model", self.approved(revised, preview))
            updated = dispatch("preview", revised)
            run.assert_not_called()
            self.assertNotEqual(updated["body"], preview["body"])
            self.assertNotIn(self.account, updated["body"])
            self.assertIn("600.25 万元", updated["body"])
            dispatch("model", self.approved(revised, updated))
            run.assert_called_once_with(updated["body"], self.config)
        self.assertEqual(self.payload, original)

    def test_no_confirmation_no_delivery_and_changed_requests_expire(self):
        with patch.object(desktop.providers, "run") as run, patch.object(desktop.time, "monotonic") as clock:
            clock.return_value = 100
            preview = dispatch("preview", self.payload)
            approved = self.approved(self.payload, preview)
            changes = [
                {"confirmed": False}, {"confirmed": 1}, {"ticket": None}, {"redact": False},
                {"config": {**self.config, "model": "changed"}},
                {"config": {**self.config, "key": "OTHER-TEST-KEY"}},
                {"config": {**self.config, "base": "https://other.invalid/v1"}},
                {"config": {"provider": "workbuddy"}}, {"config": {"provider": "local"}},
                {"case": {"企业与申请": {"申请金额": "700.00"}}}, {"mode": "both"},
                {"materials": [{"name": "新材料.txt", "text": "虚构新材料"}]},
            ]
            for change in changes:
                with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                    dispatch("model", {**approved, **change})
            for nonce in ("different-session", None):
                with self.assertRaises(ValueError):
                    dispatch("model", approved, nonce)
            for config in ({"provider":"local"}, {"provider":"unknown"}, {}, None):
                with self.assertRaises(ValueError):
                    dispatch("preview", {**self.payload, "config": config})
            with self.assertRaises(ValueError):
                dispatch("preview", {**self.payload, "redact": False})
            for now in (99, 700):
                clock.return_value = now
                with self.assertRaises(ValueError):
                    dispatch("model", approved)
            run.assert_not_called()

    def test_connection_tests_never_include_case_or_custom_text(self):
        for config in ({"provider": "codex"}, {"provider": "workbuddy"},
                       {"provider": "workbuddy", "token": "MOCK-TOKEN"}, self.config):
            with self.subTest(provider=config["provider"]), patch.object(
                    desktop.providers, "run", return_value='{"status":"ok"}') as run:
                data = {**self.payload, "task": "test", "config": config}
                with self.assertRaises(ValueError):
                    dispatch("preview", {**data, "override":"自由输入"})
                preview = dispatch("preview", data)
                self.assertNotIn("600.25", preview["body"])
                self.assertNotIn(self.company, preview["body"])
                self.assertNotIn("MOCK-TOKEN", str(preview))
                self.assertEqual(bool(preview["prelude"]), bool(config.get("token")))
                with self.assertRaises(ValueError):
                    dispatch("model", {**data, "ticket": preview["ticket"]})
                run.assert_not_called()
                dispatch("model", self.approved(data, preview))
                run.assert_called_once_with(preview["body"], config)

    def test_draft_carries_local_calculations_without_secrets_or_logging(self):
        data = {**self.payload, "task":"draft", "materials":[]}
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), patch.object(
                desktop.providers, "run", return_value='{"分析":{"调查摘要":"仅供虚构演练。"}}') as run:
            preview = dispatch("preview", data)
            self.assertIn("本机测算与提示", preview["body"])
            self.assertNotIn("演练.txt", preview["body"])
            self.assertNotIn(self.company, preview["body"])
            result = dispatch("model", self.approved(data, preview))
            run.assert_called_once_with(preview["body"], self.config)
            self.assertEqual(result["case"]["企业与申请"]["企业名称"], self.company)
            self.assertNotIn(self.config["key"], str(result))
            serve.Handler.log_message(None, "%s", self.account)
        self.assertEqual(output.getvalue(), "")

    def test_browser_host_replaces_nonce_and_consumes_consent_once(self):
        # Exercise host lifecycle without starting a socket or a worker process.
        server = object.__new__(serve.Workbench)
        server.root = ROOT
        server.lock = threading.Lock()
        server.closing = False
        server.pending_preview = None
        server.jobs = set()
        def run(action):
            with patch("serve.subprocess.Popen") as worker:
                job = worker.return_value
                job.returncode = 0
                job.communicate.return_value = (b'{"ok":true}', b'')
                server.execute(json.dumps({"action":action,"payload":{},"hostNonce":"client"}).encode())
                return json.loads(job.communicate.call_args.args[0]).get("hostNonce")
        self.assertIsNone(run("model"))
        first = run("preview")
        self.assertTrue(first)
        self.assertNotEqual(first, "client")
        self.assertEqual(first, run("model"))
        self.assertIsNone(run("model"))
        run("preview")
        run("check")
        self.assertIsNone(run("model"))
        run("preview")
        server.cancel()
        self.assertIsNone(run("model"))
