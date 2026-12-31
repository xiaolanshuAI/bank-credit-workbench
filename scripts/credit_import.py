"""Conservative, offline enterprise-credit candidates from sources.read_source text."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import re
from unicodedata import normalize

import intake

_SUBJECT, _DATE, _UNIT = intake.CREDIT[:3]
_CODE = "统一社会信用代码"
_MONEY = set(intake.CREDIT[3:6] + ["相关还款责任余额"])
_ALIASES = {
    _SUBJECT: "报告主体名称 企业名称 企业全称 公司名称 企业(机构)名称 主体名称 被查询企业名称 被查询企业 被查询人名称 被查询者名称 被查询单位名称 被查询对象名称 借款企业名称 征信主体",
    _CODE: "统一信用代码 统一社会信用代码证号 统一社会信用代码/组织机构代码",
    _DATE: "信用报告日期 征信报告日期 报告时间 报告生成时间 报告生成日期 报告出具日期 报告出具时间",
    _UNIT: "单位 金额计量单位 货币单位 金额单位为",
    "未结清信贷余额": "未结清信贷业务余额 未结清信贷交易余额 未结清贷款余额 未结清信贷总余额 未结清信贷余额合计 未结清信贷业务余额合计 未结清贷款余额合计 信贷余额",
    "授信总额": "授信总额度 总授信额度 授信额度合计 授信金额合计 授信额度总额 授信额度 授信总金额",
    "当前逾期金额": "当前逾期余额 当前逾期总额 当前逾期金额合计 当前逾期未还金额 现有逾期金额 当期逾期金额 目前逾期金额",
    "历史逾期及结清情况": "历史逾期 历史逾期情况 历史逾期记录 历史逾期及结清记录 历史逾期与结清情况 逾期历史 历史逾期金额 历史逾期笔数 历史逾期次数",
    "关注及不良类情况": "关注及不良情况 关注类及不良类情况 关注类余额 不良类余额 不良贷款余额 关注类情况 不良类情况",
    "相关还款责任余额": "相关还款责任总余额 相关还款责任余额合计 相关还款责任金额 承担相关还款责任余额 负有还款责任的信贷余额",
    "对外担保明细": "对外担保情况 对外担保记录 对外担保 对外担保余额 对外担保金额 对外担保笔数",
    "查询记录及统计期间": "查询记录 查询情况 查询记录及期间 查询记录及统计期 机构查询记录",
    "异常情况说明": "异常情况 异常说明 异议说明 征信异常情况",
    "报告范围与完整性": "报告范围及完整性 报告范围 报告完整性",
}
_NAMES = {name: key for key, others in _ALIASES.items() for name in [key, *others.split()]}
_INLINE = re.compile(r"(?:^|[\s|;,])(" + "|".join(map(re.escape, sorted(_NAMES, key=len, reverse=True))) +
                     r"|[一-鿿]{2,18})(\([^():]{1,10}\))?\s*:\s*")
_UNIT_RE = r"(?:人民币)?(亿元|万元|千元|元)"
_NUMBER = re.compile(r"(?:人民币|¥)?([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(\.[0-9]+)?(?:" + _UNIT_RE + r")?")
_CELL = re.compile(r"^([A-Z]{1,3})([0-9]+)=(.*)$")
_FORMULA = "【公式或错误值待核】"
_BALANCE = re.compile(r"(?:余额|余额合计|金额|数值|数据)(?:\((" + _UNIT_RE + r")\))?")
_ROWS = {"未结清信贷业务": "未结清信贷余额", "未结清信贷": "未结清信贷余额",
         "相关还款责任": "相关还款责任余额", "当前逾期": "当前逾期金额"}


def _clean(s):
    return normalize("NFKC", s).strip()


def _header(text):
    label = re.sub(r"\s+", "", text).rstrip(":")
    if label in _NAMES:
        return _NAMES[label], label, ""
    match = re.fullmatch(r"([^()]+)(?:\(([^()]+)\))?", label)
    if match and match[1] in _NAMES:
        return _NAMES[match[1]], match[1], match[2] or ""
    return None


def _date(text):
    m = re.fullmatch(r"([0-9]{4})[./年-]([0-9]{1,2})[./月-]([0-9]{1,2})日?(?:[ T][0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?)?", text)
    if not m:
        m = re.fullmatch(r"([0-9]{4})([0-9]{2})([0-9]{2})", text)
    if m:
        try:
            return date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    return ""


def _rows(text):
    """Yield sheet/page boundary, then rows of (column, raw value, evidence location)."""
    sheet, page, line = "", "", 0
    for raw in text.splitlines():
        raw = raw.strip()
        s = re.fullmatch(r"【工作表 (.+)】", raw)
        p = re.fullmatch(r"【PDF 第\s*([0-9]+)\s*页】", raw)
        if s or p:
            sheet, page, line = s[1] if s else "", p[1] if p else "", 0
            yield None
            continue
        line += 1
        if not raw:
            continue
        if sheet:
            cells = []
            for part in re.split(r"(?:　|\t| +)(?=[A-Z]{1,3}[0-9]+=)", raw):
                cell = _CELL.fullmatch(part)
                if cell:
                    cells.append((cell[1], _clean(cell[3]), f"{sheet}!{cell[1]}{cell[2]}"))
            yield cells
        else:
            loc = (f"PDF 第 {page} 页 " if page else "") + f"第 {line} 行"
            yield [(0, _clean(raw), loc)]


def extract(text):
    """Return one candidate report at most. Never merge contradictory borrowers or dates."""
    warnings, seen = [], defaultdict(dict)
    units, amounts = {}, {}
    invalid_unit = False

    def warn(message):
        if len(warnings) < 30 and message not in warnings:
            warnings.append(message)

    def add(key, value, loc):
        # Equal numeric values can be printed with different decimal places.
        norm = Decimal(value) if key in _MONEY else value
        seen[key].setdefault(norm, (value, loc))

    def record(header, value, loc, unit_loc=None):
        nonlocal invalid_unit
        key, label, suffix = header
        value = value.strip(" \t:|;")
        compact = re.sub(r"\s+", "", value)
        if compact in ("", "—", "-", "--", "/", "待核", "待补") or _FORMULA in value:
            return
        if value.startswith(("=", "#")):
            warn(f"{loc} 为公式或错误值，未取数。")
            return
        if key == _SUBJECT:
            value = compact if (2 <= len(compact) <= 120 and re.search(r"[一-鿿]", compact)
                                and not re.search(r"[:,;|=<>]", compact) and not _header(compact)) else ""
        elif key == _CODE:
            value = compact.upper() if re.fullmatch("[A-Za-z0-9]{18}", compact) else ""
        elif key == _DATE:
            value = _date(value)
        elif key == _UNIT:
            unit = re.fullmatch(_UNIT_RE, compact)
            if not unit:
                if re.search("元|币|美元|港|USD|CNY|RMB", compact, re.I):
                    invalid_unit = True
                return
            value = unit[1]
        elif key in _MONEY:
            # Never concatenate adjacent count and amount columns into one number.
            number = _NUMBER.fullmatch(re.sub(r"\s+(?=人民币|亿元|万元|千元|元)", "", value))
            header_unit = re.fullmatch(_UNIT_RE, suffix)
            if suffix and not header_unit:
                warn(f"{loc} 的{label}单位不明确，未引用。")
                return
            if not number or len(number[1]) > 29 or len(number[2] or "") > 17:
                warn(f"{loc} 的{label}不是明确的单一金额，未引用。")
                return
            unit = number[3] or (header_unit[1] if header_unit else "")
            if number[3] and header_unit and number[3] != header_unit[1]:
                invalid_unit = True
            if unit:
                units.setdefault(unit, unit_loc if header_unit and not number[3] else loc)
            amounts[key] = amounts.get(key, False) or bool(unit)
            value = number[1].replace(",", "") + (number[2] or "")
        elif len(value) > 1200:
            warn(f"{loc} 的{label}内容过长，请人工核对。")
            return
        elif label != key:
            value = label + (f"({suffix})" if suffix else "") + "：" + value
        if value:
            add(key, value, loc)
        else:
            warn(f"{loc} 的{key}格式不明确，未引用。")

    def inline(token, loc):
        matches = list(_INLINE.finditer(token))
        if not matches or matches[0].start() != 0 or not any(m[1] in _NAMES for m in matches):
            return False
        for i, m in enumerate(matches):
            end = matches[i+1].start() if i+1 < len(matches) else len(token)
            raw = token[m.end():end].strip().rstrip(";,|")
            if raw and m[1] in _NAMES:
                record(_header(m[1] + (m[2] or "")), raw, loc)
        return any(token[m.end():].strip() for m in matches)

    layout, width, balance = {}, 0, None
    for row in _rows(text or ""):
        if not row:
            layout, balance = {}, None
            continue
        for col, token, loc in row:
            if _FORMULA in token:
                warn(f"{loc} 为公式或错误值，未取数。")
            if "【本机OCR" in token:
                warn("含本机 OCR 文字，须逐项对照原图核实表头、金额和主体。")
        pdf = isinstance(row[0][0], int)
        if pdf:
            _, token, loc = row[0]
            if inline(token, loc):
                layout, balance = {}, None
                continue
            if not _header(token) and not (layout and width == 1):
                parts = re.split(r"[\s|;]+", token.strip(" |;"))
                row = [(i, word, loc) for i, word in enumerate(parts)]
        else:
            if any(":" in v and not _header(v) and _INLINE.match(v) for _, v, _ in row):
                for _, token, loc in row:
                    inline(token, loc)
                layout, balance = {}, None
                continue
        if row[0][1] in ("项目", "项目名称", "指标", "指标名称", "业务类型", "业务种类", "科目", "类别"):
            columns = [(col, m[1] or "", loc) for col, token, loc in row if (m := _BALANCE.fullmatch(token))]
            layout, balance = {}, columns[0] if len(columns) == 1 else None
            width = len(row)
            if len(columns) > 1:
                warn(f"{row[0][2]} 有多个金额列，请核对列标题。")
            if columns:
                continue
        if balance:
            col, suffix, origin = balance
            label = row[0][1]
            header = _header(_ROWS.get(label, label))
            if header and header[0] in _MONEY:
                if pdf and width != len(row):
                    warn(f"{row[0][2]} 与表头列数不符，未取数。")
                else:
                    for c, value, loc in row[1:]:
                        if c == col:
                            if suffix and header[2] and suffix != header[2]:
                                invalid_unit = True
                            record((header[0], header[1], suffix or header[2]), value, loc, origin)
                continue
            if header:
                balance = None
        labels = {col: (h, loc) for col, token, loc in row if (h := _header(token))}
        if not labels and layout:
            if pdf and len(row) != width:
                warn(f"{row[0][2]} 与表头列数不符，未取数。")
                layout = {}
                continue
            for col, token, loc in row:
                if col in layout:
                    header, origin = layout[col]
                    record(header, token, loc, origin)
            if width == 1:
                layout = {}
            continue
        layout = {}
        if not labels:
            continue
        positions = [i for i, cell in enumerate(row) if cell[0] in labels]
        has_pairs = all(
            (positions[j+1] if j+1 < len(positions) else len(row)) > i+1 for j, i in enumerate(positions))
        if not has_pairs or all(c in labels or re.search("笔数|次数|账户数|家数|机构数|序号|户数|余额$|金额$", v)
                                for c, v, _ in row):
            layout, width = labels, len(row)
            continue
        for j, pos in enumerate(positions):
            header, origin = labels[row[pos][0]]
            items = row[pos+1:positions[j+1] if j+1 < len(positions) else len(row)]
            _, value, loc = items[0]
            if len(items) > 1:
                if len(items) == 2 and re.fullmatch(_UNIT_RE, items[1][1]):
                    value += items[1][1]
                elif pdf and header[0] not in _MONEY:
                    value = " ".join(v for _, v, _ in items)
                elif any(_NUMBER.fullmatch(v) for _, v, _ in items[1:]):
                    warn(f"{loc} 附近存在多个数值，{header[0]}请人工确认。")
                    continue
            record(header, value, loc, origin)

    result = dict(subject="", code="", records=[], warnings=warnings)
    if any(len(seen[k]) > 1 for k in (_SUBJECT, _CODE, _DATE)):
        warn("报告主体、统一社会信用代码或报告日期存在冲突，未合并。请按企业和报告日期分别导入。")
        return result
    for key, choices in seen.items():
        if len(choices) > 1:
            warn(f"{key}存在冲突，已暂缓该项。请对照原件核实。")
    result["subject"] = next(iter(seen[_SUBJECT]), "")
    result["code"] = next(iter(seen[_CODE]), "")
    if not any(seen.get(k) for k in intake.CREDIT[3:]) and not re.search("征信|信用报告|信贷|报告主体", text or ""):
        warn("未识别到明确的企业征信项目。")
        return result
    for u, loc in seen[_UNIT].values():
        units.setdefault(u, loc)
    if invalid_unit or len(units) > 1:
        warn("金额单位冲突或币种不明确，已暂缓全部余额、金额和授信总额。")
        for key in _MONEY | {_UNIT}:
            seen[key].clear()
    elif units and not seen[_UNIT]:
        unit, origin = next(iter(units.items()))
        add(_UNIT, unit, origin)
        for key, explicit in amounts.items():
            if not explicit:
                seen[key].clear()
                warn(f"{key}未单独注明单位，未套用其他项目的单位。")
    elif amounts and not units:
        warn("金额单位待核实，不能默认按元或万元使用。")
    values, locations = {}, {}
    for key in intake.CREDIT:
        if len(seen[key]) == 1:
            values[key], locations[key] = next(iter(seen[key].values()))
    if values:
        result["records"].append(dict(values=values, locations=locations))
        if not result["subject"]:
            warn("未识别报告主体，请核实信用报告首页和企业全称。")
        if not values.get(_DATE):
            warn("报告日期待补，请对照报告首页核实。")
    else:
        warn("未找到可明确定位的征信数据，请对照原件手工补录。")
    return result
