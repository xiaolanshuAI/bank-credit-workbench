@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if not exist "scripts\serve.py" goto incomplete
if not exist "web\index.html" goto incomplete
if not exist "requirements.txt" goto incomplete
if defined BANK_CREDIT_PYTHON (
    set "candidate=%BANK_CREDIT_PYTHON%"
    call :probe
    if not errorlevel 1 goto start
    echo 指定的 BANK_CREDIT_PYTHON 不可用。请核对 python.exe 路径、版本和依赖。
    goto problem
)
set "candidate=%~dp0.venv\Scripts\python.exe"
call :probe
if not errorlevel 1 goto start
if defined VIRTUAL_ENV (
    set "candidate=%VIRTUAL_ENV%\Scripts\python.exe"
    call :probe
    if not errorlevel 1 goto start
)
if defined CONDA_PREFIX (
    set "candidate=%CONDA_PREFIX%\python.exe"
    call :probe
    if not errorlevel 1 goto start
)
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python.exe 2^>nul') do (
    set "candidate=%%P"
    call :probe
    if not errorlevel 1 goto start
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%LOCALAPPDATA%\Python\pythoncore-3*" "%ProgramFiles%\Python3*") do (
    set "candidate=%%~fD\python.exe"
    call :probe
    if not errorlevel 1 goto start
)
echo 未找到已配好 requirements.txt 所列依赖的 Python 3.10 或更高版本。
echo 本程序不会自动下载安装。请使用已备妥的本机环境，详见 windows\README.md。
goto problem

:probe
if not defined candidate exit /b 1
if not exist "%candidate%" exit /b 1
if /i not "%candidate:\WindowsApps\=%"=="%candidate%" exit /b 1
"%candidate%" -I -B -X utf8 -c "import sys; sys.version_info >= (3,10) or sys.exit(1); import docx, lxml.etree, openpyxl, PIL.Image, pypdfium2" >nul 2>&1
exit /b %errorlevel%

:start
"%candidate%" -I -B -X utf8 scripts\serve.py
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" pause
exit /b %rc%

:incomplete
echo 启动文件不完整。请先将整个 ZIP 解压到本地文件夹，再双击启动工作台。
:problem
popd
pause
exit /b 1
