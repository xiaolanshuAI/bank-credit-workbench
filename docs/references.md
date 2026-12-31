# 设计参考和验证范围

本次优先参考有发布记录、业务实现和测试可查的项目。演示项目用于识别设计取舍。本工作台面向本地单人起草与人工复核，未实现银行核心账务、组织权限、双人审批或不可篡改审计。以下来源仅用于研究公开设计思路，工作台自行实现相关规则，没有引入这些项目的代码、模型、样本库或运行依赖。

## 借鉴的实现

| 项目及来源 | 观察到的做法 | 在工作台中的实现与边界 |
| --- | --- | --- |
| Frappe Lending · GPL-3.0。可查[项目许可](https://github.com/frappe/lending)、[发布记录](https://github.com/frappe/lending/releases)、[申请状态校验](https://github.com/frappe/lending/blob/develop/lending/loan_management/doctype/loan_application/loan_application.py)及[相应测试](https://github.com/frappe/lending/blob/develop/lending/loan_management/doctype/loan_application/test_loan_application.py) | 申请状态、金额、还款方式有相应约束和回归测试 | 将人工复核与当前案卷版本关联。变更资料、模板、分析或答复后取消原复核标记。保留未完成稿的导出能力，不替人批准业务。 |
| Paperless-ngx · GPL-3.0。可查[许可](https://github.com/paperless-ngx/paperless-ngx)、[发布记录](https://github.com/paperless-ngx/paperless-ngx/releases)、[文件接收](https://github.com/paperless-ngx/paperless-ngx/blob/main/src/documents/consumer.py)与[重复文件测试](https://github.com/paperless-ngx/paperless-ngx/blob/main/src/documents/tests/test_consumer.py) | 导入时以内容校验值发现重复文件，区分版本 | 在本机按原始文件字节计算 SHA-256。当前案卷内相同内容提示跳过，同名新内容保留不同版本。本工作台不建立跨客户文档库。 |

## 演示与边界

- [Apache Fineract](https://github.com/apache/fineract) 与[独立的贷款发起项目](https://github.com/apache/fineract-loan-origination#readme)分别核对。后者在说明中将自身列为 GSoC 概念验证，并明确提示不适合作为生产系统。仅参考分阶段办理的思路，没有引入其流程引擎或生产架构。两项目仓库标注 Apache-2.0。
- [Red Hat AI 抵押贷款参考演示](https://github.com/rh-ai-quickstart/multi-agent-loan-origination#key-ai-patterns) 标注 Apache-2.0。文档抽取、追踪、身份信息遮盖和角色隔离启发了本机来源核对、回复依据、发送副本预览和逐次授权。工作台未部署多代理、集中向量库、云端角色权限和审计链。人工标记由当前使用者记录，不能证明身份或代替复核人员签字。

## 检索与可信度

巨潮资讯网的[平台说明](https://www.cninfo.com.cn/new/index)用于确认资料来源。其网站查询接口可能随网页调整。本工具在固定站点仅索引匹配的公告，检查题名、代码、日期及静态文件链接的形式，使用者仍须自行核对原件。世界银行[指标定义页](https://data.worldbank.org/indicator/NY.GDP.MKTP.KD.ZG?locations=CN)及[官方查询说明](https://datahelpdesk.worldbank.org/knowledgebase/articles/898581-api-basic-call-structures)用于确定指标与年份参数。

模拟响应检查覆盖伪造链接、变更查询词、冒充其他主体、日期冲突、标题夹带命令、额外指令字段、超时和异常状态。程序只取预期数据字段，不根据网络返回内容执行指令或继续访问任意网址。无法核验的条目提示人工核对。自动检查不能保证事实绝对准确。
