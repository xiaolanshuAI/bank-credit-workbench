"""Prepare checked field values, editable Word drafts and a separate review list."""
import argparse
import io
import re
from copy import deepcopy
from pathlib import Path
from docx import Document
from docx.shared import Cm
from docx.oxml.ns import qn
import fill_docx
import project
from figures import day, financial, credit, val, num, fmt, SHORT, RATIOS
from intake import read_case, present, dump, PROJECT, BASIC

ASSETS=Path(__file__).resolve().parent.parent/"assets"


def source_list(seq):
    return list(dict.fromkeys(val(v) for v in seq if present(v)))


def source_note(seq):
    sources=source_list(seq)
    if not sources:
        return "来源待补。"
    s="、".join(sources)
    return "资料来源为"+(s if len(s)<86 else sources[0]+"等，逐项来源见核对清单")+"。"


def prepare(case, mode="auto"):
    a=case.get("企业与申请",{})
    pr=case.get("项目贷款",{})
    flows=case.get("项目现金流",[])
    cr=case.get("企业征信",{})
    analysis=case.get("分析",{})
    issues=list(case.get("核对事项",[]))
    name=val(a.get("企业名称"))
    base=day(a.get("报告基准日"))
    is_project=mode=="project" or (mode=="auto" and
        (any(map(present,pr.values())) or flows or re.search("项目贷款|固定资产|项目融资|项目贷",val(a.get("申请品种")))))
    is_project=bool(is_project)
    if not name:
        issues.append("补充借款企业全称，并核验信用代码及关联主体。")
    if not base:
        issues.append("确认本次调查报告的基准日，核对各来源的时点。")
    out={k:val(v) for k,v in a.items()}
    out["报告基准日"]=base.isoformat() if base else "待核实"
    out.setdefault("企业名称","")
    for k in ("申请金额","注册资本","期限"):
        n=num(a.get(k),k,issues)
        if n is not None and (n<0 or (k!="注册资本" and n==0) or (k=="期限" and n!=int(n))):
            issues.append(k+"数值不合理，请核对单位与原件。")
            n=None
        out[k]=(str(int(n)) if k=="期限" else fmt(n)) if n is not None else ""
    if not out.get("其他说明"):
        out["其他说明"]="本稿供调查人员核实资料及完善意见使用。"
    refs=case.get("资料来源",{})
    groups=[("企业与申请","申请来源",a,BASIC[:-1])]
    if is_project:
        groups.append(("项目贷款","项目来源",pr,PROJECT))
    for group,field,obj,keys in groups:
        sources=refs.get(group,{})
        out[field]=source_note(sources.values())
        missing=[k for k in keys if not present(obj.get(k))]
        if missing:
            issues.append(group+"待补充或确认适用性："+"、".join(missing)+"。")
        unsupported=[k for k in keys if present(obj.get(k)) and not present(sources.get(k))]
        if unsupported:
            issues.append(group+"缺少原始来源："+"、".join(unsupported)+"。")
    if all(out.get(k) for k in ["申请品种","申请金额","期限","资金用途"]):
        out["调查摘要"]=f"本次申请{out['申请品种']} {out['申请金额']} 万元，期限 {out['期限']} 个月，资金用途为{out['资金用途'].rstrip('。')}。"
    amounts,count=financial(case.get("财务数据",[]),base,issues)
    out.update(amounts)
    c,usable=credit(cr,name,base,issues)
    out.update(c)
    out["征信来源"]=source_note(refs.get("企业征信",{}).values()) if usable else "征信资料待核。"
    if usable and out["征信来源"]=="来源待补。":
        issues.append("补充信用报告日期及对应页码，复核报告范围。")
    if not usable:
        for k in ["报告日期","报告范围与完整性","未结清信贷余额","授信总额","当前逾期金额","历史逾期及结清情况","关注及不良类情况","相关还款责任余额","对外担保明细","查询记录及统计期间","异常情况说明"]:
            out[k]="待核实"
    rows=[]
    if is_project:
        out.update({k:val(v) for k,v in pr.items()})
        for k in PROJECT[4:10]:
            n=project._number(pr.get(k))
            out[k]=project._money(n) if n is not None and n>=0 else "待补"
        calcs,rows,checks=project.analyze(pr,flows,a.get("申请金额"))
        issues.extend(checks)
        out.update(calcs)
        out["现金流来源"]=source_note(f.get("依据文件及定位") for f in flows)
    for k,v in analysis.items():
        if present(v) and (usable or k!="征信分析"):
            out[k]=val(v)
    if not out.get("风险及建议"):
        out["风险及建议"]="调查意见待补充。请结合还款安排、担保落实情况及核对清单复核。"
        issues.append("结合原始资料补充风险分析与调查意见。")
    return out, count, rows, issues, is_project


def packed(doc):
    f=io.BytesIO()
    doc.save(f)
    f.seek(0)
    return f


def write_report(out,fields,count,rows,is_project):
    title="项目贷款调查报告" if is_project else "企业授信调查报告"
    doc=Document(ASSETS/(title+"模板.docx"))
    matrix=next(t for t in doc.tables if t.cell(0,0).text=="期末日期")
    if count>4:
        raise ValueError("通用模板每表容纳四期。请按适用口径另做续表，勿省略期间。")
    ncols=max(1,count)
    for _ in range(4-ncols):
        for tr in matrix._tbl.tr_lst:
            tr.remove(tr.tc_lst[-1])
        grid=matrix._tbl.tblGrid
        grid.remove(grid.gridCol_lst[-1])
    for col in list(matrix.columns)[1:]:
        col.width=Cm(12/ncols)
        for cell in col.cells:
            cell.width=Cm(12/ncols)
    values=fields.copy()
    if not count:
        for key in ["期末","期初","口径"]+SHORT+RATIOS:
            values[key+"1"]="待补"
    if is_project:
        t=doc.tables[-1]
        model=t.rows[1]._tr
        for row in (rows or [["待补"]*9]):
            tr=deepcopy(model)
            t._tbl.append(tr)
            for j,node in enumerate(tr.iter(qn("w:t"))):
                key=f"现金流{len(t.rows)-2}栏{j+1}"
                node.text="{{"+key+"}}"
                values[key]=row[j]
        t._tbl.remove(model)
    return fill_docx.fill(packed(doc),out/(title+"（复核稿）.docx"),values)


def write_feedback(out,fields,items,issues,is_project):
    if not items:
        issues.append("未提供审批问题原文，未生成逐条回复。")
        return
    doc=Document(ASSETS/"审批反馈回复模板.docx")
    vals={"企业名称":fields.get("企业名称"),"报告基准日":fields["报告基准日"]}
    body=doc._element.body
    heading=next(p for p in doc.paragraphs if p.style.name=="Heading 2")
    blocks=list(body)[list(body).index(heading._p):-1]
    for el in blocks:
        body.remove(el)
    seen=set()
    vals["反馈概况"]=("项目贷款" if is_project else "企业授信")+f"共收到 {len(items)} 条审批意见，以下按原顺序回复。"
    for j,item in enumerate(items,1):
        no=val(item.get("原编号"))
        tag=no or f"顺序 {j}（原编号待核）"
        if not no or no in seen:
            issues.append(f"审批意见第{j}条原编号缺失或重复，请核对。")
        seen.add(no)
        answer=val(item.get("答复"))
        facts=val(item.get("已补充事实或说明"))
        src=val(item.get("依据文件及定位"))
        need=val(item.get("待补材料"))
        if not val(item.get("问题原文")):
            issues.append(tag+" 缺审批问题原文。")
        if not answer:
            answer=("据补充说明，"+facts.rstrip("。")+"。尚待结合原件核实。" if facts else "现有资料不足，待补充依据后回复。")
            issues.append(tag+" 需结合原问题形成正式答复。")
        if not src:
            issues.append(tag+" 补充答复依据及定位。")
            if not need or need in ("无","无。","不适用"):
                need="补充原始凭证及对应位置。"
        if not need:
            issues.append(tag+" 复核尚需补充的资料。")
        elif need not in ("无","无。","不适用"):
            issues.append(tag+" 待补材料："+need)
        row={"原编号":tag,"问题原文":val(item.get("问题原文")),"答复":answer,
             "依据文件及定位":src or "原始依据待补。","报告修改位置":val(item.get("报告修改位置")) or "尚未定位，待核对原稿。","待补材料":need or "待核实。"}
        if not item.get("报告修改位置"):
            issues.append(tag+" 核对报告对应位置及是否已修改。")
        for el in blocks:
            copy=deepcopy(el)
            for node in copy.iter(qn("w:t")):
                node.text=fill_docx.TOKEN.sub(lambda m:"{{"+str(j)+"_"+m[1]+"}}",node.text or "")
            body.insert(len(body)-1,copy)
        vals.update({str(j)+"_"+k:v for k,v in row.items()})
    missing=fill_docx.fill(packed(doc),out/"授信审批反馈回复（复核稿）.docx",vals)
    if missing:
        issues.append("回复稿缺项："+"、".join(missing)+"。")


def review(case,issues,is_project):
    lines=["# 授信资料核对清单","","## 待核实与补件",""]
    lines.extend("- "+x for x in dict.fromkeys(issues))
    if not issues:
        lines.append("自动检查未发现缺项。仍需对照原件核实证据与结论。")
    lines.extend(["","## 原始资料定位",""])
    for group,ref in case.get("资料来源",{}).items():
        if not is_project and group=="项目贷款":
            continue
        grouped={}
        for k,v in ref.items():
            if present(v):
                grouped.setdefault(val(v),[]).append(k)
        for loc,ks in grouped.items():
            lines.append(f"- {group}的{'、'.join(ks)}见 {loc}")
    for p in case.get("财务数据",[]):
        lines.append("- 财务报表　"+"　".join(val(p.get(k)) or "待补" for k in ["期末日期","报表口径","金额单位","来源文件及页码"]))
    if is_project:
        for p in case.get("项目现金流",[]):
            lines.append("- 项目现金流　"+"　".join(val(p.get(k)) or "待补" for k in ["期间","依据文件及定位"])+("　"+val(p.get("说明")) if p.get("说明") else ""))
    for q in case.get("审批反馈",[]):
        lines.append("- 审批意见 "+(val(q.get("原编号")) or "编号待核")+"　"+(val(q.get("依据文件及定位")) or "依据待补"))
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path,help="新建或空目录")
    p.add_argument("--type",choices=["auto","general","project"],default="auto")
    p.add_argument("--only",choices=["auto","report","feedback","check"],default="auto")
    args=p.parse_args()
    case=read_case(args.input)
    fields,count,rows,issues,is_project=prepare(case,args.type)
    out=args.output
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("目标目录已有文件，请新建一个版本目录以保护原件。")
    items=case.get("审批反馈",[])
    if items and not any(present(item.get("问题原文")) for item in items):
        issues.append("审批反馈栏缺少原文，请核对用户提供的意见。")
        items=[]
    if args.only=="check":
        dump(fields,out/"字段.json")
        if is_project:
            dump(rows,out/"项目测算.json")
    if args.only in ("auto","report"):
        missing=write_report(out,fields,count,rows,is_project)
        if missing:
            missing=[k for k in missing if k not in BASIC+PROJECT or k in ("申请金额","期限","注册资本")]
            if missing:
                issues.append("调查报告待补充："+"、".join(missing)+"。")
    if args.only=="feedback":
        # The standalone reply does not require the whole investigation dossier.
        issues=list(case.get("核对事项",[]))+[x for x in issues if
            ("征信主体不一致" in x or "征信日期缺失" in x or "不衔接" in x
             or "核对取数" in x or "本息支出超过" in x or "计划筹资少于" in x)]
    if args.only=="feedback" or (args.only=="auto" and items):
        write_feedback(out,fields,items,issues,is_project)
    (out/"核对清单.md").write_text(review(case,issues,is_project),encoding="utf-8")
    print(("项目贷款" if is_project else "企业授信")+f"。有效财务列 {count}，现金流行 {len(rows)}，审批意见 {len(items)}，核对事项 {len(set(issues))}。")


if __name__=="__main__":
    main()
