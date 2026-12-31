"""Deterministic local drafting. Only the supplied case and its checked fields are used."""
from copy import deepcopy
import re


def _text(value):
    return "" if value is None else str(value).strip()


def _unique(parts, sep="、"):
    return sep.join(dict.fromkeys(_text(x) for x in parts if _text(x)))


def _fill(record, key, value):
    if not _text(record.get(key)) and value:
        # Match the case import limit without clipping a figure or qualification.
        record[key] = value if len(value) <= 30000 else "内容过长，本项待核。请对照原始资料和核对清单分项补录。"


def compose(c, checked, mode, project):
    """Fill empty narrative and reply fields without changing inputs or issuing a decision."""
    if mode not in ("report", "feedback", "both"):
        raise ValueError("请选择调查报告、审批回复或两者。")
    out = deepcopy(c)
    fields = checked["fields"]
    refs = c.get("资料来源", {})
    issues = [x for x in checked.get("issues", []) if x not in c.get("核对事项", [])]

    def value(key):
        s = _text(fields.get(key))
        return "" if s in ("待核实", "待补", "待核", "不可比", "不适用", "—", "-") or "（待核）" in s else s

    def facts(mapping):
        parts = []
        for key, label, unit in mapping:
            v = value(key)
            if v:
                parts.append(label + v.rstrip("。") + unit)
        return "，".join(parts) + "。" if parts else ""

    def amounts(*keys):
        return facts((k, k, "万元") for k in keys)

    def locations(group, *keys):
        sources = refs.get(group, {})
        return _unique(sources.get(k) for k in keys if value(k))

    def concerns(pattern):
        return _unique((x for x in issues if re.search(pattern, x)), "")

    applicant = value("企业名称") or "借款人"
    application = facts([("申请品种","申请品种为",""), ("申请金额","申请金额为","万元"),
                         ("期限","期限为","个月"), ("资金用途","资金用途为","")])
    summary = applicant + "的" + application if application else "申请要素待补，请核对申请书及用途证明。"
    request = summary
    business = facts([("主营业务","主营业务为",""), ("上下游及结算方式","上下游结算安排为","")])
    business = ("据填报，" + business if business else "主营业务和结算安排待核。")
    business += "需将订单、发货及收款记录逐笔核对，确认交易背景及回款周期。"
    repay = facts([("还款来源","填报的还款来源为",""), ("担保方式及详情","担保安排为","")])
    repay = (repay or "还款来源和担保安排待核。") + "需对照债务到期日核实回款金额、到账时间及担保落实情况。"

    # Use only columns accepted by the check engine. Raw financial rows may be out of scope.
    n = str(checked.get("count", 0))
    end, start, scope = (value(k+n) for k in ("期末", "期初", "口径"))
    fin = ""
    if end and scope in ("单体","合并"):
        flows = facts([(k+n, label, unit) for k,label,unit in [
            ("营收","营业收入","万元"), ("收入同比","营业收入同比变动",""),
            ("毛利率","毛利率",""), ("净利率","净利率",""),
            ("净利","净利润","万元"), ("经营净流","经营活动现金流量净额","万元")]])
        if start and flows:
            fin += f"{start} 至 {end}，按{scope}口径，" + flows
        balances = facts([(k+n,label,unit) for k,label,unit in [
            ("负债率","资产负债率",""), ("流比","流动比率","倍"),
            ("应收","应收账款","万元"), ("存货","存货","万元")]])
        if balances:
            fin += f"截至 {end}，按{scope}口径，" + balances
        if re.match(r"^-(?!0(?:\.0+)?$)", value("经营净流"+n)):
            fin += "当期经营现金净流出，需结合账龄、存货周转及期后回款核实原因。"
    fin = (fin or "可用财务数据不足，请补充注明起止日期、报表口径和金额单位的财务报表。")
    fin += concerns("资产减负债及权益|重复期末|受限货币资金高于")
    fin_ref = value("财务来源").replace("\n","、") if n != "0" else ""

    credit_keys = ("报告日期","授信总额","未结清信贷余额","当前逾期金额","相关还款责任余额",
                   "历史逾期及结清情况","关注及不良类情况","对外担保明细","异常情况说明")
    credit_ref = ""
    if not value("报告日期") or fields.get("授信总额") == "待核实":
        credit = value("征信分析") or "征信主体或日期待核，暂不能判断借款人信用记录。"
        credit_need = "借款人本户信用报告、统一社会信用代码及对应时点证明"
    else:
        credit = "信用报告日期为" + value("报告日期") + "。"
        credit += amounts(*credit_keys[1:5])
        overdue = value("当前逾期金额")
        if not overdue:
            credit += "当前逾期情况待核。"
        elif re.fullmatch(r"-?0(?:\.0+)?", overdue):
            credit += "当前逾期为零，历史情况需另查。"
        else:
            credit += "当前存在逾期，需逐笔核实成因、处置及后续结清情况。"
        credit += facts((k,k+"记录为","") for k in credit_keys[5:])
        if value("相关还款责任余额"):
            credit += "相关还款责任单列，需核对担保明细，避免重复计入自身借款。"
        credit_ref = locations("企业征信", *credit_keys)
        credit_need = "完整信用报告、逾期及结清明细、担保合同和被担保人履约记录"

    # Each response carries its own evidence locations and verification requests.
    topics = []
    def topic(regex, text, origin, section, evidence):
        topics.append((regex, text, origin, section, evidence))

    narrative = {"经营分析": business, "财务分析": fin, "征信分析": credit, "还款与担保分析": repay}
    if project:
        fund_keys = ("项目总投资","计划资本金","已到位资本金","拟用本笔贷款","其他资金")
        funding = amounts(*fund_keys) + facts([("计划资本金占比","计划资本金占比为",""),
                                             ("资本金到位率","资本金到位率为","")])
        funding += value("筹资分析") + facts([("其他资金落实情况","其他资金落实情况为","")])
        if not value("已到位资本金"):
            funding += "资本金到账情况待核。"
        funding += concerns("已到位资本金超过|申请金额.*不一致|计划资本金填报为零")
        funding += "计划筹资与实际到账须分别核实。"
        service = value("偿债分析") or "项目分期偿债情况待核。"
        first_year = [r for r in checked.get("rows", []) if re.fullmatch(r"首年|第\s*[1一]\s*年", r[0])]
        if len(first_year) == 1:
            row = first_year[0]
            if "待补" not in (row[1],row[4],row[5],row[7]):
                service += (f"首年测算可偿债现金流为{row[1]}万元，应还本金{row[4]}万元，"
                            f"应付利息{row[5]}万元，本息合计{row[7]}万元。")
        service += concerns("末期期末贷款余额|不衔接|重复，请拆分|应还本金超过")
        service += "需按实际提款和回款时点复核全期覆盖情况，落实缺口补足安排。"
        service_ref = _unique(row.get("依据文件及定位") for row in c.get("项目现金流", []))
        build_keys = ("项目名称","建设主体","建设起止与投产计划","审批及备案","用地及规划","环评与其他许可","工程进度与合同")
        build = facts((k,k+"为","") for k in build_keys) or "项目建设和审批进展待核。"
        build += "需对照适用批复、工程合同和付款凭证核实建设范围、投产节点及收入预测依据。"
        narrative["项目可行性"] = build
        narrative["项目风险及建议"] = funding + service
        summary += value("筹资分析") + value("偿债分析")
        topic("资金来源|资金.{0,4}落实|资金.{0,4}到位|资本金|出资|自筹|筹资|总投资|投资缺口|资金缺口|筹措",
              funding,locations("项目贷款",*fund_keys,"其他资金落实情况"),"投资与资金来源",
              "投资概算、资本金到账回单、其他资金凭证及未到位部分的落实计划")
        topic("偿债|本息|本金|付息|利息|备付|还本|项目现金流|项目还款|DSCR|提款|首年|第[1一]年|覆盖能力",
              service,service_ref,"项目现金流与本息偿付","分期现金流测算依据、还款计划和缺口资金证明")
        topic("许可|项目进度|工程|用地|审批手续|建设|备案|核准|环评|投产|可行性",
              build,locations("项目贷款",*build_keys),"项目建设与审批进展","适用批复、工程合同、付款和验收凭证")
    topic("征信|逾期|不良|信用报告|担保余额|对外担保|关联.{0,6}担保|还款责任|或有负债|未结清",
          credit,credit_ref,"企业征信及或有负债",credit_need)
    topic("财务|应收|存货|利润|营收|营业收入|资产负债|毛利|经营.{0,4}现金流|净现金流|偿债能力|流动比率",
          fin,fin_ref,"财务状况与偿债能力","相应期间财报及附注、应收账龄表和期后回款凭证")
    topic("主营|经营情况|经营模式|上下游|上游|下游|结算|订单|供应商|客户集中|回款周期",
          business,locations("企业与申请","主营业务","上下游及结算方式"),"授信申请与经营背景","购销合同、发票和结算流水")
    topic("资金用途|申请金额|申请期限|申请品种|贷款用途|用款需求",
          request,locations("企业与申请","申请品种","申请金额","期限","资金用途"),"授信申请与经营背景","申请书及交易合同、用途证明")
    topic("还款来源|偿还来源|担保方式|抵押|质押|增信|保证人|第一还款",
          repay,locations("企业与申请","还款来源","担保方式及详情"),"还款来源与担保安排","回款与到期债务明细、适用的担保和登记凭证")
    narrative["调查摘要"] = summary
    risks = concerns("当期逾期|现金净流出|征信主体不一致|征信日期缺失|不衔接|本息支出超过|计划筹资少于|资产减负债及权益")
    narrative["风险及建议"] = risks + "建议对照原件核实资金用途、回款计划和到期债务，逐项处理核对清单中的未决事项。"
    if mode != "feedback":
        for key, text in narrative.items():
            _fill(out.setdefault("分析",{}),key,text)
    if mode != "report":
        for row in out.get("审批反馈", []):
            if _text(row.get("答复")):
                continue
            q = _text(row.get("问题原文"))
            hits = [t for t in topics if re.search(t[0],q,re.I)]
            supplied = _text(row.get("已补充事实或说明"))
            answer = ("据补充说明，"+supplied.rstrip("。")+"。尚待核对原件。") if supplied else ""
            answer += _unique((t[1] for t in hits),"") or "本项待核，现有信息不足以形成明确答复。"
            _fill(row,"答复",answer)
            _fill(row,"依据文件及定位",_unique(t[2] for t in hits) or "原始依据及定位待补")
            _fill(row,"报告修改位置","建议补入"+_unique("“"+t[3]+"”" for t in hits) if hits else "待核对原报告对应栏目")
            needed = _unique(t[4] for t in hits) or ("对应事实的原始凭证和书面说明" if q else "审批问题原文及相关依据")
            _fill(row,"待补材料","请核实并按缺项补充"+needed+"。")
    return out
