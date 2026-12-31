"""Prepare a portable, minimal arm64 interpreter for the desktop resources."""
from pathlib import Path
import shutil
import sys
src=Path(sys.prefix)
dest=Path(__file__).resolve().parent/'runtime'/'python'
lib=Path('lib')/('python%d.%d'%sys.version_info[:2])
if not (src/lib/'LICENSE.txt').is_file() or not (src/lib/'site-packages'/'pypdfium2_raw').is_dir():
    raise SystemExit('Run with the packaged CPython 3.12 interpreter.')
def clone(source,target):
    if source.is_dir():
        shutil.copytree(source,target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo','.DS_Store','*.a','*.o'))
    else:
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
clone(src/'bin/python3',dest/'bin/python3')
for item in (src/lib).iterdir():
    if item.name.startswith(('site-packages','__pycache__','idlelib','turtledemo','tkinter','tk','test','ensurepip','venv','config-','__hello__','__phello__','turtle.py','lib-dynload')): continue
    clone(item,dest/lib/item.name)
for item in (src/lib/'lib-dynload').glob('*.so'):
    if item.name.startswith(('_tkinter','_test','xxlimited')): continue
    clone(item,dest/lib/'lib-dynload'/item.name)
packages=['lxml','python_docx','docx','et_xmlfile','openpyxl','PIL','pillow','certifi','pypdfium2','pypdfium2_raw','pypdfium2_cfg','typing_extensions','pypdf','pdf2image']
for item in (src/lib/'site-packages').iterdir():
    if item.name.split('-')[0].split('.')[0] in packages:
        clone(item,dest/lib/'site-packages'/item.name)
print(dest)
