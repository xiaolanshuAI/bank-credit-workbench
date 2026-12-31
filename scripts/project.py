"""项目贷款测算。输入金额均为人民币万元，以同一范围、同一情景、期次先后顺序列示。"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


def _text(x):
    return "" if x is None else str(x).strip()


def _number(x):
    s = unicodedata.normalize("NFKC", _text(x)).replace("−", "-")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1].strip()
    if not re.fullmatch(r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d{1,3})?", s):
        return None
    try:
        d = Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None
    if not d.is_finite() or d.adjusted() > 24 or d.as_tuple().exponent < -18:
        return None
    return d if d else Decimal(0)


def _money(d):
    if d is None:
        return "待补"
    integer, _, fraction = format(d, ",f").partition(".")
    return integer + "." + fraction.rstrip("0").ljust(2, "0")


def _ratio(d, scale=1):
    value = d * scale
    rendered = f"{value:.2f}"
    # 避免略有缺口的期次因四舍五入显示为恰好覆盖。
    if value != scale and Decimal(rendered) == scale:
        rendered = ("<" if value < scale else ">") + rendered
    if value and not Decimal(rendered.lstrip("<>")):
        rendered = "<0.01" if value > 0 else ">-0.01"
    return rendered + ("%" if scale == 100 else "")


def analyze(info, flows, amount):
    """返回项目测算字段、偿债明细表、补件与核对事项。"""
    with localcontext() as ctx:
        ctx.prec = 60
        ctx.rounding = ROUND_HALF_UP
        return _analyze(info or {}, flows or [], amount)


def _analyze(info, flows, amount):
    issues, rows = [], []

    def read(record, keys, label):
        result, missing, invalid = [], [], []
        for key in keys:
            raw = record.get(key)
            num = _number(raw)
            if num is None:
                (invalid if _text(raw) else missing).append(key)
            elif num < 0 and key != "可用于还本付息的现金流":
                invalid.append(key)
                num = None
            result.append(num)
        if missing:
            issues.append(f"{label}请补充{'、'.join(missing)}，金额为人民币万元。")
        if invalid:
            issues.append(f"{label}请核对{'、'.join(invalid)}的金额、符号及单位，暂不参与相关计算。")
        return result

    total, plan, actual, loan, other, spent = read(
        info, ("项目总投资", "计划资本金", "已到位资本金", "拟用本笔贷款", "其他资金", "累计完成投资"), "项目投资与筹资方面，")
    amount = _number(amount)
    if amount is not None and loan is not None and amount != loan:
        issues.append(f"申请金额{_money(amount)}万元与拟用本笔贷款{_money(loan)}万元不一致，请核实授信范围和项目分配。")
    if total == 0:
        issues.append("项目总投资填报为零，请核对投资概算及项目口径。")
    if plan == 0:
        issues.append("计划资本金填报为零，请核实资金方案及适用要求。")
    if None not in (total, spent) and spent > total:
        issues.append("累计完成投资超过项目总投资，请核对概算调整和实际支出凭证。")
    if None not in (plan, actual) and actual > plan:
        issues.append("已到位资本金超过计划资本金，请核对增资文件、实际到账及资金性质。")

    def percent(num, den):
        if den == 0:
            return "不适用"
        return "待补" if None in (num, den) else _ratio(num / den, 100)

    gap = None
    funding = []
    if None not in (total, plan, loan, other) and total > 0:
        gap = total - plan - loan - other
        if gap > 0:
            funding.append(f"计划资金缺口为{_money(gap)}万元。")
            issues.append(f"计划筹资少于总投资{_money(gap)}万元，请补充缺口资金来源及到位时间。")
        elif gap < 0:
            funding.append(f"计划资金超过总投资{_money(-gap)}万元。")
            issues.append("请核对其他资金是否重复包含资本金或本笔贷款，并复核总投资口径。")
        else:
            funding.append("计划资金合计与项目总投资相符。")
    else:
        funding.append("投资或资金来源数据待核，暂无法核对计划资金差额。")
    if None not in (plan, actual) and plan > actual:
        funding.append(f"已到位资本金较计划少{_money(plan-actual)}万元。")
        issues.append("请核对资本金入账凭证、后续出资计划与提款进度。")
    elif actual is not None and actual > 0:
        funding.append(f"填报的已到位资本金为{_money(actual)}万元，需与入账凭证核对。")

    fields = ("可用于还本付息的现金流", "期初贷款余额", "本期提款", "应还本金", "应付利息")
    previous = first = minimum = None
    drawn = Decimal(0)
    labels, low, short = set(), [], []
    incomplete = False
    for source in flows:
        if not source or not any(_text(source.get(k)) for k in ("期间", *fields, "依据文件及定位", "说明")):
            continue
        period = _text(source.get("期间"))
        label = period or f"第{len(rows)+1}行（期间待补）"
        if not period:
            issues.append(f"项目现金流{label}，请补充期间并核实排列顺序。")
        elif period in labels:
            issues.append(f"项目现金流期间“{period}”重复，请拆分情景或核对是否重复填报。")
        labels.add(period)
        if not _text(source.get("依据文件及定位")):
            issues.append(f"{label}请补充现金流和还本付息计划的依据文件及定位。")
        cash, opening, draw, principal, interest = read(source, fields, f"项目现金流（{label}）")
        if not rows:
            first = opening
        if previous is not None and opening is not None and opening != previous:
            issues.append(f"{label}期初贷款余额{_money(opening)}万元与上期末{_money(previous)}万元不衔接，请核对缺漏期或余额调整。")
        drawn = None if draw is None or drawn is None else drawn + draw
        closing = None
        if None not in (opening, draw, principal):
            closing = opening + draw - principal
            if closing < 0:
                issues.append(f"{label}应还本金超过期初贷款余额与本期提款合计，请核对还本计划。")
                closing = None
        previous = closing
        service = None if None in (principal, interest) else principal + interest
        ratio = "待补"
        if service == 0:
            ratio = "不适用"
        elif service is None or cash is None:
            incomplete = True
        else:
            coverage = cash / service
            ratio = _ratio(coverage)
            if minimum is None or coverage < minimum:
                minimum, low = coverage, [label]
            elif coverage == minimum:
                low.append(label)
            if cash < service:
                short.append(f"{label}差额{_money(service-cash)}万元")
                issues.append(f"{label}本息支出超过可偿债现金流{_money(service-cash)}万元，请核实补充偿债来源及到账时间。")
        rows.append([period or "待补", *map(_money, (cash, opening, draw, principal, interest, closing, service)), ratio])

    if first == 0 and drawn is not None and loan is not None and drawn != loan:
        issues.append(f"所列提款合计{_money(drawn)}万元与拟用本笔贷款{_money(loan)}万元不一致，请核实测算期间及贷款范围。")
    if previous and previous > 0:
        issues.append(f"所列末期期末贷款余额为{_money(previous)}万元，请核实后续还款安排及测算期限。")
    if not rows:
        issues.append("请补充项目分期可偿债现金流及贷款提款、还本付息计划，并注明测算依据。")
        summary = "未提供分期现金流与还本付息数据，偿债覆盖情况待核。"
    elif minimum is not None:
        summary = f"可测算期间中，{'、'.join(low)}的偿债备付率最低，为{_ratio(minimum)}倍。"
        if short:
            summary += "现金流不足以覆盖本息的期间及金额为" + "、".join(short) + "。"
        if incomplete:
            summary += "部分期间数据待补，无法判断全期覆盖情况。"
    elif incomplete:
        summary = "本息或可偿债现金流数据待补，暂无法计算偿债备付率。"
    else:
        summary = "所列期间均无应还本息，偿债备付率不适用。"
    return {"计划资本金占比": percent(plan, total), "资本金到位率": percent(actual, plan),
            "计划资金差额": _money(gap), "筹资分析": "".join(funding), "偿债分析": summary}, rows, issues
