"""Financial and credit evidence checks for a single RMB case."""
import re
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP, InvalidOperation, localcontext
from intake import FIN, CREDIT, present

UNITS={"元":D(".0001"),"千元":D(".1"),"万元":D(1),"亿元":D(10000)}
SHORT="资产 负债 权益 流资 流负 货币 应收 存货 短借 长借 营收 成本 净利 经营净流 受限 应付".split()
RATIOS=["负债率","流比","毛利率","净利率","收入同比"]
CASH="经营活动现金流量净额"
CREDIT_AMTS=["未结清信贷余额","授信总额","当前逾期金额","相关还款责任余额"]


def val(v):
    return str(v).strip() if present(v) else ""


def day(v):
    try:
        s=re.sub(r"[年/月.]","-",val(v)).rstrip("日")
        y,m,d=map(int,s.split("-"))
        return date(y,m,d)
    except (ValueError,TypeError):
        return None


def num(v, what, issues):
    s=val(v).replace("，",",").replace("（","(").replace("）",")").replace("−","-")
    if not s or s in {"—","-","待补","待核实","/","不详"}:
        return None
    if s.startswith("(") and s.endswith(")"):
        s="-"+s[1:-1]
    if re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?",s):
        try:
            n=D(s.replace(",",""))
            if abs(n)<D("1e22") and n.as_tuple().exponent>=-16:
                return n
        except InvalidOperation:
            pass
    issues.append(what+" 数值格式或量级异常，请核对原件。")
    return None


def fmt(n, suffix=""):
    if n is None:
        return "待补"
    if 0<abs(n)<D(".005"):
        return format(n.normalize(),"f")+suffix
    with localcontext() as context:
        context.prec=max(32, n.adjusted()+5)
        return f"{n.quantize(D('.01'),rounding=ROUND_HALF_UP):,.2f}"+suffix


def ratio(a,b,percent=True):
    if a is None or b is None:
        return "待补"
    if b<=0:
        return "不适用"
    return fmt(a/b*(100 if percent else 1),"%" if percent else "")


def amount_data(obj, fields, prefix, issues):
    unit=UNITS.get(val(obj.get("金额单位")).removeprefix("人民币"))
    if unit is None:
        issues.append(prefix+"缺少明确的人民币金额单位，金额暂不引用。")
    amounts={}
    for key in fields:
        x=num(obj.get(key),prefix+key,issues)
        amounts[key]=x*unit if x is not None and unit is not None else None
    return amounts


def financial(periods, base, issues):
    out, series, lines = {}, [], []
    if not periods:
        issues.append("补充财务报表、报表期间、合并范围、金额单位及来源。")
    for i,f in enumerate(periods,1):
        end,start=day(f.get("期末日期")),day(f.get("期间起始日"))
        scope=val(f.get("报表口径"))
        src=val(f.get("来源文件及页码"))
        label=end.isoformat() if end else f"第{i}期"
        prefix=f"财务第{i}列（{label}）"
        if not src:
            issues.append(prefix+"补充报表文件、页码或工作表位置。")
        if scope not in ("合并","单体"):
            issues.append(prefix+"请确认单体或合并口径。")
        if not end or not start or start>end:
            issues.append(prefix+"补充或更正财务起止日期。")
        if not end:
            issues.append(prefix+"期末无法定位，核实后再列入对比表。")
            continue
        if end and base and end>base:
            issues.append(prefix+"晚于报告基准日，已暂缓引用本期。")
            continue
        x=amount_data(f,FIN[5:],prefix,issues)
        if not start or start>end:
            for k in ("营业收入","营业成本","净利润",CASH):
                x[k]=None
        a,b,e,ca,cl,money,ar,stock,st,lt,r,c,profit,cf,restricted,ap=x.values()
        valid=True
        if None not in (a,b,e) and a!=b+e:
            issues.append(prefix+"资产减负债及权益的差额为 "+fmt(a-b-e)+" 万元，核对取数、舍入和报表口径。")
            valid=False
        if None not in (money,restricted) and restricted>money:
            issues.append(prefix+"受限货币资金高于货币资金，请核分项范围。")
        for subtotal,total,key in [(ca,a,"流动资产"),(cl,b,"流动负债")]:
            if None not in (subtotal,total) and subtotal>total:
                issues.append(prefix+key+"超过对应总额，请核原表。")
        miss=[k for k in FIN[5:] if x[k] is None]
        if miss:
            issues.append(prefix+"待补或说明不适用的科目有"+"、".join(miss)+"。")
        if cf is not None and cf<0:
            issues.append(prefix+"经营现金净流出，请核对应收、存货、应付变动和期后回款。")
        if cl==0 or a==0 or r==0:
            issues.append(prefix+"存在零分母，对应指标不计算，请核实原值。")
        series.append((end,start,scope,src,x,valid))
    # Use a prior period only when both start and end dates match year on year.
    series.sort(key=lambda t:t[0] or date.min)
    for i,(end,start,scope,src,x,valid) in enumerate(series,1):
        label=end.isoformat() if end else f"第{i}期（日期待核）"
        prefix=label+" "+(scope or "口径待核")
        duplicate=sum(p[0]==end and p[2]==scope for p in series)>1
        if duplicate:
            issues.append(prefix+"出现同口径重复期末，请确认版本。")
        a,b,e,ca,cl,money,ar,stock,st,lt,r,c,profit,cf,restricted,ap=x.values()
        comps=[]
        if end and start and end>=start and scope in ("合并","单体"):
            def prior(p,q):
                return p and (p.year+1,p.month,p.day)==(q.year,q.month,q.day)
            comps=[p for p in series if p[2]==scope and prior(p[0],end) and prior(p[1],start)]
        yoy="不可比"
        if len(comps)==1 and not duplicate:
            prev=comps[0][4]["营业收入"]
            yoy=ratio(r-prev if None not in (r,prev) else None,prev)
        ratios=[ratio(b,a) if valid else "待核",ratio(ca,cl,False),
                ratio(r-c if None not in (r,c) else None,r),ratio(profit,r),yoy]
        data=[fmt(n) for n in x.values()]+ratios
        for key,v in zip(SHORT+RATIOS,data):
            if duplicate or (not valid and key in ("资产","负债","权益")):
                v=v+"（待核）" if v not in ("待核","待补","不可比") else v
            out[key+str(i)]=v
        out[f"期末{i}"]=end.isoformat() if end else "日期待核"
        out[f"期初{i}"]=start.isoformat() if start else "日期待核"
        out[f"口径{i}"]=scope or "待补"
        lines.append(f"{label} {scope}　{src or '来源待补'}")
    out["财务来源"]="\n".join(lines) or "财务报表待补。"
    if series:
        end,start,scope,src,x,valid=series[-1]
        if end and start and start<=end and scope in ("合并","单体") and not duplicate:
            parts=[f"{k}为 {fmt(x[k])} 万元" for k in ("营业收入","净利润",CASH) if x[k] is not None]
            if parts:
                text=f"{start.isoformat()} 至 {end.isoformat()}，按{scope}口径，"+"，".join(parts)+"。"
                growth=out["收入同比"+str(len(series))]
                if growth.endswith("%"):
                    text+=f"营业收入同比变动 {growth}。"
                if x[CASH] is not None and x[CASH]<0:
                    text+="当期经营现金净流出，需核对回款进度及营运资金占用。"
                out["财务分析"]=text
    return out, len(series)


def credit(data, name, base, issues):
    prefix="企业征信"
    report_day=day(data.get("报告日期"))
    borrower=val(data.get("报告主体"))
    if not any(map(present,data.values())):
        issues.append("未提供企业信用报告，请补充报告首页、概要、相关明细及异议说明。")
        return {"征信分析":"尚未提供企业信用报告，无法判断信用记录。"}, False
    if not name or not borrower or re.sub(r"\s+","",name)!=re.sub(r"\s+","",borrower):
        issues.append("企业名称与征信主体不一致或缺失，暂停引用该报告。请核验全称和统一社会信用代码。")
        reason=(f"信用报告抬头为“{borrower}”，与借款人“{name}”不一致。" if borrower and name else "信用报告主体或借款人全称缺失。")
        return {"征信分析":reason+"本稿未引用该报告的信贷数据，请核验统一社会信用代码并补充借款人本户报告。"}, False
    if not report_day or (base and report_day>base):
        issues.append("征信日期缺失、无效或晚于报告基准日，请核对报告首页或补充对应时点的报告。")
        reason=(f"信用报告日期 {report_day} 晚于调查基准日 {base}。" if report_day else "信用报告缺少有效报告日期。")
        return {"征信分析":reason+"本稿暂不引用该报告数据，需核对报告首页或补充对应时点的报告。"}, False
    out={k:val(data.get(k)) for k in CREDIT if k!="金额单位"}
    out["报告日期"]=report_day.isoformat()
    amounts=amount_data(data,CREDIT_AMTS,prefix,issues)
    for k,n in amounts.items():
        if n is not None and n<0:
            issues.append(k+"为负数，请复核征信原件。")
            n=None
        out[k]=fmt(n)
    missing=[k for k in out if out[k] in ("","待补")]
    if missing:
        issues.append("企业征信待核实或补充"+"、".join(missing)+"。")
    overdue=amounts["当前逾期金额"]
    if overdue is not None and overdue>0:
        issues.append("征信显示当期逾期，请逐笔核实发生时间、原因、结清凭证和更新记录。")
        out["征信分析"]="当前逾期金额为 "+fmt(overdue)+" 万元。需核实逾期明细、处置及最新状态。"
    elif overdue==0:
        out["征信分析"]="已提供的当前逾期金额为零。历史记录和相关还款责任需分别核查。"
    else:
        out["征信分析"]="当前逾期情况待核实。"
    return out, True
