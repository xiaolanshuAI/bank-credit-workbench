"""Convert the supplied workbook into a case file. No formula execution."""
import argparse
import json
import datetime
from pathlib import Path

BASIC = "企业名称 统一社会信用代码 报告基准日 成立日期 注册资本 股权结构与实际控制人 主营业务 上下游及结算方式 申请品种 申请金额 期限 资金用途 还款来源 担保方式及详情 存量授信及用信 本次业务背景 其他说明".split()
FIN = "期末日期 期间起始日 报表口径 金额单位 来源文件及页码 资产总额 负债总额 所有者权益 流动资产 流动负债 货币资金 应收账款 存货 短期借款 长期借款 营业收入 营业成本 净利润 经营活动现金流量净额 其中受限货币资金 应付账款".split()
CREDIT = "报告主体 报告日期 金额单位 未结清信贷余额 授信总额 当前逾期金额 历史逾期及结清情况 关注及不良类情况 相关还款责任余额 对外担保明细 查询记录及统计期间 异常情况说明 报告范围与完整性".split()
PROJECT = "项目名称 建设主体 建设地点与内容 建设起止与投产计划 项目总投资 计划资本金 已到位资本金 拟用本笔贷款 其他资金 累计完成投资 审批及备案 用地及规划 环评与其他许可 工程进度与合同 收入成本与测算依据 提款与还款安排 项目增信措施 其他资金落实情况".split()
FLOW = "期间 可用于还本付息的现金流 期初贷款余额 本期提款 应还本金 应付利息 依据文件及定位 说明".split()
QUESTIONS = "原编号 问题原文 已补充事实或说明 依据文件及定位 报告修改位置 答复 待补材料".split()
NARRATIVE = "调查摘要 经营分析 财务分析 征信分析 还款与担保分析 风险及建议 项目可行性 项目风险及建议".split()
GROUPS = {"企业与申请": BASIC, "企业征信": CREDIT, "项目贷款": PROJECT}
LISTS = {"财务数据": FIN, "项目现金流": FLOW, "审批反馈": QUESTIONS}


def blank(keys):
    return dict.fromkeys(keys, "")


def skeleton():
    obj = {k: blank(v) for k,v in GROUPS.items()}
    obj.update({k:[blank(v)] for k,v in LISTS.items()})
    obj.update({"资料来源":{k:{} for k in GROUPS}, "分析":blank(NARRATIVE), "核对事项":[]})
    return obj


def present(x):
    return x is not None and str(x).strip() != ""


def read_workbook(src):
    import openpyxl
    book = openpyxl.load_workbook(src, data_only=False, keep_links=False)
    obj = skeleton()
    if not all(s in book.sheetnames for s in ("企业与申请","财务数据","企业征信")):
        raise ValueError("非配套录入表。请按原始报表逐栏提取，勿套用固定单元格。")

    def read(cell):
        if cell.data_type in ("f","e"):
            obj["核对事项"].append(f"{cell.parent.title}!{cell.coordinate} 含公式或错误值，须核对原始数据后补录。")
            return ""
        value = cell.value
        if isinstance(value, datetime.datetime):
            value = value.date()
        return str(value).strip() if present(value) else ""

    def check(sheet, row, expected):
        if not read(sheet.cell(row,1)).replace("\n","").replace(" ","").startswith(expected):
            raise ValueError(f"{sheet.title}!A{row} 与“{expected}”不匹配，先确认行列位置。")

    for name, keys in GROUPS.items():
        if name not in book.sheetnames:
            continue
        sheet = book[name]
        for row,key in enumerate(keys,5):
            check(sheet,row,key)
            obj[name][key] = read(sheet.cell(row,2))
            origin = read(sheet.cell(row,3))
            if origin:
                obj["资料来源"][name][key] = origin
    sheet = book["财务数据"]
    obj["财务数据"] = []
    for col in range(2,6):
        period = {}
        for row,key in enumerate(FIN,5):
            check(sheet,row,key)
            period[key] = read(sheet.cell(row,col))
        if any(period.values()):
            obj["财务数据"].append(period)
    for name,keys in [("项目现金流",FLOW),("审批反馈",QUESTIONS[:5])]:
        obj[name] = []
        if name not in book.sheetnames:
            continue
        sheet = book[name]
        for row in sheet.iter_rows(min_row=5,max_col=len(keys)):
            item = dict(zip(keys, map(read,row)))
            if any(item.values()):
                obj[name].append(item)
    book.close()
    return obj


def read_case(src):
    if Path(src).suffix.lower()==".xlsx":
        return read_workbook(src)
    obj=json.loads(Path(src).read_text(encoding="utf-8-sig"),parse_float=str)
    if not isinstance(obj,dict):
        raise ValueError("案卷应为 JSON 对象")
    for name,keys in {**GROUPS,"分析":NARRATIVE,**LISTS}.items():
        records=obj.get(name,[]) if name in LISTS else [obj.get(name,{})]
        if not isinstance(records,list) or any(not isinstance(r,dict) for r in records):
            raise ValueError(name+" 结构错误，请参考空白案卷。")
        extras={k for d in records for k in d if k not in keys}
        if extras:
            raise ValueError(name+" 含未识别字段，请映射到空白案卷对应字段："+"、".join(sorted(extras)))
        if name in LISTS:
            obj[name]=[r for r in records if any(map(present,r.values()))]
    bad = set(obj)-set(skeleton())
    if bad:
        raise ValueError("案卷含未识别栏目："+"、".join(sorted(bad)))
    return obj


def dump(obj, path):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", help="新建的案卷 JSON 路径")
    p.add_argument("--xlsx", help="配套录入表。省略时生成空白案卷")
    args=p.parse_args()
    dump(read_workbook(args.xlsx) if args.xlsx else skeleton(), args.output)
