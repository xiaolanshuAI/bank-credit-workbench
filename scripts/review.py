"""本机资料定位清单。只检查填写情况，不验证原件、答复或授信结论。"""
import re
import string
import unicodedata

if __package__:
    from . import intake
else:
    import intake


def _text(value):
    """Keep zero, flatten line breaks and remove invisible formatting controls."""
    if value is None:
        return ""
    clean = "".join(
        " " if ch.isspace() else ch
        for ch in str(value)
        if ch.isspace() or unicodedata.category(ch) not in {"Cc", "Cf", "Cs"}
    )
    return " ".join(clean.split())


def _token(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


_PLACEHOLDERS = {
    "", "0", "无", "暂无", "不适用", "不详", "未知", "缺失", "未见", "未填",
    "未填写", "未明确", "未核实", "缺", "na", "none", "null", "tbd", "todo",
    "待定", "待查", "待复核", "待核", "待核实", "待核对", "待补", "待补充", "待提供",
    "待确认", "未提供", "未收到", "尚未提供", "暂未提供", "未补充", "待回复", "待答复",
    "附后", "见附件", "详见附件", "附件", "见原件", "见材料", "详见材料",
}
_PENDING = re.compile(
    r"^(?:资料来源|来源|原始依据|依据|原件|材料|资料|页码|定位|答复|回复|问题原文)?"
    r"(?:暂无|尚无|缺少|待补|待提供|待核|待确认|未提供|尚未提供|暂未提供|未填写|待答复|待回复)"
)


def _missing_origin(text):
    token = _token(text)
    return token in _PLACEHOLDERS or bool(_PENDING.match(token))


def _row(label, origin, problems=()):
    source = _text(origin)
    statuses = list(problems)
    if _missing_origin(source):
        statuses.append("待补来源")
    return {"label": label, "source": source, "status": "、".join(statuses) or "已标来源"}


def assess(c, mode, project):
    """Return one locator per entered field, statement, cash-flow period or question.

    Data entered for a feedback-only draft may still be evidence for its replies.
    Empty fields and unused business sections do not generate missing-source rows.
    """
    if mode not in ("both", "report", "feedback"):
        raise ValueError("核对范围应为 both、report 或 feedback")
    rows = []
    for group, fields in intake.GROUPS.items():
        if group == "项目贷款" and not project:
            continue
        values = c.get(group, {})
        refs = c.get("资料来源", {}).get(group, {})
        for field in fields:
            if _text(values.get(field)):
                rows.append(_row(field, refs.get(field)))

    for group, period, origin in (
        ("财务数据", "期末日期", "来源文件及页码"),
        ("项目现金流", "期间", "依据文件及定位"),
    ):
        if group == "项目现金流" and not project:
            continue
        for i, record in enumerate(c.get(group, []), 1):
            if not any(_text(record.get(k)) for k in intake.LISTS[group] if k != origin):
                continue
            date = _text(record.get(period)) or "期间待核"
            rows.append(_row(f"{group}第 {i} 期（{date}）", record.get(origin)))

    if mode != "report":
        for i, item in enumerate(c.get("审批反馈", []), 1):
            if not any(_text(item.get(k)) for k in intake.QUESTIONS):
                continue
            label = f"审批反馈第 {i} 条"
            number = _text(item.get("原编号"))
            if number:
                label += f"（{number}）"
            missing = []
            if _token(_text(item.get("问题原文"))) in _PLACEHOLDERS:
                missing.append("待补原文")
            answer = _token(_text(item.get("答复")))
            if answer in _PLACEHOLDERS or answer.startswith(("待补充依据后回复", "答复待补", "待回复")):
                missing.append("待补答复")
            need = _token(_text(item.get("待补材料")))
            if need not in {"无", "不适用", "无需补充", "无需补充材料"}:
                missing.append("待核补件" if need in _PLACEHOLDERS else "待补材料")
            rows.append(_row(label, item.get("依据文件及定位"), missing))
    return rows


# Numeric entities keep Markdown links, raw HTML, table separators and GFM
# autolinks inert while preserving the visible characters in rendered output.
_ESCAPE = str.maketrans({ch: f"&#{ord(ch)};" for ch in string.punctuation if ch not in "-/,"})


def escape_text(text):
    return _text(text).translate(_ESCAPE)


def markdown(rows):
    """Render a standalone UTF-8 friendly checklist with no active source links."""
    lines = [
        "# 资料来源核对表", "",
        "本表仅列已录入项目。“已标来源”仅表示填写了出处，仍须人工对照原件核实内容、定位及答复。"
        "本表不代表问题已解决或授信审批意见。", "",
    ]
    if not rows:
        lines.append("当前范围内尚无可核对的已录入项目。")
    else:
        lines.extend(["| 核对项目 | 资料来源及定位 | 填写状态 |", "| --- | --- | --- |"])
        for row in rows:
            cells = [(_text(row.get(k)) or "—").translate(_ESCAPE)
                     for k in ("label", "source", "status")]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
