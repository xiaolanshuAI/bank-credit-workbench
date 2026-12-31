"""Exercise the exact ZIP builder and packaged local worker, without running Windows shells."""
import base64
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PS = (ROOT / "windows" / "build.ps1").read_text(encoding="ascii")
BUILDER = PS.split("$builder = @'\n",1)[1].split("\n'@",1)[0]
RUNTIME = [sys.executable,"-I","-B","-X","utf8"]


class WindowsRelease(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "授信 测试包"
        self.folder.mkdir()
        self.zip = self.folder / "离线.zip"

    def package(self,*args):
        return subprocess.run([*RUNTIME,"-",str(ROOT),str(self.zip),*map(str,args)],
                              input=BUILDER.encode("ascii"),capture_output=True,timeout=40)

    def test_launcher_probes_prepared_python_only(self):
        launcher = (ROOT/"启动工作台.bat").read_text(encoding="utf-8")
        self.assertTrue(launcher.startswith("@echo off"))
        self.assertIn('pushd "%~dp0"',launcher)
        self.assertIn("BANK_CREDIT_PYTHON",launcher)
        self.assertIn(r".venv\Scripts\python.exe",launcher)
        self.assertIn("WindowsApps",launcher)
        self.assertIn(r'"%candidate%" -I -B -X utf8 scripts\serve.py',launcher)
        self.assertNotRegex(launcher.lower(),r"\b(pip|curl|wget|winget|msiexec|invoke-webrequest)\b|https?://")
        probe = re.search(r'-c "([^"]+)"',launcher)[1]
        subprocess.run([*RUNTIME,"-c",probe],check=True,timeout=20)

    def test_archive_allowlist_and_local_fictional_export(self):
        build = self.package()
        self.assertEqual(build.returncode,0,build.stderr.decode())
        self.assertIn(b"SHA-256:",build.stdout)
        with ZipFile(self.zip) as archive:
            self.assertIsNone(archive.testzip())
            files = {s.removeprefix("bank-credit-workbench-windows/") for s in archive.namelist()}
            expected = {"启动工作台.bat","requirements.txt","windows/README.md"}
            for folder,pattern in (("scripts","*.py"),("web","*"),("references","*.md"),("assets","*")):
                expected.update(p.relative_to(ROOT).as_posix() for p in (ROOT/folder).glob(pattern)
                                if p.is_file() and not p.name.startswith("."))
            self.assertEqual(files,expected)
            self.assertTrue({"scripts/intake_review.py","scripts/license_import.py","scripts/windows_ocr.py"}<=files)
            archive.extractall(self.folder)
        worker = self.folder/"bank-credit-workbench-windows"/"scripts"/"desktop.py"
        def call(action,**payload):
            request = json.dumps({"action":action,"payload":payload}).encode()
            result = subprocess.run([sys.executable,"-B","-X","utf8",str(worker)],
                                    cwd=worker.parent.parent,input=request,capture_output=True,timeout=25)
            self.assertEqual(result.returncode,0,result.stderr.decode())
            body = json.loads(result.stdout)
            self.assertTrue(body["ok"],body.get("error"))
            return body["result"]
        case = call("example")
        files = call("export",case=case,type="project",mode="both")["files"]
        docs = [f for f in files if f["name"].endswith(".docx")]
        self.assertEqual(len(docs),2)
        for doc in docs:
            with ZipFile(io.BytesIO(base64.b64decode(doc["data"]))) as word:
                self.assertIsNone(word.testzip())
        self.assertNotEqual(self.package().returncode,0)

    def test_opt_in_wheel_storage_does_not_copy_other_files(self):
        wheels = self.folder/"本地包"
        wheels.mkdir()
        name = "openpyxl-3.1.5-py2.py3-none-any.whl"
        (wheels/name).write_bytes(b"fixture for file selection only")
        (wheels/"sample.json").write_bytes(b"do not package")
        unknown = wheels/"unknown-0.0-py3-none-any.whl"
        unknown.write_bytes(b"fixture")
        self.assertNotEqual(self.package(wheels).returncode,0)
        self.assertFalse(self.zip.exists())
        unknown.rename(wheels/"ignored.txt")
        self.assertEqual(self.package(wheels).returncode,0)
        with ZipFile(self.zip) as archive:
            self.assertEqual([p.split("/")[-1] for p in archive.namelist() if "/wheelhouse/" in p],[name])
