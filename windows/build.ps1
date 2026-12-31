# Build from a clean checkout using an existing Python, without package installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Python,
    [string]$OutputPath,
    [string]$Wheelhouse
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$exe = Get-Item -LiteralPath $Python -ErrorAction Stop
if ($exe.PSIsContainer -or $exe.Name -ne 'python.exe' -or $exe.FullName -match '\\WindowsApps\\') {
    throw 'Specify the full path to an existing Python 3.10+ python.exe (not a Store alias).'
}
if (-not $OutputPath) { $OutputPath = Join-Path $root 'downloads\bank-credit-workbench-windows.zip' }
$arguments = @($root, $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath))
if ($Wheelhouse) { $arguments += (Get-Item -LiteralPath $Wheelhouse).FullName }

# ASCII here-string also works with Windows PowerShell 5.1 stdin.
$builder = @'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import re
import sys

if sys.version_info < (3,10):
    raise SystemExit("Python 3.10+ required")
root, dest = map(Path,sys.argv[1:3])
prefix = "bank-credit-workbench-windows/"
if dest.suffix.lower() != ".zip" or dest.exists():
    raise SystemExit("Use a new ZIP filename.")
entries = [
    "\u542f\u52a8\u5de5\u4f5c\u53f0.bat", "requirements.txt", "windows/README.md",
    "references/desktop.md", "references/workflow.md", "references/project.md", "references/template.md",
    "web/index.html", "web/style.css", "web/icons.js", "web/app.js", "web/LICENSE-lucide.txt",
    "assets/\u4f01\u4e1a\u6388\u4fe1\u8c03\u67e5\u62a5\u544a\u6a21\u677f.docx",
    "assets/\u5ba1\u6279\u53cd\u9988\u56de\u590d\u6a21\u677f.docx",
    "assets/\u9879\u76ee\u8d37\u6b3e\u8c03\u67e5\u62a5\u544a\u6a21\u677f.docx",
    "assets/\u6388\u4fe1\u8d44\u6599\u5f55\u5165\u8868.xlsx",
    "assets/\u6f14\u793a\u6848\u5377.json",
]
modules = ("company_import credit_import desktop figures fill_docx financial_import intake intake_review license_import "
           "local_draft pdf_pages privacy project providers public_info report requirements_map "
           "review serve sources windows_ocr workbuddy")
entries += ["scripts/"+name+".py" for name in modules.split()]
files = {name: root / name for name in entries}
for name,path in files.items():
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise SystemExit("Missing or linked release file: "+name)

if len(sys.argv)>3:
    folder = Path(sys.argv[3])
    allowed = {"python_docx","lxml","openpyxl","et_xmlfile","pillow","pypdfium2","typing_extensions"}
    wheels = sorted(folder.glob("*.whl"))
    if not wheels:
        raise SystemExit("Supply a directory of pre-approved wheels.")
    for wheel in wheels:
        if (wheel.is_symlink() or not wheel.is_file() or wheel.name.split("-")[0].lower() not in allowed
                or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",wheel.name)):
            raise SystemExit("Unexpected offline wheel. Check the dependency list.")
        files["wheelhouse/"+wheel.name] = wheel

dest.parent.mkdir(parents=True,exist_ok=True)
with ZipFile(dest,"x",ZIP_DEFLATED,compresslevel=9) as archive:
    for name,path in files.items():
        archive.write(path,prefix+name)
with ZipFile(dest) as archive:
    if archive.testzip() is not None or set(archive.namelist())!={prefix+n for n in files}:
        raise SystemExit("ZIP verification failed.")
print("ZIP:",dest)
print("SHA-256:",hashlib.sha256(dest.read_bytes()).hexdigest())
'@
$builder | & $exe.FullName -I -B -X utf8 - @arguments
if ($LASTEXITCODE -ne 0) { throw "Build failed ($LASTEXITCODE)." }
