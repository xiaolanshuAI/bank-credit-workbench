# 构建 Mac 独立窗口

工作台源码包可直接通过根目录 `启动工作台.command` 启动浏览器版。以下步骤仅用于构建自带运行环境的 Apple 芯片 Mac 应用。

## 准备

在 Apple 芯片 Mac 上准备近期的 Xcode 命令行工具和支持 Swift 的 macOS SDK。准备一套干净、可搬移、能从自身目录找到标准库的 arm64 CPython 3.12，包含 lib/python3.12/LICENSE.txt。普通虚拟环境和依赖系统外部 Framework 的 Python 不适合整包搬移。先把根目录 requirements.txt 中的软件包及其依赖装入这套解释器的 site-packages。使用便携发行版时请自行核对其再分发条件及所需许可文件。

在全新解压目录下操作。将下面的解释器路径替换为本机实际路径。构建工具会从该解释器复制精简运行环境，并使用同一套网页、模板、Python 业务逻辑和本机文字识别工具。

```bash
set -eu
PYTHON="/path/to/portable/python/bin/python3"
"$PYTHON" -B macos/make_runtime.py
mkdir ship
cp -R macos/runtime/python web scripts assets ship/
swiftc -O scripts/vision-ocr.swift -o ship/scripts/vision-ocr
bash macos/icon/build.sh "$PWD/ship/AppIcon.icns"
ship/python/bin/python3 -B -c 'import docx, lxml, openpyxl, PIL, pypdfium2, ssl'
bash macos/build.sh ship "授信报告与反馈.app"
codesign --verify --strict --verbose "授信报告与反馈.app"
```

构建使用本机临时签名，未进行 Apple 公证。只能在满足本机安全策略的设备上运行。构建后请检查运行环境的动态库是否可搬移，到目标机器验证载入示例、数字核查和 Word 导出。若面向其他人分发，请先按组织要求签名、公证并验证内含组件。

图标源文件位于 `icon/icon.swift`。应用通过标准输入输出与 Python 子进程通信，无需启动本机 HTTP 服务。`TEST_MODE` 是开发时的自动化测试开关，发行时请保持未设置。
