# 授信报告与反馈 · Windows 使用说明

## 打开工作台

这是带 Windows 启动器的 ZIP。运行需要本机已有 Python 3.10 或更高版本，以及满足 [requirements.txt](../requirements.txt) 的依赖。默认下载包不含 Python、依赖包、OCR 语言包或大模型。启动器不会调用软件仓库，也不会自动安装软件或模型。

1. 将整个 ZIP 解压到有读写权限的本机文件夹。不要在压缩包里直接运行。实际业务请使用单位允许的受控目录，避开云同步文件夹。
2. 双击根目录的 `启动工作台.bat`。浏览器会打开临时的 `127.0.0.1` 地址，保留命令窗口，不转发会话地址。工作台无需管理员权限。若单位策略限制批处理文件，请联系管理员核实，或在已批准的环境中直接运行下方命令。
3. 首次使用点 **载入示例**。默认本地填报、核算、规则起草与 Word 导出不需要模型。公开查询和模型调用均为可选外部操作。禁止外发时请勿启动这些操作。完整流程见[工作台说明](../references/desktop.md)。
4. 点击 **保存案卷** 自行保管明文 JSON，另存原件与导出文件。关闭浏览器标签页，在启动窗口按 Ctrl+C 结束。关闭标签页本身不会停止本机服务。

## 指定现有 Python

启动器优先使用 `BANK_CREDIT_PYTHON` 指定的解释器。指定路径不可用时直接停止，避免切换到其他环境。未指定时依次检查解压目录下的 `.venv`、当前激活的 venv 和 Conda、PATH 及常见 Python 安装目录。跳过 WindowsApps 商店别名。请仅使用可信解释器。隔离模式不加载用户级 site-packages，推荐使用已配置的独立虚拟环境。

若有多个 Python，在项目根目录打开 PowerShell，按实际路径设置本次会话。路径填写到 python.exe。

```powershell
$env:BANK_CREDIT_PYTHON = 'D:\CreditTools\venv\Scripts\python.exe'
& $env:BANK_CREDIT_PYTHON -I -B -X utf8 -c "import sys, docx, lxml.etree, openpyxl, PIL.Image, pypdfium2; print(sys.version)"
& '.\启动工作台.bat'
```

也可直接用该解释器运行 `& $env:BANK_CREDIT_PYTHON -I -B -X utf8 .\scripts\serve.py`。若出现缺依赖提示，请先核实是否选错解释器。导入检查不能取代依赖版本核验。使用新版工作台时请核对对应版本的 requirements.txt。

## 中文扫描件

文字版 PDF 优先解析文字层。扫描件和图片仅调用已配置的本机 Tesseract。[微软的系统 OCR 文档](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr?view=winrt-26100)要求桌面应用具有包标识。普通 ZIP 启动器没有该标识，故不依赖 WinRT。Tesseract 需在 PATH 或 `%ProgramFiles%\Tesseract-OCR\` 下可用，语言包包括 `chi_sim` 和 `eng`。可在已配置 PATH 的环境中用 `tesseract --list-langs` 查看现有语言。程序不会代为下载语言包。

识别提示或文字不全时，用本机阅读器打开原件，逐页对照，手工补录或改用文字版 PDF。执照没有可用文字时仍可对照本机预览补正。OCR 软件包大小见[使用手册](../references/desktop.md)。重点复核公司名称、信用代码、正负号、小数点与页码。

## 管理员离线打包

通常直接解压发布包即可。以下步骤供需要重建 ZIP 或在内网准备依赖的管理员使用。请从干净的项目源码目录构建，避免覆盖空白模板和演示案卷。构建脚本采用文件白名单，不扫描业务目录。脚本仅组装 ZIP 并输出 SHA-256，不执行安装。

1. 使用已有的 Python 3.10+ 解释器。若需要随包提供离线依赖，请从单位现成的、经过核验的离线软件库中准备与目标 Windows 架构和 Python 小版本匹配的 wheel 及传递依赖。不要混用 Mac、Linux 或其他 Python 版本的二进制轮子。将经许可可内部分发的文件单独放在一个本机文件夹。仅按文件名筛选不能验证来源、签名或依赖完整性。
2. 在源码根目录打开 PowerShell。按实际路径修改参数。第一条构建普通 ZIP，第二条适用于自备依赖的内部包，二者择一。输出路径必须是新文件。

```powershell
$python = 'D:\CreditTools\venv\Scripts\python.exe'
& '.\windows\build.ps1' -Python $python -OutputPath 'D:\Release\workbench.zip'
& '.\windows\build.ps1' -Python $python -OutputPath 'D:\Release\workbench-internal.zip' -Wheelhouse 'D:\ApprovedWheels'
```

3. 可用 `Get-FileHash -Algorithm SHA256 -LiteralPath 'D:\Release\workbench.zip'` 与构建时生成的摘要核对。依赖包仅用于内部环境，不提交到公开仓库。
4. 如已有配好依赖的环境，直接使用即可。如需评估离线包是否齐全，可在目标机器上用现有支持 dry-run 的 pip 和干净的独立环境，在内部包解压根目录做离线解析检查。以下命令不安装依赖。检查通过后由单位按批准流程配置独立环境，启动器不会自动执行此步骤。

```powershell
& $python -I -B -m pip --isolated --disable-pip-version-check --no-cache-dir install --dry-run --ignore-installed --no-index --only-binary=:all: --find-links .\wheelhouse -r .\requirements.txt
```

## Windows 实机验收

当前构建在 Mac 上核验了打包逻辑。Windows 批处理、PowerShell 构建、Tesseract OCR 和真实浏览器启动仍需按目标机器验证。全程使用虚构资料，断开外网，保留本机回环连接。

1. 把完整 ZIP 解压到包含中文和空格的本地路径。指定一个不存在的解释器，确认启动器给出提示并停止。再指定已准备好的本地解释器，确认启动成功，页面地址为 `127.0.0.1`。
2. 载入示例，进入财务核查。核对资本金到位率 80.00%，修改已到位资本金，再核算并确认比率随之变化。
3. 编辑一条审批答复，记录复核，修改答复后核实标记失效。执行本地规则起草，确认已有人工文字仍保留。导出全部文件，解压并核对两份 Word 和核对清单，确认修改后的答复已写入。
4. 新建案卷，导入一份虚构文字版 PDF 和含中文数字的虚构图片。核查文字和定位。若本机没有 OCR，则核实提示，并对照本机原件手工补充。全程无需选择公开查询或模型。
5. 关闭页面并按 Ctrl+C。确认本机服务已停止，旧会话地址无法再次打开。
