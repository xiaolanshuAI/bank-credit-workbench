"""Run exercise of demo data through the same local API as the browser."""
import io, json, threading, http.client, base64, zipfile, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import serve


def test_browser_export():
    with serve.Workbench() as s:
        threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
        def action(kind, **payload):
            c=http.client.HTTPConnection(*s.server_address, timeout=20)
            c.request("POST","/api",json.dumps({"action":kind,"payload":payload}).encode(),{"Content-Type":"application/json","Origin":s.origin,"X-Session-Key":s.key})
            resp=c.getresponse()
            data=json.loads(resp.read())
            c.close()
            assert data.get('ok') is True, (kind,data.get('error'))
            return data["result"]
        try:
            assert action('boot')['schema']['企业与申请']
            example=action("example")
            base=dict(case=example, type="project", mode="both")
            check=action("check",**base)
            assert check['project'] and check['count']==3 and len(check['rows'])==4
            assert check["fields"]["资本金到位率"]=="80.00%"
            export=action("export",**base)
            assert len(export["files"])==3
            zipped=action("zip",files=export['files'])
            archive=zipfile.ZipFile(io.BytesIO(base64.b64decode(zipped["data"])))
            assert archive.testzip() is None and len(archive.namelist())==3
            print('Real integration OK',archive.namelist())
            book=action("xlsx")
            assert base64.b64decode(book['data'])[:2]==b'PK'
        finally:
            s.shutdown()


if __name__ == "__main__":
    test_browser_export()
