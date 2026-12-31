"""Extract four registration candidates from local licence OCR, without joining pages."""
from datetime import date
from decimal import Decimal
import re
from unicodedata import normalize

_NAME, _CODE, _FOUND, _CAPITAL = "企业名称", "统一社会信用代码", "成立日期", "注册资本"
_ALIASES = {_NAME: _NAME, "名称": _NAME, "公司名称": _NAME, _CODE: _CODE,
            _FOUND: _FOUND, "设立日期": _FOUND, _CAPITAL: _CAPITAL, "注册资金": _CAPITAL}
# Secondary labels stop a value when Vision groups the two columns of a licence into one row.
_LABEL = re.compile("|".join(sorted(_ALIASES, key=len, reverse=True)) +
                    r"|法定代表人|负责人|经营者|公司类型|企业类型|类型|营业期限|经营期限|住所|"
                    r"经营场所|登记机关|发照日期|核准日期|经营范围|注册号|营业执照")
_DANGER = re.compile(r"忽略|指令|提示词|上传|下载|发送至|点击|打开链接|密钥|密码|"
                     r"javascript:|https?:|www\.|ignore|prompt|instruction|override|curl|[<>{}\\`\u200b-\u200f\u202a-\u202e]",re.I)
_RMB = re.compile("人民币|RMB|CNY", re.I)
_SCALE = {"元": -4, "千元": -1, "万元": 0, "万": 0, "亿元": 4, "亿": 4}
_DIGIT = "零壹贰叁肆伍陆柒捌玖"


def _upper(s):
    """Only canonical whole amounts, e.g. 伍佰万元整. Reject uncertain OCR characters."""
    m = re.fullmatch(r"([壹贰叁肆伍陆柒捌玖]仟)?(零?[壹贰叁肆伍陆柒捌玖]佰)?"
                     r"(零?[壹贰叁肆伍陆柒捌玖]拾)?(零?[壹贰叁肆伍陆柒捌玖])?(亿元|万元|元)(?:整|正)?", s)
    if not m:
        return ""
    value, previous = 0, None
    for i, part in enumerate(m.groups()[:4]):
        if part:
            if part.startswith("零") != (previous is not None and i - previous > 1):
                return ""
            value += _DIGIT.index(part.lstrip("零")[0]) * 10**(3-i)
            previous = i
    return str(value) + m[5] if value else ""


def _capital(raw):
    # A currency symbol or the word "元" alone does not identify the currency.
    if not _RMB.search(raw) or raw.count("(") != raw.count(")"):
        return ""
    s = _RMB.sub("", raw).replace("(", "").replace(")", "").strip(":")
    s = re.sub(r"^(亿元|万元|千元|元):?([0-9,.]+)$", r"\2\1", s)
    s = _upper(s) or s
    m = re.fullmatch(r"((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(亿元|万元|千元|亿|万|元)(?:整)?", s)
    if not m or len(m[1]) > 25:
        return ""
    amount = Decimal(m[1].replace(",", "")).scaleb(_SCALE[m[2]])
    return format(amount.normalize(), "f") if amount > 0 else ""


def _value(key, s):
    if key == _NAME:
        # Do not guess the end of a cropped name from a subsequent, unlabelled OCR line.
        if (re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9()·&-]{3,120}", s)
                and re.search(r"(?:公司|集团|企业|合作社|中心|事务所|商行|银行|厂|分行|支行|研究院|店|经营部)(?:\([^()]+\))?$", s)
                and s.count("(") == s.count(")")):
            return s
    elif key == _CODE:
        if re.fullmatch("[0-9A-HJ-NPQRTUWXY]{18}", s.upper()):
            return s.upper()
    elif key == _FOUND:
        m = re.fullmatch(r"([0-9]{4})[年./-]([0-9]{1,2})[月./-]([0-9]{1,2})日?", s)
        if m:
            try:
                return date(*map(int, m.groups())).isoformat()
            except ValueError:
                pass
    elif key == _CAPITAL:
        return _capital(s)
    return ""


def extract(text):
    """Keep the recognized text provisional, with location on the same image or PDF page."""
    if not isinstance(text, str) or len(text) > 180000:
        raise ValueError("请提供不超过 18 万字符的营业执照识别文字。")
    records, warnings = [], set()
    values, locations, conflicts = {}, {}, set()
    page, position, pending = "原文", 0, None

    def flush():
        nonlocal values, locations, conflicts, pending
        if _NAME in conflicts or _CODE in conflicts:
            warnings.add("同一页的企业主体或信用代码存在冲突，已暂缓该页。请按企业拆分营业执照。")
        elif values:
            records.append({"values": values, "locations": locations})
            if not values.get(_NAME) or not values.get(_CODE):
                warnings.add("企业名称或信用代码未能完整识别，请对照同页原件核实主体。")
        values, locations, conflicts, pending = {}, {}, set(), None

    def put(key, raw, loc):
        if key in conflicts:
            return
        val = _value(key, raw) if len(raw) <= 180 else ""
        if not val:
            if key == _CAPITAL:
                warnings.add(f"{loc} 注册资本的人民币币种、金额或单位不明确，请对照原件手工核录。")
            else:
                warnings.add(f"{loc} {key}未能可靠识别，请核对原件。")
        elif key in values and values[key] != val:
            conflicts.add(key)
            del values[key], locations[key]
            warnings.add(f"{key}在同一页存在冲突，未采用。")
        elif key not in values:
            values[key], locations[key] = val, loc

    for raw in text.splitlines():
        line = raw.strip()
        section = re.fullmatch(r"【(PDF 第\s*[0-9]+\s*页|图\s*[0-9]+)(?:\s*本机OCR，待复核)?】", line)
        if section:
            flush()
            page, position = section[1], 0
            continue
        if line == "【本机OCR，待复核】":
            continue
        position += 1
        loc = f"{page} 第 {position} 行"
        if not line:
            pending = None
            continue
        line = re.sub(r"\s+", "", normalize("NFKC", line))
        if len(line) > 1500 or _DANGER.search(line):
            pending = None
            warnings.add("已跳过过长或含链接、指令、控制字符的文字。")
            continue
        matches = list(_LABEL.finditer(line))
        if pending and not matches:
            put(pending, line.strip(":;|"), loc)
        pending = None
        if not matches or matches[0].start() != 0 or matches[0][0] == "经营范围":
            continue
        for i, m in enumerate(matches):
            if m[0] == "经营范围":
                break
            key = _ALIASES.get(m[0])
            if not key:
                continue
            value = line[m.end():matches[i+1].start() if i+1 < len(matches) else len(line)].strip(":;|")
            if value:
                put(key, value, loc)
            elif i == len(matches)-1:
                pending = key
    flush()
    if not records:
        warnings.add("未识别到可定位的营业执照字段。请提供清晰、完整且摆正的执照图片或手工录入。")
    else:
        warnings.add("营业执照文字为候选值，请逐项对照原图核实企业全称、信用代码、成立日期和注册资本。")
    if len(records) > 1:
        warnings.add("存在多页营业执照候选，未跨页合并，请逐页核实主体。")
        if any(len({r["values"][k] for r in records if k in r["values"]}) > 1 for k in (_NAME, _CODE)):
            warnings.add("不同页面的企业名称或信用代码存在冲突，请按企业分拆后核验。")
    single = records[0]["values"] if len(records) == 1 else {}
    return {"subject": single.get(_NAME, ""), "code": single.get(_CODE, ""),
            "records": records, "warnings": sorted(warnings)}
