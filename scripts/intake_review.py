"""Local candidate review. No browser sessions, remote resources or model clients."""
from datetime import datetime, timezone, date
import base64
import io
from pathlib import Path
import re
from unicodedata import normalize
from urllib.parse import urlsplit
import intake
import sources

BASIC = ["企业名称", "统一社会信用代码", "成立日期", "注册资本"]
FIELDS = {"license": BASIC, "enterprise": BASIC + ["股权结构与实际控制人", "主营业务"],
          "finance": [k for k in intake.FIN if k != "来源文件及页码"], "credit": intake.CREDIT}
PAGES = {"企查查": "qcc.com", "企业预警通": "qyyjt.cn"}
SECRET = re.compile(r"cookie\s*[:=]|set-cookie|authorization\s*[:=]|bearer\s+|(?:token|access[_-]?token|sid|session(?:id)?|ticket|auth|password|密码|口令|验证码|密钥)\s*[:：=]|[?&][^ \n]+=", re.I)


def norm(s):
    return " ".join(normalize("NFKC", str(s or "")).strip().split()).casefold()


def provenance(info):
    """A supplied citation is text, never a network target. Do not keep query strings."""
    agency, url, stamp = [str(info.get(k, "")).strip() for k in ("agency","url","queriedAt")]
    if not re.fullmatch(r"[\w（）()· \-]{2,48}", agency) or SECRET.search(agency):
        raise ValueError("来源待核对，请填写提供数据的机构或网站名称。")
    if not re.fullmatch(r"https://(?:[A-Za-z0-9-]+\.)+[a-zA-Z]{2,32}/[\w.\-~/]{1,350}", url) or SECRET.search(url) or re.search(
        r"token|session|ticket|login|password|oauth|(?:^|/)\.\.?(?:/|$)",url,re.I):
        raise ValueError("来源待核对。仅填可定位原文的 HTTPS 详情路径，勿含账号、查询参数、登录信息或片段。")
    host = urlsplit(url).hostname
    for name, domain in PAGES.items():
        if (name in agency) != (host == domain or host.endswith("." + domain)):
            raise ValueError("来源机构与站点域名不符，待核对。")
    try:
        when = datetime.fromisoformat(stamp.replace("Z","+00:00"))
        if not when.tzinfo or when > datetime.now(timezone.utc) or when.year < 1990:
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError("查询时间待核对，请填写实际查询时间（含时区），不能晚于当前时间。") from None
    return dict(agency=agency,url=url,queriedAt=when.isoformat(timespec="seconds"))


def license_pages(raw, ext):
    """Raster preview only. No embedded PDF viewer, scripts, links or metadata."""
    from PIL import Image, ImageOps
    out = []
    def add(im):
        if im.width * im.height > 42_000_000:
            raise ValueError("图片超过 4200 万像素，请缩小后重试。")
        im.thumbnail((2100,2100))
        im = ImageOps.exif_transpose(im).convert("RGBA")
        canvas = Image.new("RGB", im.size, "white")
        canvas.paste(im,mask=im.getchannel("A"))
        buffer = io.BytesIO()
        canvas.save(buffer, "JPEG", quality=89)
        out.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
    if ext == ".pdf":
        import pypdfium2
        with pypdfium2.PdfDocument(raw) as pdf:
            if not 1 <= len(pdf) <= 4:
                raise ValueError("营业执照请按单一主体拆分为 1 至 4 页。")
            for i in range(len(pdf)):
                page = pdf[i]
                try:
                    bitmap = page.render(scale=min(3,2100/max(page.get_size())))
                    try:
                        add(bitmap.to_pil())
                    finally:
                        bitmap.close()
                finally:
                    page.close()
    else:
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG"]) as im:
            add(im)
    return out


def read(name, raw, kind):
    import company_import, financial_import, credit_import, license_import
    parsers={"enterprise":company_import, "license":license_import,
             "finance":financial_import, "credit":credit_import}
    name=Path(name.replace("\\","/")).name
    ext=Path(name).suffix.lower()
    allowed={"enterprise":(".txt",".csv",".xlsx",".pdf"),"license":(".jpg",".jpeg",".png",".pdf")}
    if kind in FIELDS and ext not in allowed.get(kind,(".xlsx",".pdf")):
        raise ValueError("文件类型不匹配，请按入口提示选择支持的文件。旧版 Excel 请先另存为 .xlsx。")
    pages=[]
    if kind=="license":
        if not raw or len(raw)>sources.MAX_FILE:
            raise ValueError("请导入 30 MB 以内的非空图片或 PDF。")
        try:
            pages=license_pages(raw,ext)
        except ValueError:
            raise
        except Exception:
            raise ValueError("无法预览执照原件，请检查文件类型、密码或重新扫描。") from None
    try:
        doc=sources.read_source(name,raw,"material")
    except ValueError as exc:
        if not pages:
            raise
        doc=dict(name=name,text="",warnings=[str(exc),"未能自动识别。请对照预览补正或换清晰原件。"],case=None,inventory=[])
    text=doc["text"]
    if doc["case"] is not None:
        if kind!="material":
            raise ValueError("配套录入表请从通用“选择文件”入口导入，避免与单项材料混用。")
        return doc
    if kind=="material" and ext in (".xlsx",".pdf",".png",".jpg",".jpeg"):
        marks = [key for key,pattern in (
            ("credit",r"企业信用报告|企业征信|征信报告|未结清信贷余额|当前逾期金额|相关还款责任余额"),
            ("finance",r"资产负债表|利润表|现金流量表|资产总[计额]|负债合计|营业收入|净利润"),
            ("license",r"营业执照.{0,6}(?:副本)?")) if re.search(pattern,text)]
        if "license" in marks and ext!=".xlsx":
            return read(name,raw,"license")
        if len(marks)==1:
            kind=marks[0]
        elif len(marks)>1:
            raise ValueError("同时出现财务及征信标记。请拆分后从对应入口导入，未加入模型附件。")
    if kind not in FIELDS:
        return doc
    if kind=="enterprise" and (SECRET.search(norm(text)) or SECRET.search(norm(name)) or re.search(r"<(?:html|script|iframe|form|body)\b",text,re.I)):
        raise ValueError("请删除登录信息、带参数的链接或网页源码，只导入获准使用的企业字段。")
    result=parsers[kind].extract(text)
    records=result["records"]
    if len(records)>30:
        raise ValueError("候选过多，请按本案主体及报告期间拆分后导入。")
    if kind=="enterprise":
        # Discard copied page text, including non-field navigation, account labels and links.
        doc["text"]=""
    if not records:
        result["warnings"].append("未识别出可安全填入的字段。空白项须对照原件补正，不代表零或无异常。")
    for row in records:
        row["missing"]=[k for k in FIELDS[kind] if not row["values"].get(k)]
    result["blocked"]=(kind!="finance" and len(records)>1 or
                       any("多个编制主体" in w or "报告主体、统一社会信用代码或报告日期存在冲突" in w
                           for w in result["warnings"]))
    if kind=="license" and any("冲突" in w or "多份" in w or "多个主体" in w for w in result["warnings"]):
        result["blocked"]=True
    result.update(kind=kind,fields=FIELDS[kind])
    doc.update(extraction=result,pages=pages)
    return doc


def verify_subject(basic, name, code):
    for k,v in zip(BASIC,(name,code)):
        if norm(basic.get(k)) and norm(v) and norm(basic[k])!=norm(v):
            raise ValueError(k+"与案卷主体冲突，待核对。未写入任何字段，请分案或更换原件。")


def accept(case,p):
    """Return a sparse change set, never the raw material or a replacement case."""
    if p.get("confirmed") is not True:
        raise ValueError("请对照原件确认主体、字段和来源。")
    data=p["extraction"]
    kind=data["kind"]
    keys=FIELDS[kind]
    basic=case["企业与申请"]
    if data.get("blocked"):
        raise ValueError("主体、记录或期间冲突，待核对，请分开文件后重试。")
    verify_subject(basic,data.get("subject"),data.get("code"))
    original=data.get("records") or [dict(values={},locations={})]
    rows=p["edited"]
    if len(rows)!=len(original) or len(rows)>(4 if kind=="finance" else 1):
        raise ValueError("记录数量不符，请按主体分开，每次最多四期财务报表。")
    company=kind in ("enterprise","license")
    label=p["filename"]
    note=None
    if kind=="enterprise":
        if SECRET.search(norm(label)) or any(SECRET.search(norm(v)) for row in rows for v in row.values()):
            raise ValueError("企业资料不得包含登录信息，请检查更正内容。")
        note=provenance(p.get("source",{}))
        label+=f" · {note['agency']} · 查询于 {note['queriedAt']} · {note['url']}"
    if kind!="license" and not norm(basic.get("企业名称")):
        raise ValueError("请先输入或确认本案企业全称。")
    group={"finance":"财务数据","credit":"企业征信"}.get(kind,"企业与申请")
    incoming={"资料来源":{},"核对事项":[]}
    for origin,edit in zip(original,rows):
        old=origin["values"]
        values={k:str(edit[k]).strip() for k in keys if k in edit and str(edit[k]).strip()}
        if not values:
            continue
        verify_subject(basic,old.get("企业名称") or old.get("报告主体"),old.get("统一社会信用代码"))
        verify_subject(basic,values.get("企业名称") or values.get("报告主体"),values.get("统一社会信用代码"))
        if company and not values.get("企业名称"):
            raise ValueError("请对照原件补全企业名称。")
        if company and values.get("统一社会信用代码") and not re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}",values["统一社会信用代码"]):
            raise ValueError("统一社会信用代码格式待核对，请修正或留空。")
        if kind=="credit" and not values.get("报告主体"):
            raise ValueError("请对照征信报告首页补充报告主体。")
        for key in ("报告日期","期末日期","期间起始日","成立日期"):
            if values.get(key):
                try:
                    values[key]=date.fromisoformat(values[key]).isoformat()
                except ValueError:
                    raise ValueError(key+" 应为 YYYY-MM-DD 格式。") from None
        if kind=="finance":
            if values.get("报表口径") not in ("合并","单体") or not values.get("期末日期"):
                raise ValueError("财务期末日期、报表口径（单体或合并）待核对，请按原表补正。")
            if any(values.get(k) for k in intake.FIN[15:19]) and not values.get("期间起始日"):
                raise ValueError("损益或现金流须确认期间起始日。")
        if kind=="credit" and not values.get("报告日期"):
            raise ValueError("请核对报告日期，避免不同时间的征信资料混用。")
        if not company and values.get("金额单位") not in ("元","千元","万元","亿元"):
            raise ValueError("金额单位待核对，请按人民币原表填元、千元、万元或亿元。")
        numeric=intake.FIN[5:] if kind=="finance" else (intake.CREDIT[3:6]+[intake.CREDIT[8]] if kind=="credit" else ["注册资本"])
        for k in numeric:
            if k in values and not re.fullmatch(r"-?[0-9]{1,22}(?:\.[0-9]{1,12})?",values[k]):
                raise ValueError(k+" 须为明确金额数字，未知请留空。")
        refs={}
        for k,v in values.items():
            where=origin["locations"].get(k,"")
            if v!=old.get(k):
                where="人工补正"+(" · 对照 "+where if where else "")
            refs[k]=where or "定位待核对"
        if kind=="finance":
            if not any(k in values for k in numeric):
                raise ValueError("未提供财务金额，请核对原件后补正。")
            values["来源文件及页码"]=label+" · "+" / ".join(k+" "+v for k,v in refs.items())
            incoming.setdefault(group,[]).append(values)
        else:
            if kind=="credit":
                for key in ("报告日期","金额单位"):
                    if case[group].get(key) and case[group][key]!=values[key]:
                        raise ValueError("征信"+key+"存在冲突，待核对，未混用不同记录。")
            incoming[group]=values
            incoming["资料来源"][group]={k:label+" · "+v for k,v in refs.items()}
    if group not in incoming:
        raise ValueError("尚无可写入字段，请核对后补正。")
    return {"incoming":incoming,"source":note}
