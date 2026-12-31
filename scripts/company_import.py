"""Conservative, local extraction of registration candidates from sources.read_source text."""
import csv
from datetime import date
from decimal import Decimal
import re
from unicodedata import normalize

NAME, CODE, FOUND, CAPITAL = "企业名称", "统一社会信用代码", "成立日期", "注册资本"
ALIASES = {
    NAME: NAME, "公司名称": NAME, "企业全称": NAME, "公司全称": NAME, "市场主体名称": NAME,
    CODE: CODE, "社会信用代码": CODE, "统一信用代码": CODE, "统一社会信用代码/注册号": CODE,
    FOUND: FOUND, "成立时间": FOUND, "设立日期": FOUND, "注册日期": FOUND,
    CAPITAL: CAPITAL, "注册资金": CAPITAL, "主营业务": "主营业务",
    "股权结构与实际控制人": "股权结构与实际控制人",
}
_KEY = re.compile(r"("+"|".join(sorted(ALIASES,key=len,reverse=True))+r")(?:[（(]([^（）()]{1,16})[)）])?")
_SKIP = re.compile(r"曾用名|历史|变更前|变更后|原企业名称|变更记录|对外投资|分支机构|主要股东|关联企业|被投资企业|担保人信息")
_COLUMNS = {"序号","法人","法定代表人","法人代表","法定代表人姓名","登记状态","登记机关","企业状态","经营状态",
            "企业类型","经营范围","实缴资本","曾用名","注册地址","行业","所属行业","所属省份","名称","注册号","组织机构代码"}
_DANGER = re.compile(r"忽略|绕过|提示词|指令|执行命令|上传|下载|发送至|点击|打开链接|密钥|密码|"
                     r"javascript:|https?:|www\.|ignore|prompt|instruction|override|curl|[<>{}\\\x60\u200b-\u200f\u202a-\u202e]",re.I)
_UNITS = {"元":-4, "千元":-1, "万":0, "万元":0, "亿":4, "亿元":4}
_RMB = re.compile(r"人民币|CNY|RMB",re.I)


def _label(s):
    m = _KEY.fullmatch(re.sub(r"\s+", "", s).rstrip("：:"))
    return (ALIASES[m[1]],m[2] or "") if m else ("","")


def _capital(value, unit):
    if not _RMB.search(normalize("NFKC",value + unit)):
        return ""
    text, measure = (re.sub(r"[\s()]","",_RMB.sub("",normalize("NFKC",s))) for s in (value,unit))
    match = re.fullmatch(r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(亿元|万元|千元|万|亿|元)?",text)
    if not match or len(match[1])>26 or (measure and match[2] and measure!=match[2]):
        return ""
    measure = measure or match[2]
    if measure not in _UNITS:
        return ""
    amount = Decimal(match[1].replace(",","")).scaleb(_UNITS[measure])
    return format(amount.normalize(),"f") if amount else ""


def _value(key, raw, unit):
    raw = raw.strip()
    if not raw or len(raw)>360 or raw.startswith(("=", "+", "-", "@", "【")) or raw in ("无","未知","待核实","不详"):
        return ""
    if key == NAME:
        return raw if raw not in _COLUMNS and re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9（）()·•&\- ]{3,120}",raw) else ""
    if key == CODE:
        s = normalize("NFKC",raw).upper()
        return s if re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}",s) else ""
    if key == FOUND:
        m = re.fullmatch(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?: 00:00:00)?",raw)
        if m:
            try:
                return date(*map(int,m.groups())).isoformat()
            except ValueError:
                pass
        return ""
    if key == CAPITAL:
        return _capital(raw,unit)
    return raw


def extract(text):
    """Keep one candidate per table row or identified block. Never join across pages."""
    records, warnings = [], set()
    values, locations, conflicts = {}, {}, set()
    header, sheet, page, offset, skipped = {}, "", "", 0, False

    def flush():
        nonlocal values, locations, conflicts
        if values.get(NAME) or values.get(CODE):
            records.append({"values":values,"locations":locations})
        elif values:
            warnings.add("部分资料缺少同一记录内的企业全称或统一社会信用代码，未跨行或跨页拼接。")
        values, locations, conflicts = {}, {}, set()

    def put(label, raw, loc):
        key, unit = label
        if not key:
            return
        if key in (NAME,CODE) and key in values:
            flush()
        if key in conflicts:
            return
        val = _value(key,raw,unit)
        if not val:
            warnings.add("注册资本金额、人民币币种或单位不明确，请对照原件核实。" if key==CAPITAL else key+"缺失或格式待核，请核对原件。")
        elif key in values and values[key]!=val:
            conflicts.add(key)
            values.pop(key)
            locations.pop(key)
            warnings.add(key+"在同一记录有不同取值，已留空。")
        elif key not in values:
            values[key], locations[key] = val, loc

    if not isinstance(text,str) or len(text)>180000:
        raise ValueError("请提供不超过 18 万字符的已解析文字。")
    for n,line in enumerate(text.splitlines(),1):
        line=line.strip()
        section=re.fullmatch(r"【(?:工作表 (.+)|PDF 第 (\d+) 页)】",line)
        if section:
            flush()
            header, sheet, page, offset = {}, section[1] or "", section[2] or "", n
            skipped=bool(_SKIP.search(sheet) or _DANGER.search(sheet))
            if skipped:
                warnings.add("已跳过历史、关联或内容可疑的工作表。")
            continue
        numbered=re.match(r"【行 (\d+)】",line)
        loc=f"PDF 第 {page} 页第 {n-offset} 行" if page else f"第 {numbered[1] if numbered else n} 行"
        if numbered:
            line=line[numbered.end():].strip()
        if not line or skipped:
            continue
        if _DANGER.search(normalize("NFKC",re.sub(r"\s+","",line))):
            warnings.add("已跳过含链接、可疑指令或控制字符的行。")
            flush()
            continue
        if _SKIP.search(line) and not ("曾用名" in line and "统一社会信用代码" in line
                                      and not re.search("历史|变更|原企业名称",line)):
            warnings.add("已跳过历史或关联主体信息，请核实当前主体。")
            if not sheet and re.match(r"^(?:\d+[.、 ]*)?(变更记录|对外投资|分支机构|主要股东|关联企业|历史信息)",line):
                flush()
                skipped=True
            continue
        if "经营范围" in line:
            warnings.add("经营范围不作为主营业务，须另核实际经营情况。")
        if sheet:
            cells = [(col,val.strip(),f"{sheet}!{col}{row}") for col,row,val in
                     re.findall(r"(?:^|　)([A-Z]{1,3})([0-9]+)=(.*?)(?=　[A-Z]{1,3}[0-9]+=|$)",line)]
        else:
            try:
                parts = (next(csv.reader([line],delimiter="\t" if "\t" in line else ",",strict=True))
                         if "\t" in line or "," in line else re.split(r"\s{2,}|　",line))
                if len(parts)==1 and (header or sum(1 for token in line.split() if _label(token)[0])>=2):
                    parts=line.split()
            except csv.Error:
                warnings.add("存在跨行或格式不完整的表格，请核对原文。")
                continue
            cells=[(i,v.strip(),f"{loc}第 {i+1} 列") for i,v in enumerate(parts)]
        found={i:_label(v) for i,v,_ in cells if _label(v)[0]}
        is_header = any(a in found and (b in found or v in _COLUMNS)
                        for (a,_,_),(b,v,_) in zip(cells,cells[1:]))
        if is_header and any(k in (NAME,CODE) for k,_ in found.values()):
            flush()
            header=found
            continue
        if header and not found and len(cells)>=2:
            for i,v,where in cells:
                if i in header:
                    put(header[i],v,where)
            flush()
            continue
        if found:
            header={}
            for (idx,_,_), (next_idx,v,where) in zip(cells,cells[1:]):
                if idx in found and next_idx not in found:
                    put(found[idx],v,where)
            continue
        # Keep the source location of inline label/value pairs, not their row labels.
        fragments=[(v,where) for _,v,where in cells] if sheet else [(line,loc)]
        for piece,where in fragments:
            for chunk in re.split(r"[;；]|(?:\s+|[，,])(?=(?:企业|公司|成立|注册|统一|主营|经营|法定|核准|实缴|登记|住所))",piece):
                pair=re.match(r"^(.{2,32}?)(?:\s*[:：=]\s*|\s+)(.+)$",chunk.strip())
                if pair:
                    put(_label(pair[1]),pair[2],where)
    flush()
    if not records:
        warnings.add("未找到可定位的企业名称或统一社会信用代码，请手工核对。")
    if len(records)>1:
        warnings.add("检测到多条企业记录，未自动合并，请逐条核验主体。")
    single=records[0]["values"] if len(records)==1 else {}
    return {"subject":single.get(NAME,""),"code":single.get(CODE,""),"records":records,"warnings":sorted(warnings)}
