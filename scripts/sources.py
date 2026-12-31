"""In-memory import of case material. No network requests, macros, or formula evaluation."""
import datetime
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import shutil
import zipfile

import fill_docx
import intake

MAX_FILE = 30 * 1024 * 1024
MAX_TEXT = 180_000
MAX_OFFICE = 90 * 1024 * 1024
OCR_WARNING = "使用本机文字识别，须对照原图复核主体、金额、正负号、表头与单位。"


class _Excerpt:
    def __init__(self, warnings):
        self.lines, self.size, self.full, self.warnings = [], 0, False, warnings

    def add(self, piece):
        if self.full:
            return
        piece = str(piece).strip()
        if not piece:
            return
        if self.size + len(piece) + 1 > MAX_TEXT:
            self.warnings.append("文本超过 18 万字符，已保留前段完整记录。请分拆材料后补充未读部分。")
            self.full = True
            return
        self.lines.append(piece)
        self.size += len(piece) + 1

    def text(self):
        return "\n".join(self.lines)


def _office_check(raw, word):
    from lxml import etree
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        files = z.infolist()
        if (len(files) > 3000 or len({i.filename for i in files}) != len(files)
                or sum(i.file_size for i in files) > MAX_OFFICE):
            raise ValueError("Office 文档结构重复、条目过多或展开后超过 90 MB，请拆分后重试。")
        if ("word/document.xml" if word else "xl/workbook.xml") not in z.namelist():
            raise ValueError("Office 文件的内容与扩展名不一致。")
        cells = 0
        for entry in files:
            path = entry.filename.lower()
            if (entry.flag_bits & 1 or path.startswith(('/','\\')) or '..' in path.replace('\\','/').split('/')
                    or 'vbaproject' in path or '/activex/' in path or '/macrosheets/' in path):
                raise ValueError("不支持带密码、宏、ActiveX 或异常路径的 Office 文件。请导出普通文档。")
            if not path.endswith(('.xml','.rels')):
                continue
            if entry.file_size > 30 * 1024 * 1024:
                raise ValueError("单个 Office 组件过大，请拆分材料。")
            data = z.read(entry)
            if b'<!DOCTYPE' in data.replace(b'\x00',b'').upper():
                raise ValueError("文档包含不支持的 XML 声明，请重新导出。")
            if path == '[content_types].xml' and b'macroenabled' in data.lower():
                raise ValueError("请先另存为不含宏的文档。")
            if word and fill_docx.TARGET.fullmatch(path):
                if len(re.findall(rb"<(?:\w+:)?p[\s/>]",data)) > 12000:
                    raise ValueError("Word 段落过多，请按章节拆分文件。")
            if not word and path.startswith('xl/worksheets/') and path.endswith('.xml'):
                # Bound actual cells and merged areas before intake loads editable sheets.
                for _, node in etree.iterparse(io.BytesIO(data),events=('end',),
                        resolve_entities=False,no_network=True):
                    tag = node.tag.rsplit('}',1)[-1]
                    if tag=='c':
                        cells += 1
                    elif tag=='row' and int(node.get('r','0')) > 100000:
                        raise ValueError("工作表行号超过 10 万，请复制有效区域另存。")
                    elif tag=='mergeCell':
                        from openpyxl.utils.cell import range_boundaries
                        x,y,w,h = range_boundaries(node.get('ref',''))
                        cells += (w-x+1)*(h-y+1)
                    if cells>350000:
                        raise ValueError("工作簿有效单元格或合并区域过大，请拆分后导入。")
                    node.clear()


def _watch_case(obj):
    """Validate the intake schema directly, without persisting JSON to a path."""
    blank = intake.skeleton()
    if not isinstance(obj,dict) or not obj or set(obj)-set(blank):
        return None
    def scalar(v):
        return v is None or isinstance(v,(str,int)) and not isinstance(v,bool) and len(str(v)) <= 30000
    def record(row,keys):
        return isinstance(row,dict) and all(k in keys and scalar(v) for k,v in row.items())
    for key,keys in {**intake.GROUPS, "分析":intake.NARRATIVE}.items():
        row=obj.get(key,{})
        if not record(row,keys):
            return None
        blank[key].update(row)
    for key,keys in intake.LISTS.items():
        rows=obj.get(key,[])
        if not isinstance(rows,list) or len(rows)>2000 or not all(record(r,keys) for r in rows):
            return None
        blank[key]=[{**intake.blank(keys),**r} for r in rows if any(map(intake.present,r.values()))]
    refs=obj.get("资料来源",{})
    if not isinstance(refs,dict):
        return None
    for name,values in refs.items():
        if name not in intake.GROUPS or not record(values,intake.GROUPS[name]):
            return None
        blank["资料来源"][name].update(values)
    warnings=obj.get("核对事项",[])
    if not isinstance(warnings,list) or not all(isinstance(v,str) for v in warnings):
        return None
    blank["核对事项"]=warnings
    return blank


def _excel(raw, excerpt, warnings):
    from openpyxl import load_workbook
    _office_check(raw,False)
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    standard=all(k in book.sheetnames for k in ("企业与申请","财务数据","企业征信"))
    if standard:
        book.close()
        try:
            case=intake.read_workbook(io.BytesIO(raw))
            if any(len(case[k])>2000 for k in intake.LISTS):
                raise ValueError("记录过多")
            warnings.extend(case["核对事项"][:10])
            if len(case["核对事项"])>10:
                warnings.append("其余公式或错误单元格详见案卷核对事项。")
            return case
        except ValueError:
            warnings.append("表名与配套表相同，但内容或布局已改变，仅提取文本，请核查。")
            book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    formula_count=0
    try:
        for sheet in book.worksheets:
            if excerpt.full:
                break
            if sheet.sheet_state!='visible':
                warnings.append(f"已跳过隐藏工作表“{sheet.title}”。")
                continue
            # Ignore stale or inflated worksheet dimensions.
            sheet.reset_dimensions()
            start=True
            for row in sheet.iter_rows():
                if excerpt.full:
                    break
                cells=[]
                for c in row:
                    if c.value is None:
                        continue
                    if c.data_type in ('f','e'):
                        formula_count+=1
                        value="【公式或错误值待核】"
                    elif isinstance(c.value,datetime.datetime):
                        value=c.value.isoformat(sep=' ') if c.value.time()!=datetime.time() else c.value.date().isoformat()
                    else:
                        value=str(c.value).strip()
                    if value:
                        cells.append(c.coordinate+"="+value)
                if cells:
                    if start:
                        excerpt.add("【工作表 "+sheet.title+"】")
                        start=False
                    excerpt.add("　".join(cells))
    finally:
        book.close()
    if formula_count:
        warnings.append(f"有 {formula_count} 个公式或错误值未参与取数。请在原软件中核实后粘贴为值再导入。")
    return None


def _decode(raw):
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')):
        txt=raw.decode("utf-16")
    else:
        try:
            txt=raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt=raw.decode("gb18030")
    if not txt.strip() or "\x00" in txt:
        raise ValueError("文本为空或编码异常，请导出 UTF-8 纯文本。")
    return txt


def _ocr(image):
    from PIL import ImageOps
    base=Path(__file__).resolve().parent
    options=(base.parent.parent/"MacOS"/"vision-ocr",base/"vision-ocr")
    exe=next((p for p in options if p.is_file() and os.access(p,os.X_OK)),None) if sys.platform=="darwin" else None
    tess=shutil.which("tesseract")
    if not tess and sys.platform=='win32' and os.getenv('ProgramFiles'):
        default=Path(os.environ['ProgramFiles'])/'Tesseract-OCR'/'tesseract.exe'
        if default.is_file():
            tess=str(default)
    if exe is None and not tess:
        raise ValueError("未找到本地 OCR 组件，请安装含简体中文语言包的 Tesseract，或改用文字版 PDF。")
    if image.width*image.height>42000000:
        raise ValueError("图片超过 4200 万像素，请缩小后重试。")
    image.thumbnail((3400,3400))
    frame=ImageOps.exif_transpose(image)
    if frame.mode in ('RGBA','LA','P'):
        from PIL import Image
        layer=frame.convert("RGBA")
        frame=Image.new("RGB",layer.size,"white")
        frame.paste(layer,mask=layer.getchannel("A"))
    buf=io.BytesIO()
    frame.convert("RGB").save(buf,format="PNG",compress_level=1)
    def command(args):
        return subprocess.run(args,input=buf.getvalue(),stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=28,check=True,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
    parts=[]
    if exe is not None:
        try:
            parts=json.loads(command([str(exe)]))
        except (OSError,subprocess.SubprocessError,ValueError):
            if not tess:
                raise ValueError("本机文字识别未能完成，请导入文字版或手工核录。") from None
    if not parts and tess:
        try:
            return command([tess,"stdin","stdout","-l","chi_sim+eng"]).decode("utf-8").strip()
        except (OSError,subprocess.SubprocessError,ValueError):
            raise ValueError("请核实本机 Tesseract 及 chi_sim 中文语言包可用，或改用文字版 PDF。") from None
    rows=[]
    for item in sorted(parts,key=lambda q:q["y"]):
        if rows and abs(item['y']-rows[-1][0]['y']) < min(item['height'],rows[-1][0]['height'])*.5:
            rows[-1].append(item)
        else:
            rows.append([item])
    return "\n".join("　".join(i['text'] for i in sorted(line,key=lambda q:q["x"])) for line in rows)


def _pdf(raw, excerpt, warnings):
    import pypdfium2 as pdfium
    try:
        pdf=pdfium.PdfDocument(raw)
    except Exception:
        raise ValueError("PDF 无法打开，请确认文件完整且未设置密码。") from None
    with pdf:
        if len(pdf)>300:
            raise ValueError("PDF 超过 300 页，请分段导入。")
        scans=0
        for i in range(len(pdf)):
            if excerpt.full:
                break
            n=i+1
            page=pdf[i]
            text=""
            try:
                tp=page.get_textpage()
                try:
                    text=tp.get_text_bounded().replace("\r\n","\n").strip()
                finally:
                    tp.close()
                dense=re.sub(r'\s+','',text)
                if len(dense)<48 or dense.count('�')>len(dense)*.05:
                    scans+=1
                    if scans<=40:
                        scale=min(3.,3000/max(page.get_size()))
                        bitmap=page.render(scale=scale)
                        try:
                            recognized=_ocr(bitmap.to_pil())
                        except ValueError as e:
                            warnings.append(f"第 {n} 页：{e}")
                            recognized=""
                        finally:
                            bitmap.close()
                        if recognized and (len(recognized)>len(text) or "�" in text):
                            text="【本机OCR，待复核】\n"+recognized
                    elif scans==41:
                        warnings.append(f"自第 {n} 页起的低文字量页面未作 OCR。单次最多识别 40 页扫描件，请拆分后导入。")
                if not text:
                    warnings.append(f"PDF 第 {n} 页未提取到文字，请核对原页。")
                else:
                    excerpt.add(f"【PDF 第 {n} 页】\n{text}")
            except Exception:
                warnings.append(f"PDF 第 {n} 页解析失败，请单独补录。")
            finally:
                page.close()
        if scans:
            warnings.append(OCR_WARNING)
        else:
            warnings.append("已提取 PDF 文字层。请核对表格行列、跨页内容和图像中的信息。")


def read_source(name: str, raw: bytes, kind: str):
    if kind not in ("material","template"):
        raise ValueError("请选择资料或 Word 模板。")
    if not isinstance(raw,bytes) or not raw:
        raise ValueError("文件为空，无法导入。")
    if len(raw)>MAX_FILE:
        raise ValueError("单个文件不能超过 30 MB，请拆分后再导入。")
    name=Path(name.replace('\\','/')).name
    ext=Path(name).suffix.lower()
    if kind=="template" and ext!=".docx":
        raise ValueError("行内模板请使用 .docx 格式。")
    warnings=[]
    excerpt=_Excerpt(warnings)
    case=None
    inventory=[]
    try:
        if ext==".docx":
            _office_check(raw,True)
            parts=fill_docx.inspect(io.BytesIO(raw),text_only=kind=="material")
            if kind=="template":
                if len(parts)>5000 or sum(len(p["text"]) for p in parts)>MAX_TEXT:
                    raise ValueError("模板超过 5000 段或 18 万字符，请简化后再导入。")
                inventory=parts
                if not parts:
                    raise ValueError("模板内未找到可识别的 Word 段落。")
                if any(p.get('manual') for p in parts):
                    warnings.append("含域、修订、链接或特殊控件的段落需单独核对。")
            else:
                for p in parts:
                    value=p["text"].replace("\ufffc","").strip()
                    if value:
                        ident=" ".join([p["id"],p.get("cell","")]).strip()
                        excerpt.add(f"【{ident}】{value}")
                warnings.append("Word 按段落和表格位置提取文字，嵌入图片和对象请另行核对。")
        elif ext==".xlsx":
            case=_excel(raw,excerpt,warnings)
        elif ext in (".txt",".csv",".md",".json"):
            txt=_decode(raw)
            if ext==".json":
                try:
                    case=_watch_case(json.loads(txt,parse_float=str))
                except (ValueError,RecursionError):
                    case=None
                if case is None:
                    warnings.append("与案卷格式不符，已作为普通文本处理。")
            if case is None:
                for n,line in enumerate(io.StringIO(txt, newline=None),1):
                    if excerpt.full:
                        break
                    if len(line)>MAX_TEXT-30:
                        warnings.append(f"第 {n} 行超过长度限制，已保留该行前段。")
                    if line.strip():
                        excerpt.add(f"【行 {n}】"+line[:MAX_TEXT-30])
        elif ext==".pdf":
            _pdf(raw,excerpt,warnings)
        elif ext in (".jpg",".jpeg",".png"):
            from PIL import Image
            with Image.open(io.BytesIO(raw),formats=["JPEG","PNG"]) as im:
                text=_ocr(im)
            if text:
                excerpt.add("【图 1 本机OCR，待复核】\n"+text)
            warnings.append(OCR_WARNING)
        else:
            raise ValueError("支持 .xlsx、.docx、.pdf、.txt、.csv、.md、.json、.jpg、.jpeg 和 .png。")
    except (UnicodeError,zipfile.BadZipFile,EOFError):
        raise ValueError("文件格式异常，可能损坏、加密或编码不支持，请重新导出。") from None
    except ValueError:
        raise
    except Exception:
        raise ValueError("暂时无法解析文件，请确认格式、解除密码或重新导出后重试。") from None
    if case is not None:
        if len(json.dumps(case,ensure_ascii=False))>MAX_TEXT:
            raise ValueError("案卷超过 18 万字符，请拆分后再导入。")
    elif not excerpt.text() and kind=="material":
        reason=next((s for s in warnings if "OCR 组件" in s or "未能完成" in s or "Tesseract" in s),"")
        raise ValueError(reason or "未提取到可用文字，请检查材料、上传清晰图片或手工录入。")
    return dict(name=name,text=excerpt.text(),case=case,warnings=list(dict.fromkeys(warnings)),
                inventory=inventory)
