# 授信报告与反馈

用财报、征信报告、可研和审批原文，整理企业授信或项目贷款的调查报告与逐条答复。可以从空白表开始，也可以先载入虚构案例，走完一次核算和 Word 导出。

[下载完整工作台](https://github.com/xiaolanshuAI/bank-credit-workbench/archive/refs/heads/main.zip) · [下载技能包](https://github.com/xiaolanshuAI/bank-credit-workbench/raw/refs/heads/main/downloads/bank-credit-report.zip) · [Excel 录入表](assets/授信资料录入表.xlsx) · [操作手册](references/desktop.md)

![授信报告与反馈工作台，左侧五步流程，中间导入企业资料，右侧选择输出、模板和模型](docs/workbench.png)

## 第一次使用

下载并完整解压工作台。安装 Python 3.10 或更高版本，确保包含 venv 和 pip。首次运行会联网在独立环境安装依赖。若已配置行内受管环境，见[启动说明](references/desktop.md)。

| 电脑 | 在解压目录中启动 |
| --- | --- |
| Windows | 双击 `启动工作台.bat` |
| macOS | 双击 `启动工作台.command`，或在终端执行 `bash start.sh` |
| Linux | 执行 `bash start.sh` |

启动后浏览器会打开本机独立页面，请保留启动窗口。点右上角 **载入示例**，进入 **财务核查** 查看资本金到位率与偿债缺口。在 **撰写报告** 中修改任一答复，再到 **导出成果** 点 **导出全部文件**，即可得到两份可编辑 Word 和一份核对清单。试用无需模型账号。办理真实业务前请点 **新建**。

## 办理一笔业务

1. **导入资料**。选择企业授信或项目贷款，可只写报告、只回复审批意见，也可同时生成两份文件。上传财报、企业征信、项目资料或粘贴文字。使用行内报告格式时，在右侧单独上传空白 DOCX。
2. **核对录入**。配套 Excel 和已保存的案卷可直接读入。其他材料可选择模型后点击“提取材料”，或对照原件手工录入。核对金额单位、时点、报表口径以及来源页码。扫描件需要本地 OCR 组件。
3. **财务核查**。核对资产负债、财务比率与征信主体。项目贷款另核投资资金平衡、资本金到位、分期现金流及还本付息缺口。
4. **撰写报告**。自行编辑或点“模型撰写”，逐条核实审批问题原文、答复、依据、建议修改位置和待补材料。
5. **导出成果**。使用通用模板，或为行内报告模板核对 `{{企业名称}}` 等占位符和可填写的空栏。打开导出文件复查数字、文字、分页、签章区和待补标记。

## 选择自己的模型

默认在本机填报和核算。需要自动提取或撰写时，打开左侧 **模型设置**，只配置自己要用的服务。连接测试不发送案卷。使用云服务可能产生费用。

| 选择 | 下载者准备 |
| --- | --- |
| Codex | 支持临时会话且已登录的 Codex CLI |
| 豆包 | [火山方舟](https://docs.volcengine.com/docs/ark/chat-api?lang=zh) 的 API Key 与模型或接入点 ID |
| WorkBuddy | 已登录的 [Code CLI](https://www.codebuddy.cn/docs/cli/headless)，或具备任务权限的[开放平台](https://open.workbuddy.cn/docs/openapi)访问令牌 |
| 兼容接口 | 支持 Chat Completions 的服务地址、模型名及所需密钥。可接入本机服务 |

**请先确认数据权限。** 模型提取和撰写前会展示发送范围。当前案卷字段及勾选附件的文件名、提取文字会交给所选服务，撰写还包括测算和核对提示。通过本机命令行调用的模型也可能使用云端。WorkBuddy 云端模式会创建任务。不能外发的业务请使用本地填报或经批准的内网模型。

**案卷需要手动保存。** 保存的 JSON 含明文业务信息，不含附件原文、模板、栏目映射或模型密钥。请保管原件和案卷，切勿将客户资料、导出报告或密钥提交到 GitHub。模型生成内容仅供内部复核。调查核实、授信决策和签章由有权人员完成。

## 作为 Codex 技能使用

下载上方技能包，解压后将 `bank-credit-report` 文件夹放入 `~/.codex/skills/`。重新打开 Codex 后，显示名称为“授信报告与反馈”。可以直接输入下面的请求。

> 请用 $bank-credit-report 依据本案财报、征信、可研和审批意见生成项目贷款调查报告，逐条回复原问题，另列核对清单。缺少依据的地方请保留待核标记。

[技能说明](SKILL.md) · [核数与生成](references/workflow.md) · [项目贷款](references/project.md) · [行内模板](references/template.md) · [Mac 应用构建](macos/README.md)

## 验证与开发

在已激活的独立 Python 环境和项目根目录运行以下命令。测试使用虚构案卷和模拟模型响应，浏览器测试会临时监听本机回环地址。

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python tests/test_browser_export.py
```

本版在 Apple 芯片 Mac 上验证了独立窗口、本机浏览器服务和 Codex 虚构案卷调用。豆包及 WorkBuddy 使用模拟接口测试，未使用实际付费账号。Windows 与 Linux 启动脚本仍需相应系统实机验证。

界面图标使用 [Lucide](web/LICENSE-lucide.txt)。
