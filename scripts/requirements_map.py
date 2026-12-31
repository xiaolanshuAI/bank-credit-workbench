"""Recognise credit report structure locally. Only allow-listed labels leave this module."""
import re
import unicodedata

if __package__:
    from . import intake
else:
    import intake


BASIC, CREDIT, FIN = "企业与申请", "企业征信", "财务数据"
PROJECT, FLOW, FEEDBACK, ANALYSIS = "项目贷款", "项目现金流", "审批反馈", "分析"
_SCHEMA = {**intake.GROUPS, **intake.LISTS, ANALYSIS: intake.NARRATIVE}


def _clean(value):
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    return re.sub(r"[\s\u200b-\u200f\ufeff\ufffc]+", "", unicodedata.normalize("NFKC", str(value)))


def _entered(value):
    s = _clean(value)
    if "{{" in s or "}}" in s:
        return False
    token = re.sub(r"[\W_]+", "", s.casefold())
    return token not in {"", "na", "null", "none", "tbd", "todo", "nan", "未知", "不详", "缺失",
                         "未填", "未填写", "未核实", "未确认", "未录入", "待定", "未获取"} and not token.startswith(
        ("待补", "待核", "待填", "待确认", "待完善", "待提供", "待查", "待回复", "待答复",
         "未提供", "尚未提供", "暂未提供", "尚待核", "请补充", "请填写")
    )


def satisfied(c, group, key):
    """Check presence, never correctness. Empty rows are ignored, zero is data."""
    if key not in _SCHEMA.get(group, ()):
        return False
    data = c.get(group)
    if group not in intake.LISTS:
        return isinstance(data, dict) and _entered(data.get(key))
    active = [row for row in data if isinstance(row, dict) and
              any(_clean(row.get(k)) for k in _SCHEMA[group])] if isinstance(data, list) else []
    return bool(active) and all(_entered(row.get(key)) for row in active)


# Each rule supplies the canonical field name, an evidence prompt and optional synonyms.
_RULES = {
    BASIC: """
企业名称 营业执照或登记信息中的企业全称 客户名称 客户全称 借款企业名称 借款人全称 借款人名称 借款人 申请人 申请人名称 申请企业名称 授信申请人 公司名称 企业全称 单位名称 授信主体 借款主体 授信客户名称
统一社会信用代码 营业执照及统一社会信用代码 信用代码 社会信用代码 统一信用代码 统一社会信用编码
报告基准日 本次调查的报告基准日期 基准日 调查基准日 授信基准日
成立日期 登记信息中的成立日期 成立时间 设立日期 注册日期
注册资本 营业执照或章程中的注册资本 注册资金 注册资本金
股权结构与实际控制人 公司章程、股东名册和实际控制关系图 股权结构 股东情况 股东构成 实际控制人 实控人 股权与实控人 股权结构及实际控制人 控股股东
主营业务 主营产品及服务说明、主要业务合同 主营业务情况 主营产品 主要业务 经营范围及主营业务
上下游及结算方式 主要客户、供应商清单及结算合同 上下游及结算 上下游情况 主要客户及供应商 结算方式
申请品种 申请书载明的授信或贷款品种 授信品种 贷款品种 业务品种 融资品种 授信类型 贷款种类
申请金额 本次授信申请书及申请金额、币种和单位 授信金额 授信额度 申请额度 贷款金额 贷款额度 申请授信额度 申请授信金额 申请贷款金额 拟授信额度 本次申请金额 申请总额 融资金额
期限 申请书及贷款或授信期限 授信期限 贷款期限 申请期限 借款期限 融资期限
资金用途 用款计划、用途说明及对应交易合同 贷款用途 借款用途 授信用途 具体用途 用途 融资用途
还款来源 还款来源说明、回款合同及收款记录 第一还款来源 偿债来源 还款资金来源 还款来源分析
担保方式及详情 担保方案、保证人资料或抵质押权属和估值材料 担保方式 担保情况 担保措施 担保安排 增信方式 抵质押物 抵押物 担保人 担保条件 第二还款来源
存量授信及用信 本行及他行授信批复、用信余额和敞口明细 存量授信与用信 存量授信 用信情况 现有授信 授信及用信情况 本行授信情况 他行授信情况 银行融资情况
本次业务背景 业务背景说明和融资需求测算 业务背景 融资背景 业务申请背景 贷款背景
其他说明 其他与本次调查相关的说明及佐证
""",
    CREDIT: """
报告主体 企业信用报告首页的查询主体 征信主体 征信报告主体
报告日期 企业信用报告出具日期 征信日期 征信报告日期 查询日期 信用报告日期
金额单位 信用报告金额单位 征信金额单位
未结清信贷余额 企业信用报告未结清信贷交易明细 未结清余额 未结清贷款余额 未结清信贷总额 信贷余额
授信总额 企业信用报告授信协议汇总页 征信授信总额
当前逾期金额 当前逾期交易明细及金额 当前逾期 逾期金额 逾期余额
历史逾期及结清情况 历史逾期记录与结清凭证 逾期与结清 历史逾期 逾期记录 历史逾期情况
关注及不良类情况 关注及不良信贷记录和情况说明 关注及不良 不良记录 五级分类
相关还款责任余额 相关还款责任汇总及明细 相关还款责任
对外担保明细 对外担保合同、余额及被担保人明细 对外担保 对外担保情况 或有负债
查询记录及统计期间 查询记录明细及覆盖期间 查询记录 查询次数
异常情况说明 异常、异议记录和佐证 异常及异议 征信异常说明
报告范围与完整性 企业信用报告完整页及覆盖范围说明 资料范围 征信范围
""",
    FIN: """
期末日期 各期报表截止日期及对应报表 期末 报表日期 报表截止日
期间起始日 各期利润表和现金流量表起始日期 期初 期间开始日
报表口径 各期合并范围或单体报表说明 口径 合并范围
金额单位 各期财务报表列示的金额单位 报表单位 财务金额单位
来源文件及页码 各期报表名称、页码或工作表位置 财务来源
资产总额 各期资产负债表资产总计 资产 总资产 资产总计
负债总额 各期资产负债表负债合计 负债 总负债 负债合计
所有者权益 各期资产负债表所有者权益合计 权益 净资产 所有者权益合计 股东权益
流动资产 各期资产负债表流动资产合计 流资 流动资产合计
流动负债 各期资产负债表流动负债合计 流负 流动负债合计
货币资金 各期货币资金余额和银行对账资料 货币
应收账款 各期应收账款明细及账龄表 应收 应收帐款
存货 各期存货明细及盘点记录
短期借款 各期短期借款明细 短借
长期借款 各期长期借款明细 长借
营业收入 各期利润表营业收入及销售明细 营收 营业总收入 销售收入 主营业务收入
营业成本 各期利润表营业成本及成本明细 成本 主营业务成本
净利润 各期利润表净利润 净利 税后利润
经营活动现金流量净额 各期现金流量表经营活动现金流净额 经营净流 经营净现金流 经营性现金流 经营活动现金流净额 经营活动产生的现金流量净额
其中受限货币资金 受限资金明细及相关协议 受限 受限资金 受限货币资金
应付账款 各期应付账款明细及账龄表 应付 应付帐款
""",
    PROJECT: """
项目名称 立项批复或备案文件中的项目名称 建设项目名称
建设主体 建设单位主体证明和授权文件 建设单位 项目单位 项目法人 项目主体
建设地点与内容 可研报告中的建设地点、规模与内容 建设地点 项目地点 建设内容 地点及建设内容 项目建设内容 建设规模
建设起止与投产计划 建设进度表及投产计划 建设及投产计划 建设期 建设周期 投产计划
项目总投资 可研报告及项目总投资概算明细 总投资 项目投资总额 总投资额 投资总额
计划资本金 项目资本金计划和股东出资承诺 项目资本金 资本金 拟投入资本金 资本金金额
已到位资本金 验资材料、实缴凭证及资本金入账流水 到位资本金 资本金到位金额 已投入资本金 实际到位资本金
拟用本笔贷款 项目资金筹措方案中的本次贷款金额 本笔贷款 项目贷款金额 拟申请项目贷款
其他资金 其他资金来源及金额明细 其他融资
累计完成投资 投资完成明细、工程计量及支付凭证 已完成投资 已投资金额
审批及备案 立项、核准或备案文件 项目审批 立项批复 立项审批 立项 备案 项目备案
用地及规划 用地权属、规划及建设手续 用地手续 规划许可 土地手续
环评与其他许可 环评资料和相关许可文件 环评 环评批复 环保手续
工程进度与合同 工程进度报告、施工合同及付款记录 工程进度 项目进度 建设进度 施工合同
收入成本与测算依据 可研报告、收入及成本预测和测算假设 测算依据 收入成本预测
提款与还款安排 分期提款及还本付息计划 提款与还款 还款计划 还本付息计划 提款计划
项目增信措施 项目担保、增信合同及落实情况 项目增信
其他资金落实情况 其他融资协议和资金到位证明 其他资金到位情况
""",
    FLOW: """
期间 各期现金流测算起止期间 期 测算期
可用于还本付息的现金流 各期可偿债现金流测算表及依据 流 可偿债现金流 可用于偿债的现金流
期初贷款余额 各期期初贷款余额及贷款台账 初 期初余额
本期提款 各期贷款提款计划及凭证 提 提款额
应还本金 各期应还本金计划 本 还本金额
应付利息 各期利息测算依据及付息安排 息 付息金额
依据文件及定位 分期测算依据、工作表和单元格位置 现金流来源
说明 各期测算假设及差异说明 测算说明
""",
    FEEDBACK: """
原编号 原审批意见的条目编号 反馈编号 问题编号
问题原文 审批部门反馈原文及附件 反馈问题 审批意见原文 反馈意见 审批问题 反馈概况
已补充事实或说明 逐条补充的事实及说明 补充说明
依据文件及定位 每项答复的依据文件及页码 依据及定位 答复依据
报告修改位置 对应修改章节及页码 修改位置
答复 逐项答复草稿及经办人复核意见 回复 答复内容 回复内容
待补材料 尚缺材料清单或明确无需补件的说明 待补资料
""",
    ANALYSIS: """
调查摘要 本次调查要点、申请方案及依据 摘要
经营分析 经营情况说明、业务合同与经营数据分析 经营情况分析
财务分析 财务报表、重大科目变动原因及分析 财务状况分析
征信分析 企业信用报告、异常事项说明和分析 征信情况分析
还款与担保分析 还款能力测算、担保能力与担保落实分析 偿债与担保分析
风险及建议 主要风险、缓释措施及调查人员意见 调查意见 调查结论 授信建议 风险分析 风险提示 风险及对策 风险分析及防范措施 综合评价
项目可行性 项目可研报告、关键假设及可行性分析 项目可行性分析
项目风险及建议 项目风险、应对措施和调查意见 项目风险 项目风险分析
""",
}

_MATERIAL = {}
_FIELDS = {}
for _group, _rules in _RULES.items():
    for _line in _rules.strip().splitlines():
        _key, _material, *_names = _line.split()
        _MATERIAL[_group, _key] = _material
        for _name in [_key, *_names]:
            _FIELDS.setdefault(_name, []).append((_group, _key))


def _keys(group, names):
    return [(group, key) for key in names.split()]


_ID = _keys(BASIC, "企业名称 统一社会信用代码 成立日期 注册资本 股权结构与实际控制人 主营业务")
_REQUEST = _keys(BASIC, "申请品种 申请金额 期限 资金用途 本次业务背景")
_BUSINESS = _keys(BASIC, "主营业务 上下游及结算方式") + [(ANALYSIS, "经营分析")]
_GUARANTEE = _keys(BASIC, "还款来源 担保方式及详情") + [(ANALYSIS, "还款与担保分析")]
_FINANCE = _keys(FIN, "期末日期 期间起始日 报表口径 金额单位 来源文件及页码 资产总额 负债总额 所有者权益 营业收入 净利润 经营活动现金流量净额")
_CREDIT = _keys(CREDIT, "报告主体 报告日期 金额单位 报告范围与完整性 未结清信贷余额 授信总额 当前逾期金额 历史逾期及结清情况 关注及不良类情况 对外担保明细")
_BUILD = _keys(PROJECT, "项目名称 建设主体 建设地点与内容 建设起止与投产计划 工程进度与合同")
_APPROVALS = _keys(PROJECT, "审批及备案 用地及规划 环评与其他许可")
_CAPITAL = _keys(PROJECT, "项目总投资 计划资本金 已到位资本金 拟用本笔贷款 其他资金 其他资金落实情况")
_CASH = _keys(FLOW, "期间 可用于还本付息的现金流 期初贷款余额 本期提款 应还本金 应付利息 依据文件及定位")
_SECTIONS = {}


def _section(names, entries):
    for name in names.split():
        _SECTIONS[name] = entries


_section("企业基本情况 申请人基本情况 企业概况 基本情况 基本信息 企业基本信息 客户基本情况 借款人基本情况 客户概况 借款人概况 申请人概况 公司概况 公司基本情况 授信主体基本情况 主体概况 借款企业基本情况 授信申请人基本情况 借款人基本信息 借款申请人基本情况 客户基本信息", _ID)
_section("股东及实际控制人 股权及实际控制人 股权结构及关联关系", [(BASIC, "股权结构与实际控制人")])
_section("授信申请 融资需求 申请情况 申请事项 申请方案 授信申请情况 授信方案 本次授信方案 贷款申请 贷款方案 本次申请情况", _REQUEST)
_section("授信申请与经营背景", _REQUEST + _BUSINESS)
_section("生产经营情况 经营状况 经营情况 主营业务及经营情况 经营分析 企业经营情况 业务经营情况 生产经营分析 经营及管理情况", _BUSINESS)
_section("还款来源与担保安排 还款来源及担保措施 还款与担保分析 还款及担保情况 还款来源及担保方式 还款来源与担保", _GUARANTEE)
_section("担保情况分析 担保分析 担保方案 担保及增信措施 抵质押情况", [(BASIC, "担保方式及详情"), (ANALYSIS, "还款与担保分析")])
_section("企业征信 征信情况 信用情况 征信分析 征信报告 征信记录 企业征信情况 资信情况 企业征信及或有负债 企业信用报告 借款人征信情况 信用状况", _CREDIT + [(ANALYSIS, "征信分析")])
_section("财务状况 财务情况 财务数据 主要财务指标 财务指标 财务报表 财务分析 财务状况分析 财务报表分析 财务状况与偿债能力 企业财务状况 借款人财务状况 近三年及一期财务数据 财务情况分析 企业财务分析 财务状况及分析 主要财务数据", _FINANCE + [(ANALYSIS, "财务分析")])
_section("偿债能力 偿债能力分析 偿债能力测算", _keys(FIN, "资产总额 负债总额 流动资产 流动负债 经营活动现金流量净额") + [(BASIC, "还款来源")])
_section("盈利能力 盈利能力分析 损益情况", _keys(FIN, "营业收入 营业成本 净利润"))
_section("资产负债情况 资产负债表", _keys(FIN, "资产总额 负债总额 所有者权益 流动资产 流动负债"))
_section("现金流分析 现金流量分析 现金流量表", [(FIN, "经营活动现金流量净额")])
_section("主要风险与调查意见 主要风险 风险分析及防控措施 风险与建议 风险分析及授信建议 风险防范措施 综合评价及建议 调查结论及建议", [(ANALYSIS, "风险及建议")])
_section("项目基本情况 项目概况 项目情况 建设项目概况 项目建设情况 项目建设内容及进度", _BUILD)
_section("项目建设与审批进展 项目建设及审批情况", _BUILD + _APPROVALS)
_section("合规性分析 项目合规性 项目手续 项目审批情况 项目合规性分析 项目前期手续 立项及审批情况 项目审批及合规性", _APPROVALS)
_section("投资与资金来源 资金来源 投资概算 资金筹措 项目投资及资金筹措 资金筹措方案 投资估算与资金筹措 总投资及资金来源 投资及资金来源 筹资分析", _CAPITAL)
_section("资本金到位情况 项目资本金落实情况", _keys(PROJECT, "计划资本金 已到位资本金"))
_section("项目现金流 项目现金流分析 项目现金流与本息偿付 项目偿债能力分析 项目还款来源 项目现金流测算 偿债分析 还本付息测算", _CASH + _keys(PROJECT, "收入成本与测算依据 提款与还款安排"))
_section("项目可行性分析 项目效益分析 项目经济效益分析", [(PROJECT, "收入成本与测算依据"), (ANALYSIS, "项目可行性")])
_section("审批反馈 审批反馈回复 反馈回复 审批意见回复 审批意见及回复 审批反馈意见 审批意见", _keys(FEEDBACK, "原编号 问题原文 已补充事实或说明 依据文件及定位 答复 待补材料"))

# Values computed by the report generator are traced back to their input fields.
_DERIVED = {}
for _titles, _entries in [
    ("资产负债率 负债率", _keys(FIN, "负债总额 资产总额")),
    ("流动比率 流比", _keys(FIN, "流动资产 流动负债")),
    ("毛利率", _keys(FIN, "营业收入 营业成本")),
    ("净利率", _keys(FIN, "营业收入 净利润")),
    ("收入同比 营业收入同比", _keys(FIN, "期间起始日 期末日期 营业收入")),
    ("计划资本金占比 资本金比例 资本金占比", _keys(PROJECT, "计划资本金 项目总投资")),
    ("资本金到位率", _keys(PROJECT, "已到位资本金 计划资本金")),
    ("计划资金差额", _keys(PROJECT, "项目总投资 计划资本金 拟用本笔贷款 其他资金")),
    ("期末余额 末", _keys(FLOW, "期初贷款余额 本期提款 应还本金")),
    ("本息合计 和", _keys(FLOW, "应还本金 应付利息")),
    ("备付率 偿债备付率 DSCR 倍", _keys(FLOW, "可用于还本付息的现金流 应还本金 应付利息")),
]:
    for _title in _titles.split():
        _DERIVED[_title] = _entries

_TOKEN = re.compile(r"\{\{([^{}\r\n\t\ufffc]+)\}\}")
_NUMBERED = re.compile(r"^(?:第[一二三四五六七八九十百〇零0-9]+[章节部分]+|[一二三四五六七八九十百]+[.、)]|"
                       r"\([一二三四五六七八九十百0-9]+\)|\d+(?:\.\d+)+(?=[^\d.])|\d+(?:\.\d+)*[、.)])")
_UNIT = re.compile(r"\((?:单位[:：]?)?(?:人民币)?(?:亿元|万元|千元|元|个月|月|年|倍|%|含税|不含税)\)$")
_HEADING = re.compile(r"(?:概况|基本情况|情况|分析|建议|方案|评估|调查|意见|措施|安排|说明|测算|审查|评价|风险)$")
_CELL = re.compile(r"t(\d+)r(\d+)c(\d+)$")
_INDEX = re.compile(r"^(?:第?\d+期|第?\d+年(?:度)?|第?\d+[_、.]|[上本前]年(?:度)?|最近一期)")
_IGNORE = {"申请来源", "项目来源", "征信来源", "企业授信调查报告", "项目贷款调查报告", "授信审批反馈回复"}
# Common bank-specific fields without a dedicated intake key. Use a prewritten
# prompt and ask the user to choose the destination instead of conflating fields.
_EXTRA = {
    "法定代表人": "营业执照及法定代表人登记信息",
    "注册地址": "营业执照载明的注册地址",
    "经营地址": "实际经营场所证明、产权或租赁材料",
    "实收资本": "股东实缴出资凭证、验资资料及财务明细",
    "所属行业": "企业主营业务、行业分类及分类依据",
    "行业分析": "行业数据、竞争格局和经营环境资料",
    "关联交易": "关联关系图、关联交易明细和交易合同",
    "纳税情况": "纳税申报表、完税凭证及欠税说明",
    "涉诉情况": "诉讼、仲裁和执行资料及后续影响说明",
    "授信利率": "定价方案及申请利率依据",
    "贷款利率": "贷款定价方案及利率依据",
    "授信条件": "拟定授信条件及落实依据",
    "贷后管理": "贷后检查计划和监测要求",
}


def _lookup(name, context, heading, project, feedback):
    """Return only canonical keys. No input text may be used as a display label."""
    clean = _UNIT.sub("", _clean(name).strip("：:【】[]*＿_")).strip("：:")
    if not clean or clean in _IGNORE:
        return [], False
    for group in _SCHEMA:
        if clean.startswith(group):
            prefix = re.match(re.escape(group) + r"(?:\[\d+\])?[./:·_-]", clean)
            if prefix:
                clean, context = clean[prefix.end():], group
                break
    clean = _INDEX.sub("", clean)
    if clean not in _FIELDS:
        clean = re.sub(r"(?:第?\d+期|\d+)$", "", clean)
    if clean in _DERIVED:
        return _DERIVED[clean], False
    if clean in _SECTIONS and (heading or clean not in _FIELDS):
        return _SECTIONS[clean], False
    if clean == "金额单位" and context in (PROJECT, FLOW):
        return [], False
    options = _FIELDS.get(clean)
    if options:
        if len(options) == 1:
            return options, False
        if (context, clean) in options:
            return [(context, clean)], False
        if clean == "金额单位":
            return [(FIN, clean)], True
        return [(FEEDBACK if not project or feedback else FLOW, clean)], project
    if clean == "名称":
        return [(PROJECT, "项目名称") if context == PROJECT else (BASIC, "企业名称")], True
    # Combined section names can be recognised without retaining any unknown words.
    if heading:
        parts = re.split("[及与、和/]", clean)
        if len(parts) > 1:
            nodes = [_SECTIONS.get(x) or _FIELDS.get(x) for x in parts]
            if all(nodes):
                return [field for node in nodes for field in node], True
    return None, True


def plan(inventory, c, project):
    """Return all recognised requirements in document order, including filled ones.

    Clients can recalculate satisfied() as the user edits the case. Nothing in the
    source document, even a placeholder or a filename, is trusted as display text.
    """
    rows, seen, unknown = [], {}, set()
    context = ""
    feedback = any(isinstance(q, dict) and _clean(q.get("问题原文")) for q in c.get(FEEDBACK, []))

    def add(entries, uncertain):
        nonlocal context
        for pair in entries:
            group, key = pair
            if not project and (group in (PROJECT, FLOW) or group == ANALYSIS and key.startswith("项目")):
                continue
            if group != ANALYSIS:
                context = group
            if pair in seen:
                if not uncertain:
                    seen[pair]["uncertain"] = False
                continue
            label = f"{group} · {key}" if len(_FIELDS[key]) > 1 else key
            row = dict(label=label, group=group, key=key, material=_MATERIAL[pair], uncertain=uncertain)
            seen[pair] = row
            rows.append(row)

    def pending(kind, marker):
        if (kind, marker) in unknown:
            return
        unknown.add((kind, marker))
        rows.append(dict(label=f"第{len(unknown)}个待确认{kind}", group="", key="",
                         material="请对照原文确认此处所需资料并手动指定对应栏目", uncertain=True))

    def process(name, chapter):
        canonical = _clean(name).strip(":【】_*")
        if canonical in _EXTRA:
            if canonical not in seen:
                seen[canonical] = True
                # Select the constant from the allow-list, never the original string.
                label = next(x for x in _EXTRA if x == canonical)
                rows.append(dict(label=label, group="", key="", material=_EXTRA[label], uncertain=True))
            return True
        matches, uncertain = _lookup(name, context, chapter, project, feedback)
        if matches is None:
            return False
        add(matches, uncertain)
        return True

    for pos, item in enumerate(inventory):
        text = str(item.get("text") or "")
        names = item.get("fields") or _TOKEN.findall(text)
        cell = _CELL.fullmatch(str(item.get("cell", "")))
        # Don't inspect the value after a colon. Never treat the value cell itself
        # as a source for the new case, even in historical reports.
        for line in text.splitlines():
            if not line.strip():
                continue
            short = _clean(re.sub(r"^\s*(\d{1,2})\s+(?=[\u4e00-\u9fff])", r"\1、", line[:180]))
            numbered = _NUMBERED.match(short)
            if numbered:
                short = short[numbered.end():].lstrip(":、. ")
            label, sep, _ = short.partition(":")
            label = _TOKEN.sub("", label).strip("_—.·")
            title = bool(numbered or item.get("heading") or
                         re.match(r"(?:heading|标题)", str(item.get("style", "")), re.I))
            if not label or len(label) > 42 or not re.search(r"[a-zA-Z\u4e00-\u9fff]", label):
                continue
            chapter = title or not (cell or sep or names)
            if not process(label, chapter) and not names and not re.search("[，,。；;！？!?]", label):
                if cell and re.fullmatch(r"[\d.,+%-]*(?:人民币)?(?:[亿万千]?元|年|月|倍)?", label):
                    continue
                if title or chapter and _HEADING.search(label):
                    pending("章节", pos)
                elif (sep and not cell and len(label) <= 18) or (
                    cell and cell[3] == "1" and pos+1 < len(inventory) and
                    inventory[pos+1].get("cell") == f"t{cell[1]}r{cell[2]}c2" and
                    not _clean(inventory[pos+1].get("text"))
                ) or re.search(r"_{2,}", short):
                    pending("栏目", pos)
        for name in names:
            if not process(name, False):
                pending("字段", _clean(name))
    return rows
