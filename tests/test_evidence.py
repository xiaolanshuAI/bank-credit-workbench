"""Offline integration tests for review of authorized, entirely fictional evidence."""
from copy import deepcopy
from pathlib import Path
import base64
import io
import socket
import sys
import unittest
from unittest.mock import patch

from PIL import Image
from PIL.PngImagePlugin import PngInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import desktop
import intake
import intake_review
import sources

NAME = "虚构测试云帆科技有限公司"
CODE = "91000000123456789X"
CITATION = dict(agency="企查查", url="https://www.qcc.com/firm/fictional-example.html",
                queriedAt="2024-11-05T10:20:30+08:00")
VISIBLE = f"""虚构页面导航，不应保留
企业全称：{NAME}
统一社会信用代码：{CODE}
成立日期：2020年2月29日
注册资本：人民币2,100万元
主营业务：演示设备租赁
股权结构与实际控制人：虚构样本股东持股100%
经营范围：仅为登记文本
无关演练标记"""
OCR = f"""营业执照
统一社会信用代码　{CODE}
名称　{NAME}
注册资本　人民币2100万元
成立日期　2020年2月29日"""


def document(ext, pages=1):
    """Images and image-only PDF fixtures. Metadata must not survive preview conversion."""
    stream = io.BytesIO()
    im = Image.new("RGB", (2370 if ext == "png" else 300, 180), "#f7f7f7")
    if ext == "pdf":
        im.save(stream, "PDF", title="test-source-only", save_all=True,
                append_images=[im.copy() for _ in range(pages - 1)])
    elif ext == "png":
        info = PngInfo()
        info.add_text("Comment", "test-source-only")
        im.save(stream, "PNG", pnginfo=info)
    else:
        im.save(stream, "JPEG", comment=b"test-source-only")
    return stream.getvalue()


def upload(name, data, kind="enterprise"):
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return desktop.dispatch("import", {**desktop.packed(name, raw), "kind": kind})


def request(doc, **changes):
    case = intake.skeleton()
    case["企业与申请"].update(企业名称=NAME, 统一社会信用代码=CODE)
    result = dict(case=case, extraction=doc["extraction"], filename=doc["name"], confirmed=True,
                  edited=[r["values"].copy() for r in doc["extraction"]["records"]])
    if doc["extraction"]["kind"] == "enterprise":
        result["source"] = CITATION.copy()
    return {**result, **changes}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        # Block DNS, outbound connections and any native OCR or model process.
        for obj, method in [(socket, "getaddrinfo"), (socket, "create_connection"),
                            (socket.socket, "connect"), (sources.subprocess, "run")]:
            guard = patch.object(obj, method, side_effect=AssertionError("离线导入不应联网或启动外部进程"))
            mock = guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(mock.assert_not_called)
        guard = patch.object(sources, "_ocr", side_effect=AssertionError("必须显式模拟识别结果"))
        self.ocr = guard.start()
        self.addCleanup(guard.stop)

    def test_authorized_visible_text_discarded_and_review_required(self):
        doc = upload("授权摘录.txt", VISIBLE)
        self.assertEqual(doc["text"], "")
        self.assertNotIn("无关演练标记", str(doc))
        self.assertNotIn("仅为登记文本", str(doc))
        self.assertEqual(doc["pages"], [])
        self.assertIsNone(doc["case"])
        result = doc["extraction"]
        self.assertFalse(result["blocked"])
        self.assertEqual((result["kind"], result["subject"], result["code"]), ("enterprise", NAME, CODE))
        item, = result["records"]
        self.assertEqual(item["values"], {"企业名称": NAME, "统一社会信用代码": CODE, "成立日期": "2020-02-29",
            "注册资本": "2100", "主营业务": "演示设备租赁", "股权结构与实际控制人": "虚构样本股东持股100%"})
        self.assertEqual(item["missing"], [])
        self.assertEqual(item["locations"]["注册资本"], "第 5 行")
        for denied in (False, None, 1, "true"):
            with self.subTest(confirmed=denied), self.assertRaises(ValueError):
                desktop.dispatch("applyImport", request(doc, confirmed=denied))
        p = request(doc)
        p["edited"][0]["主营业务"] = "逐项复核后的业务说明"
        before = deepcopy(p)
        accepted = desktop.dispatch("applyImport", p)
        self.assertEqual(p, before)
        self.assertEqual(accepted["source"], CITATION)
        change = accepted["incoming"]
        self.assertEqual(set(change), {"企业与申请", "资料来源", "核对事项"})
        self.assertEqual(change["企业与申请"], p["edited"][0])
        refs = change["资料来源"]["企业与申请"]
        self.assertEqual(set(refs), set(change["企业与申请"]))
        for value in [doc["name"], *CITATION.values(), "第 5 行"]:
            self.assertIn(value, refs["注册资本"])
        self.assertIn("人工补正", refs["主营业务"])
        self.assertNotIn("人工补正", refs["注册资本"])

    def test_enterprise_authorized_pdf_fields_and_page_source(self):
        def fake_pdf(raw, excerpt, warnings):
            excerpt.add("【PDF 第 2 页】\n" + VISIBLE)
        with patch.object(sources, "_pdf", side_effect=fake_pdf):
            doc = upload("授权页面.pdf", b"fictional page")
        self.assertEqual(doc["text"], "")
        self.assertNotIn("无关演练标记", str(doc))
        note = dict(agency="企业预警通", url="https://www.qyyjt.cn/company/fictional-example",
                    queriedAt="2024-10-10T00:00:00Z")
        applied = desktop.dispatch("applyImport", request(doc, source=note))
        self.assertEqual(applied["source"]["queriedAt"], "2024-10-10T00:00:00+00:00")
        refs = applied["incoming"]["资料来源"]["企业与申请"]
        self.assertIn("PDF 第 2 页", refs["企业名称"])
        self.assertIn("第 2 行", refs["企业名称"])
        self.assertIn(note["url"], refs["企业名称"])
        self.ocr.assert_not_called()

    def test_credentials_html_and_parameterized_links_are_not_imported(self):
        for suspect in ("Cookie: example", "set-cookie: example", "authorization: example", "Bearer example",
                        "sessionid=example", "access_token=example", "验证码：example", "密码：example",
                        "Ｃｏｏｋｉｅ：example", "Authorization：example", "token=example",
                        "https://example.invalid/company?sid=example", "<script>example</script>",
                        "<html><body>example</body></html>"):
            with self.subTest(suspect=suspect), self.assertRaises(ValueError) as failure:
                upload("演示.txt", VISIBLE + "\n" + suspect)
            self.assertNotIn("example", str(failure.exception))
        with self.assertRaises(ValueError):
            upload("sessionid=example.txt", VISIBLE)

    def test_recheck_edits_and_filename_for_credentials_on_apply(self):
        doc = upload("摘录.txt", VISIBLE)
        for suspect in ("Ｃｏｏｋｉｅ：example", "Authorization：example", "token=example", "密码：example"):
            for field in ("filename", "主营业务"):
                p = request(doc)
                if field == "filename":
                    p["filename"] = suspect + ".txt"
                else:
                    p["edited"][0][field] = suspect
                with self.subTest(suspect=suspect, field=field), self.assertRaises(ValueError) as failure:
                    desktop.dispatch("applyImport", p)
                self.assertNotIn("example", str(failure.exception))

    def test_missing_or_conflicting_provenance_rejected(self):
        doc = upload("虚拟摘录.txt", VISIBLE)
        for change in [{"agency": ""}, {"agency": "企业预警通"}, {"agency": "其他机构"},
                       {"queriedAt": ""}, {"queriedAt": "2024-11-05T10:00:00"},
                       {"queriedAt": "2999-11-05T10:00:00+08:00"}, {"queriedAt": "1980-10-10T00:00:00Z"},
                       *[{"url": url} for url in ("http://qcc.com/company/example", "https://qcc.com/",
                          "https://qcc.com.invalid/company/example", "https://example.invalid/fake",
                          "https://user:pass@qcc.com/company/example", "https://qcc.com/login/abc",
                          "https://qcc.com/company/../a", "https://qcc.com/company/abc?a=1",
                          "https://qcc.com/company/abc#part", "https://qcc.com/session/abc")]]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                desktop.dispatch("applyImport", request(doc, source={**CITATION, **change}))
        no_source = request(doc)
        del no_source["source"]
        with self.assertRaises(ValueError):
            desktop.dispatch("applyImport", no_source)
        self.assertEqual(intake_review.provenance(CITATION), CITATION)

    def test_existing_original_and_corrected_subjects_must_agree(self):
        for key, other in (("企业名称", "另一虚构公司"), ("统一社会信用代码", "91000000123456789Y")):
            for target in ("case", "original", "edited"):
                doc = upload("演示.txt", VISIBLE)
                p = request(doc)
                data = {"case": p["case"]["企业与申请"], "original": p["extraction"]["records"][0]["values"],
                        "edited": p["edited"][0]}[target]
                data[key] = other
                before = deepcopy(p)
                with self.subTest(key=key, target=target), self.assertRaisesRegex(ValueError, "冲突"):
                    desktop.dispatch("applyImport", p)
                self.assertEqual(p, before)
        several = upload("多主体.txt", VISIBLE + "\n企业名称：第二个虚构公司")
        self.assertTrue(several["extraction"]["blocked"])
        with self.assertRaisesRegex(ValueError, "冲突"):
            desktop.dispatch("applyImport", request(several))
        with self.assertRaises(ValueError):
            desktop.dispatch("applyImport", request(upload("演示.txt", VISIBLE), case=intake.skeleton()))

    def assert_preview(self, doc):
        encoded, = doc["pages"]
        raw = base64.b64decode(encoded, validate=True)
        self.assertNotIn(b"test-source-only", raw)
        with Image.open(io.BytesIO(raw)) as preview:
            self.assertEqual(preview.format, "JPEG")
            self.assertEqual(preview.mode, "RGB")
            self.assertLessEqual(max(preview.size), 2100)
            self.assertFalse(preview.getexif())
            preview.verify()

    def test_license_image_and_scan_preview_and_per_field_source(self):
        self.ocr.side_effect = None
        self.ocr.return_value = OCR
        for ext in ("png", "jpg", "pdf"):
            with self.subTest(ext=ext):
                self.ocr.reset_mock()
                doc = upload("模拟执照." + ext, document(ext), "license")
                self.ocr.assert_called_once()
                self.assert_preview(doc)
                extraction = doc["extraction"]
                item, = extraction["records"]
                self.assertEqual(set(item["values"]), set(intake_review.BASIC))
                accepted = desktop.dispatch("applyImport", request(doc, case=intake.skeleton()))
                self.assertIsNone(accepted["source"])
                self.assertEqual(accepted["incoming"]["企业与申请"], item["values"])
                origin = accepted["incoming"]["资料来源"]["企业与申请"]["企业名称"]
                self.assertIn("PDF 第 1 页" if ext == "pdf" else "图 1", origin)

    def test_without_ocr_or_usable_text_keep_preview_for_manual_correction(self):
        for ext in ("png", "pdf"):
            for error in (ValueError("未找到本地 OCR 组件"), None):
                with self.subTest(ext=ext, error=error):
                    self.ocr.side_effect, self.ocr.return_value = error, ""
                    doc = upload("缺少文字." + ext, document(ext), "license")
                    self.assert_preview(doc)
                    self.assertFalse(doc["extraction"]["records"])
                    self.assertIn("补正", str(doc["warnings"]))
                    if error:
                        self.assertIn("OCR 组件", str(doc["warnings"]))
                    with self.assertRaises(ValueError):
                        desktop.dispatch("applyImport", request(doc, edited=[{}]))
                    manual = request(doc, case=intake.skeleton(), edited=[{"企业名称": NAME}])
                    delta = desktop.dispatch("applyImport", manual)["incoming"]
                    self.assertEqual(delta["企业与申请"], {"企业名称": NAME})
                    self.assertIn("人工补正", delta["资料来源"]["企业与申请"]["企业名称"])

    def test_conflicting_licenses_and_page_limit(self):
        self.ocr.side_effect = [OCR, OCR.replace(NAME, "另一虚构公司")]
        doc = upload("同卷两家公司.pdf", document("pdf", 2), "license")
        self.assertEqual(len(doc["pages"]), 2)
        self.assertTrue(doc["extraction"]["blocked"])
        with self.assertRaisesRegex(ValueError, "冲突"):
            desktop.dispatch("applyImport", request(doc))
        self.ocr.reset_mock()
        with self.assertRaisesRegex(ValueError, "4 页"):
            upload("超页数.pdf", document("pdf", 5), "license")
        self.ocr.assert_not_called()
