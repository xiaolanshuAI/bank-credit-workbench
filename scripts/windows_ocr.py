"""Use an existing local Windows Tesseract and language files. No MSIX dependency."""
import os
from pathlib import Path
import subprocess
import sys


def _executable():
    if sys.platform!="win32":
        raise ValueError("仅适用于 Windows。")
    places=[os.path.join(os.environ["ProgramFiles"],"Tesseract-OCR")] if os.getenv("ProgramFiles") else []
    places+=os.environ.get("PATH","").split(os.pathsep)
    for raw in places:
        folder=Path(raw.strip('"'))
        if not folder.is_absolute() or folder.drive.startswith("\\"):
            continue
        exe=folder/"tesseract.exe"
        if exe.is_file() and folder.resolve()!=Path.cwd().resolve():
            return str(exe)
    raise ValueError("未找到 Windows 本地 OCR 组件 Tesseract，请检查本机配置或改用文字版 PDF。")


def read(png):
    if not isinstance(png,bytes) or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("请提供 PNG 图像。")
    exe=_executable()
    def run(args, data=b""):
        return subprocess.run([exe,*args],input=data,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=28,check=True,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    try:
        langs=run(["--list-langs"]).splitlines()
        if not {b"chi_sim",b"eng"}.issubset(langs):
            raise ValueError("本机 Tesseract 缺少 chi_sim 或 eng 语言包。可改用文字版 PDF。")
        text=run(["stdin","stdout","-l","chi_sim+eng"],png).decode("utf-8-sig").strip()
    except (OSError,subprocess.SubprocessError,UnicodeError):
        raise ValueError("本机 Tesseract 未完成识别。请对照原件补正或改用文字版 PDF。") from None
    if not text or "\x00" in text:
        raise ValueError("本机 OCR 组件未识别到有效文字，请提供清晰原件。")
    return text
