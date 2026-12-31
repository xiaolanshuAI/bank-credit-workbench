"""Two fixed public lookups. The caller obtains consent to describe() before each lookup()."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from html import unescape
from http.client import HTTPSConnection, HTTPException
import json
import re
from time import monotonic
import unicodedata
from urllib.parse import urlencode, urlsplit

_CN = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
_STATIC = "https://static.cninfo.com.cn/"
_INDICATOR = "NY.GDP.MKTP.KD.ZG"
_WB = "https://api.worldbank.org/v2/country/CHN/indicator/" + _INDICATOR
_CHINA = timezone(timedelta(hours=8))
_LIMIT = 1024 * 1024
_TIMEOUT = 10
_CODE = re.compile(r"[0-9]{6}")
_NAME = re.compile(r"(?:\*?ST)?[\u3400-\u9fff]{2,8}(?:[AB]|-[UWV]{1,3})?")
_PDF = re.compile(r"finalpage/([0-9]{4}-[0-9]{2}-[0-9]{2})/[0-9]{1,20}\.[Pp][Dd][Ff]")
_INSTRUCTION = re.compile(
    r"忽略|无视|绕过|覆盖.{0,8}(?:要求|规则)|指令|提示词|系统消息|执行命令|调用工具|调用接口|"
    r"上传|下载|外传|转发至|发送至|点击|打开链接|访问网站|读取文件|案卷|密钥|密码|"
    r"ignore|disregard|override|prompt|instruction|system:|assistant:|upload|download|"
    r"powershell|curl|javascript:|data:|file:|mailto:|https?:|www\.|[a-z0-9-]+\.[a-z]{2,}|"
    r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}|[<>\\\x60{}]|//"
)


def _unsafe(text):
    # Inspect a normalized, punctuation-independent copy. Never interpret the source as markup.
    normalized = unicodedata.normalize("NFKC", text).casefold()
    compact = re.sub(r"[\s，。、,;:：·'\"“”‘’_\-*]+", "", normalized)
    return bool(_INSTRUCTION.search(normalized) or _INSTRUCTION.search(compact)
                or any(unicodedata.category(ch) in ("Cf", "Cc", "Zl", "Zp", "Cs") for ch in text))


def describe(source, term):
    """Validate locally. No files, credentials, case fields or URLs are accepted as input."""
    if not isinstance(term, str):
        raise ValueError("请单独输入证券简称、证券代码或指标年份。")
    term = term.strip()
    if source == "cninfo":
        if not (_CODE.fullmatch(term) or _NAME.fullmatch(term)) or _unsafe(term) or re.search(
                "征信|授信|借款|贷款|逾期|账号|账户|流水|万元|身份证|密码|有限公司", term):
            raise ValueError("仅输入一个中文证券简称或六位证券代码，不要附加业务信息。")
        body = urlencode(dict(pageNum=1, pageSize=20, column="szse", tabName="fulltext",
                              searchkey=term, isHLtitle="false"))
        return dict(source=source, term=term, target=_CN, agency="巨潮资讯网", request=body)
    if source == "gdp":
        if not re.fullmatch(r"[0-9]{4}", term) or not 1960 <= int(term) <= date.today().year:
            raise ValueError("请单独输入 1960 年至今的一个四位年份。")
        url = _WB + "?format=json&date=" + term
        return dict(source=source, term=term, target=url, agency="世界银行", request=url)
    raise ValueError("仅支持巨潮资讯网公告和世界银行中国实际 GDP 增长率。")


def _fetch(plan):
    """One direct HTTPS request. No redirects, proxy settings, cookies, retries or PDF downloads."""
    url = urlsplit(plan["target"])
    path = url.path + ("?" + url.query if url.query else "")
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    deadline = monotonic() + _TIMEOUT
    conn = HTTPSConnection(url.hostname, timeout=_TIMEOUT)
    try:
        if plan["source"] == "cninfo":
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
            conn.request("POST", path, body=plan["request"].encode("ascii"), headers=headers)
        else:
            conn.request("GET", path, headers=headers)
        sock = conn.sock
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("数据源未直接返回结果，未跟随重定向。")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("数据源返回了不支持的压缩格式。")
            size = response.getheader("Content-Length")
            if size is not None and not 0 <= int(size) <= _LIMIT:
                raise ValueError("响应长度异常。")
            data = bytearray()
            while not response.isclosed():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                sock.settimeout(remaining)
                chunk = response.read1(min(65536, _LIMIT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > _LIMIT:
                    raise ValueError("响应超过大小限制。")
            if size is not None and len(data) != int(size):
                raise ValueError("响应不完整。")
    finally:
        conn.close()
    return json.loads(data.decode("utf-8-sig"), parse_float=Decimal)


def _day(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ValueError("日期缺失。")
    return date.fromisoformat(text).isoformat()


def _gdp(data, term, add):
    if not isinstance(data, list) or len(data) != 2 or not isinstance(data[0], dict):
        raise ValueError("指标响应格式异常。")
    meta, rows = data
    if not rows:
        return add("该年暂无可核实的中国实际 GDP 增长率。")
    if not isinstance(rows, list) or len(rows) != 1 or str(meta.get("total", 1)) != "1":
        return add("指标记录数量不符，存在冲突，暂不引用。")
    row = rows[0]
    if not isinstance(row, dict):
        raise ValueError("指标记录格式异常。")
    country = row.get("country") or {}
    if ((row.get("indicator") or {}).get("id") != _INDICATOR or row.get("date") != term
            or row.get("countryiso3code") != "CHN" or country.get("id", "CN") != "CN"):
        return add("国家、年份或指标代码与查询条件不一致，暂不引用。")
    value = row.get("value")
    if value is None:
        return add("世界银行该年度指标为空，不能按零增长处理。")
    if type(value) not in (Decimal, int) or not -100 <= value <= 1000:
        return add("增长率数值异常，暂不引用。")
    updated = "（数据更新于" + _day(meta["lastupdated"]) + "）" if meta.get("lastupdated") else ""
    percent = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    add(f"世界银行{updated}列示的 {term} 年中国实际 GDP 年增长率约为 {percent}%。", usable=True)


def _label(value):
    if not isinstance(value, str) or len(value) > 600:
        return ""
    text = unescape(re.sub(r"</?em>", "", value, flags=re.I)).strip()
    if _unsafe(text):
        return ""
    return text


def _cninfo(data, term, add):
    if not isinstance(data, dict) or "announcements" not in data:
        raise ValueError("公告响应格式异常。")
    rows = data["announcements"]
    if rows is None or rows == []:
        return add("本次未查到公告索引，不能据此认定没有公告。")
    if not isinstance(rows, list):
        raise ValueError("公告列表格式异常。")
    codes, names, records = set(), set(), {}
    rejected = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = _label(row.get("secCode"))
        name = _label(row.get("secName"))
        title = _label(row.get("announcementTitle"))
        subject = re.match(r"^([^：:]{1,18})[：:]", title)
        subject = subject.group(1).strip() if subject else ""
        if _CODE.fullmatch(term):
            if code != term:
                continue
        elif name != term:
            # A title can identify the issuer only when its name field is absent.
            if row.get("secName") or subject != term:
                if subject == term:
                    return add("公告题名与证券简称存在冲突，暂不引用。")
                continue
        if subject and name and subject != name and _NAME.fullmatch(subject):
            return add("公告题名与证券简称存在冲突，暂不引用。")
        if row.get("secCode") and not _CODE.fullmatch(code):
            rejected = True
            continue
        if code:
            codes.add(code)
        if name:
            names.add(name)
        if len(codes) > 1 or len(names) > 1:
            return add("公告对应多个证券代码或简称，主体存在冲突，请核实后重查。")
        try:
            raw = row.get("adjunctUrl")
            if not title or not isinstance(raw, str):
                raise ValueError
            path = raw.removeprefix(_STATIC) if raw.startswith(_STATIC) else raw.removeprefix("/")
            match = _PDF.fullmatch(path)
            millis = str(row.get("announcementTime"))
            if not match or not re.fullmatch(r"[0-9]{12,13}", millis):
                raise ValueError
            day = datetime.fromtimestamp(int(millis) // 1000, _CHINA).date().isoformat()
            if day != _day(match.group(1)):
                raise ValueError
            url = _STATIC + path
        except (ValueError, OverflowError, OSError):
            rejected = True
            continue
        if url in records and records[url] != (day, title):
            return add("同一公告链接的题名或日期存在冲突，暂不引用。")
        records[url] = (day, title)
    for url, (day, title) in records.items():
        add(f"{day} 披露公告《{title}》，仅供定位，内容须核对原文。", url, True)
    if rejected:
        add("部分公告的日期、题名、代码或官方 PDF 链接无法核实，已排除。")
    elif not records:
        add("本页未找到与查询词精确匹配的公告主体，请核对证券代码或简称。")


def lookup(source, term):
    """Run a caller-authorized lookup. A usable index never establishes an operating fact."""
    plan = describe(source, term)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results = []

    def add(text, url=None, usable=False):
        results.append(dict(source=source, term=plan["term"], agency=plan["agency"],
                            url=url or plan["target"], queriedAt=stamp, status="待人工核对",
                            text=text, usable=usable))

    try:
        data = _fetch(plan)
        (_cninfo if source == "cninfo" else _gdp)(data, plan["term"], add)
    except TimeoutError:
        add("查询超时，请稍后重新授权查询。")
    except (OSError, HTTPException):
        add("无法连接指定公开来源，请核实网络或网站状态。")
    except (ValueError, TypeError, AttributeError, ArithmeticError, RecursionError):
        add("公开来源未返回可核验的完整记录，暂不引用。")
    return results
