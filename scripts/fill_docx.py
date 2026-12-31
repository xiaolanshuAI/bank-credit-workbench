"""Local DOCX template inspection and narrow text substitution. Requires lxml."""
import argparse
import io
import json
import re
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile, BadZipFile

from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
TOKEN = re.compile(r"\{\{([^{}\r\n\t\ufffc]+)\}\}")
TARGET = re.compile(r"word/(document|header\d*|footer\d*)\.xml")
PROTECTED = {W + t for t in ("ins", "del", "moveFrom", "moveTo", "sdt", "txbxContent", "hyperlink", "fldSimple")}
OFFLINE_ERROR = "为保持离线，模板不能包含外链、嵌入对象、宏或不支持的域。请用本地副本移除这些内容，或改用通用模板。"
LOCAL_FIELDS = {"PAGE", "NUMPAGES", "SECTION", "SECTIONPAGES", "PAGEREF", "REF",
                "TOC", "SEQ", "STYLEREF", "DATE", "TIME", "CREATEDATE", "SAVEDATE"}


def _check_field(code):
    # A field command may be split across runs. Only allow local commands.
    tokens = code.strip().split(None, 1)
    if not tokens or tokens[0].upper() not in LOCAL_FIELDS:
        raise ValueError(OFFLINE_ERROR)


def _check_part(root):
    fields = []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        tag = ET.QName(node).localname.lower()
        if tag in {"oleobject", "object", "control", "altchunk", "attachedtemplate", "subdoc",
                   "mailmerge", "webextension", "externaldata", "include", "script", "foreignobject"}:
            raise ValueError(OFFLINE_ERROR)
        attrs = {ET.QName(k).localname.lower(): v.strip() for k, v in node.attrib.items()}
        if tag == "relationship":
            kind = attrs.get("type", "").rsplit("/", 1)[-1].lower()
            if (attrs.get("targetmode", "internal").lower() != "internal" or
                    kind in {"attachedtemplate", "oleobject", "package", "control", "afchunk",
                             "vbaproject", "externallink", "webextension", "subdocument"}):
                raise ValueError(OFFLINE_ERROR)
        for key in ("src", "href", "target", "link"):
            if key in attrs:
                address = unquote(attrs[key]).strip().replace("\\", "/")
                if ":" in address or address.startswith("//"):
                    raise ValueError(OFFLINE_ERROR)
        if tag == "fldsimple":
            _check_field(attrs.get("instr", ""))
        elif tag == "fldchar":
            kind = attrs.get("fldchartype", "").lower()
            if kind == "begin":
                fields.append([])
            elif kind == "end":
                if not fields:
                    raise ValueError(OFFLINE_ERROR)
                _check_field("".join(fields.pop()))
        elif tag in {"instrtext", "delinstrtext"}:
            if not fields or tag == "delinstrtext":
                raise ValueError(OFFLINE_ERROR)
            fields[-1].append(node.text or "")
    if fields:
        raise ValueError(OFFLINE_ERROR)


def _check_offline_template(src):
    # The output copies unchanged ZIP members, including settings and headers.
    # Inspect them all before writing any document, even for direct CLI calls.
    entries = src.infolist()
    if (len(entries) > 3000 or sum(item.file_size for item in entries) > 90 * 1024**2 or
            len({item.filename.lower() for item in entries}) != len(entries)):
        raise ValueError("模板结构重复或过大，请换用简化的 DOCX 模板。")
    for entry in entries:
        name = unquote(entry.filename).lower().replace("\\", "/")
        if (entry.flag_bits & 1 or name.startswith("/") or ".." in name.split("/") or
                any(s in "/"+name for s in ("/embeddings/", "/activex/", "/webextensions/", "vbaproject"))):
            raise ValueError(OFFLINE_ERROR)
        if not name.endswith((".rels", ".xml", ".vml", ".svg")):
            continue
        if entry.file_size > 30 * 1024**2:
            raise ValueError("模板组件过大，请换用简化的 DOCX 模板。")
        data = src.read(entry)
        if b"<!DOCTYPE" in data.replace(b"\0", b"").upper():
            raise ValueError(OFFLINE_ERROR)
        root = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))
        if root.getroottree().docinfo.doctype:
            raise ValueError(OFFLINE_ERROR)
        if name == "[content_types].xml":
            for part in root:
                value = part.get("ContentType", "").lower()
                if any(token in value for token in ("macroenabled", "vbaproject", "activex", "oleobject")):
                    raise ValueError(OFFLINE_ERROR)
        elif name.endswith(".svg"):
            if re.search(r"@import|url\(\s*['\"]?(?!#)", "".join(root.itertext()), re.I):
                raise ValueError(OFFLINE_ERROR)
        _check_part(root)


def _paragraphs(root, part):
    tables = {table: n for n, table in enumerate(root.iter(W + "tbl"), 1)}
    for n, p in enumerate(root.iter(W + "p"), 1):
        ident = f"{part}:p{n}"
        cell = next(p.iterancestors(W + "tc"), None)
        info = {"id": ident}
        style = p.find(W+"pPr/"+W+"pStyle")
        if style is not None and re.fullmatch(r"(?:Heading|标题)\s*[1-9]?",style.get(W+"val",""),re.I):
            info["heading"]=True
        if cell is not None:
            row = cell.getparent()
            table = row.getparent()
            if table in tables and row.tag == W + "tr":
                r = 1 + sum(1 for _ in row.itersiblings(W + "tr", preceding=True))
                c = 1 + sum(1 for _ in cell.itersiblings(W + "tc", preceding=True))
                info["cell"] = f"t{tables[table]}r{r}c{c}"
        # Block filled controls and revisions. Keep page fields and drawings opaque.
        blocked = any(a.tag in PROTECTED for a in p.iterancestors())
        content, spans, field = [], [], 0
        for child in p:
            if child.tag != W + "r":
                if child.tag in PROTECTED:
                    blocked = True
                    content.extend("".join(t.text or "" for t in child.iter(W + "t")))
                continue
            for node in child:
                if node.tag == W + "rPr":
                    continue
                if node.tag == W + "fldChar":
                    kind = node.get(W + "fldCharType")
                    field = max(0, field + {"begin": 1, "end": -1}.get(kind, 0))
                if node.tag == W + "t" and not field:
                    value = node.text or ""
                    spans.append((len(content), len(content) + len(value), node))
                    content.extend(value)
                else:
                    content.append({W + "tab": "\t", W + "br": "\n", W + "cr": "\n"}.get(node.tag, "\ufffc"))
        info["text"] = "".join(content)
        info["fields"] = [m[1].strip() for m in TOKEN.finditer(info["text"])]
        info["manual"] = blocked
        yield info, p, spans


def _set(node, text):
    """Keep the original run and make hard line breaks and tabs explicit."""
    chunks = re.split(r"(\n|\t)", text.replace("\r\n", "\n").replace("\r", "\n"))
    node.text = chunks[0]
    node.set(SPACE, "preserve")
    for sep, fragment in zip(chunks[1::2], chunks[2::2]):
        delim = ET.Element(W + ("br" if sep == "\n" else "tab"))
        node.addnext(delim)
        node = ET.Element(W + "t", {SPACE: "preserve"})
        node.text = fragment
        delim.addnext(node)


def _replace(p, spans, start, end, value):
    # Edits run right to left. Earlier offsets within the same text node stay valid.
    if start == end and not spans:
        run = next(p.iterchildren(W + "r"), None)
        if run is None:
            run = ET.SubElement(p, W + "r")
        _set(ET.SubElement(run, W + "t"), value)
        return
    if start == end:
        node = spans[-1][2]
        _set(node, (node.text or "") + value)
        return
    hits = [(a, b, t) for a, b, t in spans if b > start and a < end]
    for i, (a, b, node) in enumerate(hits):
        text = node.text or ""
        _set(node, text[:max(0, start-a)] + (value if i == 0 else "") + text[max(0, end-a):])


def _position(info, item):
    text = info["text"]
    if item.get("expect") != text or "\ufffc" in text:
        raise ValueError(f"{info['id']} 原文已变化或含特殊对象，请重新核对定位")
    key = item["key"]
    if not isinstance(key, str) or not key.strip():
        raise ValueError(f"{info['id']} 缺少字段名")
    target = item.get("target")
    if target is None:
        if not text.strip(" 　_＿"):
            return 0, len(text), key
        if text.rstrip().endswith(("：", ":")):
            return len(text), len(text), key
    elif re.fullmatch(r"[ 　_＿]+", target) and text.count(target) == 1:
        start = text.index(target)
        return start, start + len(target), key
    raise ValueError(f"{info['id']} 请指定空白段、冒号结尾的标签或唯一的空白线")


def _process(template_path, output_path=None, values=None, positions=None, *, text_only=False):
    scan = output_path is None
    if not scan:
        if not isinstance(values, dict) or not all(isinstance(k, str) for k in values):
            raise ValueError("字段应为 JSON 对象")
        dest = Path(output_path)
        if not isinstance(template_path, io.BytesIO) and (dest.resolve() == Path(template_path).resolve() or (dest.exists() and dest.samefile(template_path))):
            raise ValueError("请另存副本，不能覆盖模板")
    if positions is not None and not isinstance(positions, list):
        raise ValueError("定位应为 JSON 数组")
    mapping = {}
    for item in positions or []:
        mapping.setdefault(item["id"], []).append(item)
    inventory, missing, used, changes = [], {}, {}, {}
    with ZipFile(template_path) as src:
        if "word/document.xml" not in src.namelist():
            raise ValueError("文件中找不到 Word 正文")
        if not (scan and text_only):
            _check_offline_template(src)
        for name in src.namelist():
            match = TARGET.fullmatch(name)
            if not match:
                continue
            root = ET.fromstring(src.read(name), ET.XMLParser(resolve_entities=False, no_network=True))
            if not root.tag.startswith(W):
                raise ValueError("请先将文件另存为标准 Word 文档 (.docx)")
            changed = False
            for info, p, spans in _paragraphs(root, match[1]):
                inventory.append(info)
                if scan:
                    continue
                text, ident = info["text"], info["id"]
                remainder = TOKEN.sub("", text)
                if "{{" in remainder or "}}" in remainder:
                    raise ValueError(f"{ident} 占位符不完整或跨过特殊对象")
                edits = [(m.start(), m.end(), m[1].strip()) for m in TOKEN.finditer(text)]
                edits += [_position(info, item) for item in mapping.pop(ident, [])]
                if edits and info["manual"]:
                    raise ValueError(f"{ident} 包含修订、控件等特殊结构，需单独处理")
                right = len(text) + 1
                for start, end, key in sorted(edits, reverse=True):
                    if not key or end > right or start == right:
                        raise ValueError(f"{ident} 字段名为空或定位重叠")
                    right = start
                    val = values.get(key)
                    if val is None or (isinstance(val, str) and not val.strip()):
                        missing[key] = None
                        val = f"【待补：{key}】"
                    if not isinstance(val, (str, float, int)) or isinstance(val, bool):
                        raise ValueError(f"{key} 请先整理为文字")
                    _replace(p, spans, start, end, str(val))
                    used[key] = None
                    changed = True
            if changed:
                changes[name] = ET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        if scan:
            return inventory
        if mapping:
            raise ValueError("找不到定位段落 " + "、".join(mapping))
        if not changes:
            raise ValueError("未找到可回填字段。请先 inspect，再提供 --positions")
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as out:
            for entry in src.infolist():
                data = changes[entry.filename] if entry.filename in changes else src.read(entry)
                out.writestr(entry, data)
        dest.write_bytes(buffer.getvalue())
    return {"missing": list(missing), "unused": sorted(set(values) - set(used))}


def fill(template_path, output_path, values, positions=None):
    """Return the unique names of missing fields after filling a copy."""
    return _process(template_path, output_path, values, positions)["missing"]


def inspect(template_path, *, text_only=False):
    """Only evidence extraction may discard all non-text parts without copying."""
    return _process(template_path, text_only=text_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("inspect").add_argument("template")
    cmd = sub.add_parser("fill")
    cmd.add_argument("template")
    cmd.add_argument("values")
    cmd.add_argument("output")
    cmd.add_argument("--positions")
    args = parser.parse_args()
    try:
        if args.mode == "inspect":
            result = inspect(args.template)
        else:
            values = json.loads(Path(args.values).read_text(encoding="utf-8-sig"))
            positions = json.loads(Path(args.positions).read_text(encoding="utf-8-sig")) if args.positions else None
            result = _process(args.template, args.output, values, positions)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, ET.XMLSyntaxError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
