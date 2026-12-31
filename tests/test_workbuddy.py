import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import io
import json
import os
import tempfile
from unittest import TestCase, main, skipIf
from unittest.mock import patch
import workbuddy as w

class Response(io.BytesIO):
    def __init__(self, body=b"", headers=None):
        if not isinstance(body, bytes):
            body=json.dumps(body).encode()
        super().__init__(body)
        self.headers=headers or {}

class OfflineWorkBuddy(TestCase):
    def test_windows(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            (d/"node.exe").touch()
            (d/"codebuddy.cmd").touch()
            self.assertEqual(w._windows_command([d]),[])
            b=d/"node_modules/@tencent-ai/codebuddy-code"
            b.mkdir(parents=True)
            (b/"main.mjs").touch()
            p=b/"package.json"
            p.write_text(json.dumps({"name":"@tencent-ai/codebuddy-code","bin":{"codebuddy":"./main.mjs"}}))
            self.assertEqual(w._windows_command([d]),[str(d/"node.exe"),str((b/"main.mjs").resolve())])
            (d/"wrong.js").touch()
            p.write_text(json.dumps({"name":"@tencent-ai/codebuddy-code","bin":{"codebuddy":"../../../wrong.js"}}))
            self.assertEqual(w._windows_command([d]),[])
            (d/"codebuddy.exe").touch()
            self.assertEqual(w._windows_command([d]),[str(d/"codebuddy.exe")])
    @skipIf(os.name=="nt" or " " in sys.executable,"requires a POSIX shebang")
    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            fake=d/"codebuddy"
            fake.write_text("#!"+sys.executable+"\n"+"""import json,sys,os
args=sys.argv[1:]
data=sys.stdin.buffer.read().decode()
assert '本案录入' not in repr(args)
assert args[args.index('--tools')+1]==''
assert '--no-session-persistence' in args
assert '--strict-mcp-config' in args
assert 'ARK_API_KEY' not in os.environ
assert os.path.basename(os.getcwd()).startswith('wb-')
assert '--model' in args
print(json.dumps({'result':data}))
""")
            fake.chmod(0o700)
            with patch.dict(os.environ,{"PATH":str(d),"ARK_API_KEY":"sensitive"}):
                self.assertTrue(w.available())
                self.assertEqual(w.run("本案录入\n$demo", {"model":"test-a:1"}),"本案录入\n$demo")
                with self.assertRaises(ValueError):
                    w.run("test",{"model":"--badflag"})
    def test_cloud(self):
        sid="5453534545"
        task={"task_id":sid,"status":"CREATING"}
        url="https://acp.workbuddy.cn/sessions/"+sid
        def chunk(text,kind="agent_message_chunk",session_id=sid):
            return {"method":"session/update","params":{"sessionId":session_id,"update":{"sessionUpdate":kind,"content":{"type":"text","text":text}}}}
        events=[{"id":1,"result":{}},chunk("旧内容"),{"id":2,"result":{}},chunk("忽略",session_id="123"),chunk("忽略","agent_thought_chunk"),chunk("项目"),chunk("回复"),{"id":3,"result":{"stopReason":"end_turn"}}]
        stream=Response(b": comment\n\n"+b"".join(b"data: "+json.dumps(x,ensure_ascii=False).encode()+b"\r\n\r\n" for x in events),{"Acp-Connection-Id":"session-id"})
        requests=[]
        def receive(req,timeout):
            requests.append(req)
            payload=json.loads(req.data) if req.data else None
            if req.full_url.startswith(w._TASKS):
                self.assertEqual(req.get_header("Authorization"),"Bearer oauth")
                if req.get_method()=="POST":
                    self.assertNotIn("sample", str(payload))
                    return Response(task)
                return Response({"code":0,"data":dict(task,link=url,token="ticket")})
            self.assertEqual(req.full_url,url)
            self.assertEqual(req.get_header("Authorization"),"Bearer ticket")
            if req.get_method()=="GET":
                self.assertEqual(req.get_header("Accept"),"text/event-stream")
                return stream
            self.assertEqual(req.get_header("Acp-connection-id"),"session-id")
            if payload["id"]==3:
                self.assertEqual(payload["params"]["prompt"][0]["text"],"sample")
            return Response()
        with patch("workbuddy.urllib.request.OpenerDirector.open",side_effect=receive), patch("workbuddy.time.sleep"):
            self.assertEqual(w.run("sample",{"token":"oauth"}),"项目回复")
        self.assertEqual(len(requests),6)
        self.assertTrue(stream.closed)
    def test_redirection(self):
        with patch("workbuddy._task",return_value={"task_id":"1","link":"https://other.example/api","token":"private-ticket"}),patch("workbuddy._open") as send:
            with self.assertRaises(RuntimeError) as e:
                w.run("sample",{"token":"oauth"})
            send.assert_not_called()
            self.assertNotIn("private-ticket",str(e.exception))
    def test_401(self):
        with patch("workbuddy._open",side_effect=w.urllib.error.HTTPError('https://workbuddy.cn',401,'secret',{},None)):
            with self.assertRaises(RuntimeError) as e:
                w.run("sample",{"token":"oauth"})
            self.assertNotIn('secret',str(e.exception))
    def test_missing(self):
        with patch("workbuddy._locate",return_value=([],"")):
            self.assertFalse(w.available())
            with self.assertRaises(RuntimeError):
                w.run("sample",{})
if __name__=="__main__":
    main()
