@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
py -3 -I -B -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -I -B -X utf8 scripts\serve.py --setup
    goto finish
)
python -I -B -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    python -I -B -X utf8 scripts\serve.py --setup
    goto finish
)
echo 请先安装 Python 3.10 或更高版本，并选择将 Python 加入 PATH。
popd
pause
exit /b 1
:finish
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" pause
exit /b %rc%
