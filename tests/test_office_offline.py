"""All Word packages are fictional and constructed without opening any links."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "scripts").is_dir():
    ROOT /= "bank-credit-report"
sys.path.insert(0, str(ROOT / "scripts"))
import fill_docx
import sources


def template(extra="", additions=None):
    data = io.BytesIO()
    document = Document()
    document.add_paragraph("借款人 {{企业名称}}")
    document.save(data)
    out = io.BytesIO()
    with ZipFile(data) as src, ZipFile(out, "w") as dst:
        for name in src.namelist():
            body = src.read(name)
            if name == "word/document.xml":
                body = body.replace(b"</w:p>", b"</w:p><w:p>" + extra.encode() + b"</w:p>", 1)
            dst.writestr(name, body)
        for name, body in (additions or {}).items():
            dst.writestr(name, body)
    return out.getvalue()


def field(*parts):
    return ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            + "".join("<w:r><w:instrText>" + t + "</w:instrText></w:r>" for t in parts)
            + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
              '<w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>')


class OfflineWordTests(unittest.TestCase):
    def reject(self, raw):
        with self.assertRaisesRegex(ValueError, "离线"):
            sources.read_source("虚构模板.docx", raw, "template")
        stream = io.BytesIO(raw)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "复核稿.docx"
            with self.assertRaisesRegex(ValueError, "离线"):
                fill_docx.fill(stream, out, {"企业名称": "虚构公司"})
            self.assertFalse(out.exists())
        self.assertEqual(stream.getvalue(), raw)

    def test_external_parts_in_other_relationships(self):
        for rel in ('TargetMode="External" Target="relative"',
                    'Target="https://example.invalid/picture.png"',
                    'Target="//example.invalid/template.dotx"',
                    'Target="%5C%5Cexample.invalid%5Cfile"'):
            with self.subTest(relationship=rel):
                rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        f'<Relationship Id="rId1" Type="image" {rel}/></Relationships>')
                raw = template(additions={"word/_rels/header1.xml.rels": rels})
                self.reject(raw)
                text = sources.read_source("虚构材料.docx", raw, "material")["text"]
                self.assertIn("借款人", text)
                self.assertNotIn("example.invalid", text)

    def test_embedded_part_and_external_field(self):
        self.reject(template(additions={"word/embeddings/object.bin": b"fixture"}))
        self.reject(template(additions={"word/image.vml": '<image src="https://example.invalid"/>'}))
        for code in ('<w:fldSimple w:instr=" HYPERLINK "/>', field("INCLUDE", "PICTURE"),
                     field("INCLUDETEXT"), field("DDEAUTO"), '<w:altChunk/>'):
            with self.subTest(code=code):
                self.reject(template(code))

    def test_internal_page_fields_and_blank_templates(self):
        paths = list((ROOT / "assets").glob("*.docx"))
        self.assertGreaterEqual(len(paths), 3)
        for path in paths:
            self.assertTrue(sources.read_source(path.name, path.read_bytes(), "template")["inventory"])
        raw = template(field(" PA", r"GE \* MERGEFORMAT ") + '<w:fldSimple w:instr=" NUMPAGES "/>')
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "模板.docx", Path(tmp) / "复核稿.docx"
            src.write_bytes(raw)
            self.assertEqual(fill_docx.fill(src, out, {"企业名称": "虚构公司"}), [])
            self.assertEqual(src.read_bytes(), raw)
            self.assertIn("虚构公司", Document(out).paragraphs[0].text)
            with ZipFile(out) as doc:
                self.assertIn(b"NUMPAGES", doc.read("word/document.xml"))
