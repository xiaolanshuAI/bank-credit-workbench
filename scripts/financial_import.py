"""Local financial-statement candidates from sources.py text, never formula results."""
import calendar
import datetime
from decimal import Decimal
import re
import unicodedata

if __package__:
    from . import intake
else:
    import intake

END, START, BASIS, UNIT = intake.FIN[:4]
_METRICS = {name: name for name in intake.FIN[5:]}
for _key, _names in {
    "资产总额": "总资产 资产总计 资产合计",
    "负债总额": "总负债 负债总计 负债合计",
    "所有者权益": "股东权益 净资产 所有者权益合计 股东权益合计 所有者权益总计 所有者权益(或股东权益)合计 所有者权益(或股东权益)总计",
    "流动资产": "流动资产合计 流动资产总计",
    "流动负债": "流动负债合计 流动负债总计",
    "应收账款": "应收帐款",
    "应付账款": "应付帐款",
    "营业收入": "营业总收入 营收",
    "经营活动现金流量净额": "经营活动产生的现金流量净额 经营活动产生的现金流净额 经营活动现金流净额 经营性现金流量净额 经营净现金流",
    "其中受限货币资金": "受限货币资金 其中:受限货币资金",
}.items():
    _METRICS.update(dict.fromkeys(_names.split(), _key))

_YEAR = r"(?:19|20)\d{2}"
_DATE = re.compile(r"(?<!\d)(" + _YEAR + r")[./-](\d{1,2})[./-](\d{1,2})(?!\d)")
_MONTH = re.compile(r"(" + _YEAR + r")年(?:(\d{1,2})月?[-至~—])?(\d{1,2})月")
_UNIT = re.compile(r"(?:金额单位|货币单位|(?<!编制)单位):?\(?(?:人民币)?(亿元|万元|千元|元)")
_TITLE = re.compile(r"资产负债表|利润表|损益表|现金流量表|财务报表")
_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_HEADER = re.compile(r"【(?:工作表 (.+)|PDF 第\s*(\d+)\s*页)】")
_CELL = re.compile(r"([A-Z]{1,3})(\d+)=(.*)")
_PERIOD = {"日期", "年度", "年份", "会计年度", "期间", "会计期间", "报告期", "期末日期", "报表日期", "截止日期", "年月"}
_CURRENT = {"期末余额", "年末余额", "期末数", "年末数", "本期金额", "本期数", "本年金额", "本期发生额", "本期", "本年", "本年累计", "本年累计金额", "本年累计数", "本月金额", "本月数"}
_PRIOR = re.compile(r"^(?:上期|上年|去年|期初|年初|年初数|年初余额|年初至上年)")
_AUX = {"附注", "附注号", "行号", "行次", "序号", "注释", "备注", "注释号"}


def _clean(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("−", "-")


def _metric(s):
    s = re.sub(r"^(?:[一二三四五六七八九十]+[、.]|\d+[、.]|[加减]:|其中:)", "", s)
    s = re.sub(r"\((?:人民币)?(?:元|千元|万元|亿元|净亏损.*|亏损.*)\)$", "", s)
    return _METRICS.get(s.rstrip(":"))


def _number(s):
    if len(s) > 55:
        return None
    s = s.lstrip("¥")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    if _NUMBER.fullmatch(s):
        return s.replace(",", "").lstrip("+")
    return None


def _period(s):
    """Only an explicit annual or range label supplies the start date."""
    try:
        s = re.sub(r"(\d{4})年(\d{1,2})月(\d{1,2})日", r"\1-\2-\3", s)
        dates = _DATE.findall(s)
        if len(dates) in (1, 2):
            days = [datetime.date(*map(int, parts)).isoformat() for parts in dates]
            if len(days) == 1:
                return {END: days[0]}
            if days[0] <= days[1] and re.search(r"至|到|~|—|[0-9]-[12]\d{3}", s):
                return {START: days[0], END: days[1]}
        if dates:
            return {}
        months = re.fullmatch(r"(\d{4})年(\d{1,2})月[-至~—](\d{4})年(\d{1,2})月", s)
        if months:
            y1, m1, y2, m2 = map(int, months.groups())
            if (y1, m1) <= (y2, m2):
                return {START: datetime.date(y1, m1, 1).isoformat(),
                        END: datetime.date(y2, m2, calendar.monthrange(y2, m2)[1]).isoformat()}
            return {}
        m = _MONTH.search(s)
        if m:
            year, first, last = m.groups()
            y, end = int(year), int(last)
            period = {END: datetime.date(y, end, calendar.monthrange(y, end)[1]).isoformat()}
            if first:
                if int(first) > end:
                    return {}
                period[START] = datetime.date(y, int(first), 1).isoformat()
            return period
        s = re.sub(r"(?:合并|单体|母公司)?(?:资产负债表|利润表|现金流量表|财务报表)", "", s)
        m = re.fullmatch(r"(?:年度|会计期间|报告期|会计年度|报表期间)?[:(]?(" + _YEAR + r")(?:年度?|年末)?\)?", s)
        if m:
            year = m[1]
            return {END: year+"-12-31", **({} if s.endswith("末") else {START: year+"-01-01"})}
    except ValueError:
        pass
    return {}


def _basis(s):
    s = re.sub(r"^(?:资产负债表|利润表|现金流量表|财务报表)\((合并|单体|母公司)\)$", r"\1", s)
    if s in ("单体", "个别", "母公司", "单体报表") or re.search(r"(?:单体|个别|母公司)(?:资产负债表|利润表|现金流量表|财务报表)|(?:报表口径|口径):?(?:单体|个别|母公司)", s):
        return "单体"
    if s in ("合并", "合并报表") or re.search(r"(?<!非)合并(?:资产负债表|利润表|现金流量表|财务报表)|(?:报表口径|口径):?合并", s):
        return "合并"
    return ""


def _rows(text):
    """Yield block, location prefix, and sparse integer columns with exact locators."""
    block, sheet, prefix = 0, False, "文本"
    line_no = 0
    for original in text.splitlines():
        line = original.strip()
        match = _HEADER.fullmatch(line)
        if match:
            block += 1
            line_no = 0
            sheet = bool(match[1])
            prefix = "工作表 " + match[1] if sheet else f"PDF 第 {match[2]} 页"
            continue
        line_no += 1
        if not line:
            continue
        row = {}
        if sheet:
            for cell in re.split(r"\s+(?=[A-Z]{1,3}\d+=)", line):
                m = _CELL.fullmatch(cell)
                if m:
                    col = 0
                    for ch in m[1]:
                        col = col * 26 + ord(ch) - 64
                    row[col] = (_clean(m[3]), f"{prefix}!{m[1]}{m[2]}")
        else:
            line = unicodedata.normalize("NFKC", line)
            line = re.sub(r"\s*:\s*(?=[(¥+\d-])", " ", line)
            line = re.sub(r"(?<=[年月日\d])\s*至\s*(?=\d)", "至", line)
            parts = re.split(r"\s*\|\s*|\t", line.strip("|")) if "|" in line or "\t" in line else line.split()
            row = {i: (_clean(v), f"{prefix}第 {line_no} 行") for i, v in enumerate(parts, 1)}
        if row:
            yield block, prefix, row


def _identity(joined, names, codes):
    for m in re.finditer(r"(?:统一社会信用代码|统一信用代码|纳税人识别号):?([A-Z0-9]{18})(?![A-Z0-9])", joined.upper()):
        codes.add(m[1])
    m = re.search(r"(?:编制单位|企业名称|公司名称|单位名称|编报单位|编制企业):?([^:,;，。]{2,90}?(?:公司|合伙企业\([^)]+\)))(?=$|\d|[,;。]|报告|截至|日期|单位|统一|金额|币种|编制|报表)", joined)
    if m:
        names.add(m[1])
    elif re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9()]{2,60}(?:有限责任公司|有限公司)", joined):
        names.add(joined)


def extract(text):
    """Extract review candidates without converting units or evaluating formulas."""
    names, codes, warnings, facts = set(), set(), {}, []
    def warn(message):
        warnings[message] = None

    def take(key, obj, meta, partition):
        raw, locator = obj
        number = _number(raw)
        if number is not None:
            facts.append((dict(meta), partition, key, number, locator))
        elif raw and not re.fullmatch(r"[-—–/]+", raw):
            warn(f"{locator} 的{key}不是可直接核录的金额，已跳过。")

    last = None
    for block, prefix, row in _rows(text):
        if block != last:
            last = block
            global_meta, periods, vertical, skipped, width = {}, {}, {}, set(), 0
            scope = _basis(_clean(prefix.removeprefix("工作表 ")))
            if scope:
                global_meta[BASIS] = (scope, prefix)
        vals = {i: v for i, (v, _) in row.items()}
        first = min(row)
        joined = "".join(vals.values())
        loc = row[first][1]
        _identity(joined, names, codes)
        if "公式或错误值待核" in joined:
            warn("含公式或错误值的单元格不参与取数，请核对原表。")
        if "本机OCR" in joined:
            warn("含本机 OCR 识别内容，请逐项核对原页列序及正负号。")
        metrics = {i: name for i, s in vals.items() if (name := _metric(s))}
        # A table of periods down the first column and metrics across the top.
        if metrics and (any(s in _PERIOD for s in vals.values()) or
                        len(metrics) > 1 and all(_number(s) is None for s in vals.values())):
            vertical = {i: (k if k not in _PERIOD else END) for i, k in vals.items()
                        if k in _PERIOD or k in (START, BASIS, UNIT)}
            vertical.update(metrics)
            periods, skipped = {}, set()
            width = len(row)
            continue
        if (width and not prefix.startswith("工作表 ") and len(row) != width and
                (metrics or vertical and any(_number(s) for s in vals.values()))):
            warn(f"{loc} 表头与金额列未对齐，请核对原页。")
            continue
        if vertical and not metrics and any(i in row and _number(vals[i]) is not None
                                            for i, k in vertical.items() if k in intake.FIN[5:]):
            meta = dict(global_meta)
            for i, field in vertical.items():
                if i not in row:
                    continue
                s, at = row[i]
                if field == END:
                    meta.update({k: (v, at) for k, v in _period(s).items()})
                elif field == START and END in _period(s):
                    meta[START] = (_period(s)[END], at)
                elif field == BASIS and _basis(s):
                    meta[BASIS] = (_basis(s), at)
                elif field == UNIT and s.removeprefix("人民币") in ("元", "千元", "万元", "亿元"):
                    meta[UNIT] = (s.removeprefix("人民币"), at)
            for i, key in vertical.items():
                if i in row and key in intake.FIN[5:]:
                    take(key, row[i], meta, (block, loc))
            continue
        if metrics:
            vertical = {}
            cols = list(metrics)
            for j, i in enumerate(cols):
                edge = cols[j+1] if j+1 < len(cols) else max(row)+1
                available = [n for n in row if i < n < edge and n not in skipped]
                targets = [n for n in available if n in periods] if periods else available
                if not periods and len(targets) > 1:
                    warn(f"{loc} 有多列金额但没有明确期间，未自动分配。")
                    continue
                if not prefix.startswith("工作表 ") and periods:
                    expected = [n for n in periods if i < n < (cols[j+1] if j+1 < len(cols) else float("inf"))]
                    if len(targets) != len(expected):
                        warn(f"{loc} 表头与金额列未对齐，请核对原页。")
                        continue
                for n in targets:
                    meta = {**global_meta, **periods.get(n, {})}
                    unit = re.search(r"\((?:人民币)?(亿元|万元|千元|元)\)$", vals[i])
                    if unit:
                        meta[UNIT] = (unit[1], row[i][1])
                    take(metrics[i], row[n], meta, (block, n))
            continue

        if _TITLE.search(joined) and not any(_number(v) for v in vals.values()):
            periods, vertical, skipped, width = {}, {}, set(), 0
        label = vals[first].rstrip(":")
        for i, (s, at) in row.items():
            m = _UNIT.search(s)
            if m:
                global_meta[UNIT] = (m[1], at)
            b = _basis(s)
            if b and label not in (BASIS, "口径"):
                global_meta[BASIS] = (b, at)
        if (unit := _UNIT.search(joined)) and not any(_UNIT.search(s) for s in vals.values()):
            global_meta[UNIT] = (unit[1], loc)
        if label in (START, "起始日期", "期初日期", BASIS, "口径", UNIT, "单位"):
            pairs = [(i, s, at) for i, (s, at) in row.items() if i != first]
            for i, s, at in pairs:
                if label in (START, "起始日期", "期初日期"):
                    key, val = START, _period(s).get(END)
                elif label in (BASIS, "口径"):
                    key, val = BASIS, _basis(s)
                else:
                    key, val = UNIT, s.removeprefix("人民币")
                    if val not in ("元", "千元", "万元", "亿元"):
                        continue
                if val:
                    target = periods.setdefault(i, {}) if len(pairs) > 1 or i in periods else global_meta
                    target[key] = (val, at)
            continue

        dates = {i: {k: (v, at) for k, v in date.items()}
                 for i, (s, at) in row.items() if (date := _period(s))}
        if dates and (len(dates) > 1 or label in ("项目", "资产", "科目", "指标", "项目名称")):
            periods, vertical = dates, {}
            skipped, width = set(row) - set(dates), len(row)
        elif len(dates) == 1:
            global_meta.update(next(iter(dates.values())))
        elif any(s in _CURRENT or _PRIOR.match(s) for s in vals.values()):
            cumulative = any("本年累计" in s for s in vals.values())
            periods, skipped, vertical, width = {}, set(), {}, len(row)
            for i, (s, at) in row.items():
                if s in _CURRENT and not (cumulative and s.startswith("本月")):
                    periods[i] = {}
                    if s.startswith("本年累计") and END in global_meta:
                        periods[i][START] = (global_meta[END][0][:4]+"-01-01", at)
                elif _PRIOR.match(s) or s.startswith("本月") or s in _AUX:
                    skipped.add(i)
                    if s not in _AUX:
                        warn("未将年初、上期或并列的本月列推定为完整报告期，请对照原表补录。")
        else:
            skipped.update(i for i, s in vals.items() if s in _AUX)
    if len(names) > 1 or len(codes) > 1:
        warn("检测到多个编制主体或身份代码，未合并财务数据，请按企业拆分。")
        return {"subject": "", "code": "", "records": [], "warnings": list(warnings)}
    records = _combine(facts, warn)
    return {"subject": next(iter(names), ""), "code": next(iter(codes), ""),
            "records": records, "warnings": list(warnings)}


def _combine(facts, warn):
    records, rejected, bases = {}, set(), {}
    starts = {}
    for meta, *_ in facts:
        if END in meta and START in meta:
            starts.setdefault(meta[END][0], set()).add(meta[START][0])
    for meta, partition, key, number, at in facts:
        end, basis, unit = (meta.get(k, ("",))[0] for k in (END, BASIS, UNIT))
        bucket = (end or partition, basis, unit)
        if len(starts.get(end, ())) > 1:
            bucket += (meta.get(START, ("",))[0],)
            warn("同一报告日存在不同的期间起始日，已分列，请区分当期与累计数。")
        if end:
            bases.setdefault(end, set()).add((basis, unit))
        rec = records.setdefault(bucket, {"values": {}, "locations": {}})
        values, locations = rec["values"], rec["locations"]
        for field, (value, loc) in [*meta.items(), (key, (number, at))]:
            slot = (bucket, field)
            if slot in rejected:
                continue
            if field in values:
                old = values[field]
                if old != value and (field in intake.FIN[:4] or Decimal(old) != Decimal(value)):
                    warn(f"{field}在{locations[field]}与{loc}不一致，已暂缓取数。")
                    rejected.add(slot)
                    values.pop(field)
                    locations.pop(field)
            else:
                values[field], locations[field] = value, loc
    if any(len(b) > 1 for b in bases.values()):
        warn("同一报告日存在不同或缺失的口径、单位，已分列，未进行换算。")
    out = [r for r in records.values() if any(k in r["values"] for k in intake.FIN[5:])]
    for field in (END, START, BASIS, UNIT):
        if any(field not in r["values"] for r in out):
            warn(f"部分候选缺少{field}，请核对原表后补充。")
    return out
