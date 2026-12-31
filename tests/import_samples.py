"""Fictional in-memory documents for the local statement and credit import tests."""
import io

NAME = "星舟演练制造有限公司"
FINANCIAL = [
    ("合并财务报表",), ("编制单位", NAME), ("金额单位", "万元"),
    ("项目", "2024年度"), ("资产总计", 1000), ("负债合计", 400),
    ("所有者权益合计", 600), ("流动资产合计", 510), ("流动负债合计", 260),
    ("营业收入", 1200), ("营业成本", 810), ("净利润", 110),
    ("经营活动产生的现金流量净额", 125),
]
CREDIT = [
    ("企业信用报告",), ("报告主体", NAME), ("报告日期", "2025-01-15"),
    ("金额单位", "万元"), ("未结清信贷余额", 900), ("授信总额", 1000),
    ("当前逾期金额", 0), ("报告范围与完整性", "虚构演练数据，范围仅限本页"),
]


def _xlsx(rows):
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    sheet.title = rows[0][0]
    for row in rows:
        sheet.append(row)
    output = io.BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def _pdf(lines):
    # A single text-only page with a predefined Chinese CID font and no binary assets.
    stream = "".join(f"BT /F1 12 Tf 45 {790-i*27} Td <{line.encode('utf-16-be').hex()}> Tj ET\n"
                     for i, line in enumerate(lines)).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [5 0 R] >>",
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> /DW 1000 >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream",
    ]
    doc = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, data in enumerate(objects, 1):
        offsets.append(len(doc))
        doc.extend(f"{n} 0 obj\n".encode() + data + b"\nendobj\n")
    xref = len(doc)
    doc.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        doc.extend(f"{offset:010d} 00000 n \n".encode())
    doc.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(doc)


def financial_xlsx():
    return _xlsx(FINANCIAL)


def credit_xlsx():
    return _xlsx(CREDIT)


def financial_pdf():
    return _pdf([("：" if i in (1, 2) else " ").join(map(str, row)) for i, row in enumerate(FINANCIAL)])


def credit_pdf():
    return _pdf(["：".join(map(str, row)) for row in CREDIT])
