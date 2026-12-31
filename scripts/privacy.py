"""Best-effort removal of selected identifiers from the outgoing copy only."""
import re

# Number patterns deliberately stay on one line and have bounded length.
_GAP = r"[ \u3000\-]?"
_LABEL_NUMBER = re.compile(
    r"(?P<label>银行账号|银行帐号|收款账号|银行卡号|账户号码|账户号|卡号|账号|帐号|"
    r"身份证号码?|身份证|公民身份号码|证件号(?:码)?|统一社会信用代码|信用代码)"
    r"(?P<gap>[ \t：:=为是]*)(?P<value>[A-Za-z0-9](?:[ \u3000\-]?[A-Za-z0-9]){5,31})(?![A-Za-z0-9])")
_EMAIL = re.compile(r"(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,200}\.[a-zA-Z]{2,24}(?![a-zA-Z])")
_ID = re.compile(r"(?<!\d)\d{6}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?!\d)")
_PHONE = re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)")
_LONG = re.compile(r"(?<!\d)\d(?:" + _GAP + r"\d){15,21}(?!\d)")
_MONEY_UNIT = re.compile(r"\s*(?:[.．]\d+|[万亿千]?元|万元|亿元|人民币|万元整|个月|月|天|年|期|%|％|万|亿)")
_BUSINESS = re.compile(r"(?:金额|期限|贷款|本金|利息|余额|资本金|投资|收入|成本|总额|资产|负债|利润|现金流|人民币|￥|¥)[：:为是约共计 \t]*$")


def outgoing(obj, case=None):
    """Return a newly allocated structure and a count. Never retain a reverse lookup."""
    count=0
    case=case or {}
    names=[str(case.get(g,{}).get(k) or "").strip() for g,k in (
        ("企业与申请","企业名称"), ("企业征信","报告主体"), ("项目贷款","建设主体"), ("项目贷款","项目名称"))]
    aliases={name:f"【主体{i}】" for i,name in enumerate(dict.fromkeys(names),1) if len(name)>=3}
    code=str(case.get("企业与申请",{}).get("统一社会信用代码") or "").strip()
    if len(code)>=6:
        aliases[code]="【已遮盖·信用代码】"
    exact=sorted(aliases,key=len,reverse=True)

    def tag(kind):
        nonlocal count
        count+=1
        return "【已遮盖·"+kind+"】"

    def visit(value, key=""):
        if isinstance(value,dict):
            return {k:visit(v,k) for k,v in value.items()}
        if isinstance(value,list):
            return [visit(v) for v in value]
        if value is None or isinstance(value,bool):
            return value
        text=str(value)
        if key=="统一社会信用代码" and re.fullmatch(r"[A-Za-z0-9 \-]{15,28}",text.strip()):
            return tag("信用代码")
        if _BUSINESS.search(key) and re.fullmatch(r"[-+]?[\d,]+(?:\.\d+)?",text):
            return value

        nonlocal count
        for name in exact:
            count+=text.count(name)
            text=text.replace(name,aliases[name])
        text=re.sub(r"[一-鿿A-Za-z0-9（）()]{2,40}(?:股份有限公司|有限责任公司|有限公司)",lambda m:tag("企业"),text)
        def bounded_id(m):
            return tag("信用代码") if re.search("[A-Z]",m[0]) and not _ID.fullmatch(m[0]) else m[0]
        text=re.sub(r"(?<![A-Za-z0-9])[159Y][0-9A-Z]\d{6}[0-9A-Z]{9}[0-9A-Z](?![A-Za-z0-9])",lambda m:bounded_id(m),text)

        def labelled(m):
            label=m["label"]
            kind="证件" if "证" in label else ("信用代码" if "代码" in label else "账号")
            return label+m["gap"]+tag(kind)

        def bounded(m,kind):
            before=m.string[max(0,m.start()-24):m.start()]
            after=m.string[m.end():m.end()+24]
            if _MONEY_UNIT.match(after) or _BUSINESS.search(before):
                return m[0]
            return tag(kind)

        text=re.sub(r"(法定代表人|法人代表|联系人|经办人|姓名|保证人姓名|客户经理)([：: \t]+)([一-鿿·]{2,6})(?=[，。、；：,;\s。\"\u201d]|$)",lambda m:m[1]+m[2]+tag("姓名"),text)
        text=_EMAIL.sub(lambda m:tag("邮箱"),text)
        text=_LABEL_NUMBER.sub(labelled,text)
        text=_ID.sub(lambda m:bounded(m,"证件"),text)
        text=_LONG.sub(lambda m:bounded(m,"长号码"),text)
        text=_PHONE.sub(lambda m:bounded(m,"手机"),text)
        return value if text==str(value) else text
    return visit(obj),count
