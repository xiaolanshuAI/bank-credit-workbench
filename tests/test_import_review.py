"""Offline workflow across reference DOCX, local candidate review and report export."""
from copy import deepcopy
from html import unescape
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from docx import Document

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "scripts"), str(root / "tests")]
import desktop
import import_samples as sample
import intake_review
import public_info

NAME = sample.NAME
CODE = "91000000000000000X"
LEI = "DEMO00FICTIONALABC00"
OLD_NAME = "本次不得沿用的旧客户有限公司"


def dispatch(action, **payload):
    return desktop.dispatch(action, payload, nonce="offline-review-test")


def imported(kind, name, raw):
    return dispatch("import", kind=kind, **desktop.packed(name, raw))


def review_payload(case, doc):
    data = doc["extraction"]
    edited = [dict(r["values"]) for r in data["records"]] or [{}]
    return dict(case=case, filename=doc["name"], extraction=data, confirmed=True, edited=edited)


def case_with_name():
    return desktop.cleaned({"企业与申请": {"企业名称": NAME, "报告基准日": "2025-01-31"}})


def old_report():
    doc = Document()
    doc.add_paragraph("企业名称：" + OLD_NAME)
    doc.add_paragraph("统一社会信用代码：往年旧码")
    doc.add_paragraph("资产总计：778855")
    doc.add_paragraph("营业收入：114477")
    doc.add_paragraph("未结清信贷余额：102030")
    doc.add_paragraph("当前逾期金额：223344")
    doc.add_paragraph("应收账款：只在旧报告中有值")
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def merge_new(case, delta):
    """For this fixture each data group is reviewed exactly once."""
    for group in ("企业与申请", "企业征信"):
        case[group].update(delta.get(group, {}))
        case["资料来源"][group].update(delta["资料来源"].get(group, {}))
    case["财务数据"].extend(delta.get("财务数据", []))
    case["核对事项"].extend(delta["核对事项"])


class CandidateReviewTests(unittest.TestCase):
    def setUp(self):
        for entry in ("socket.socket.connect", "socket.getaddrinfo", "subprocess.Popen",
                      "public_info.HTTPSConnection", "desktop.providers.run"):
            guard = patch(entry, side_effect=AssertionError("测试禁止外部调用"))
            guard.start()
            self.addCleanup(guard.stop)

    def test_generic_plan_and_mixed_attachment(self):
        groups={x["group"] for x in dispatch("generic",type="project",mode="both")["needs"]}
        self.assertTrue({"财务数据","企业征信","项目贷款"}.issubset(groups))
        with self.assertRaisesRegex(ValueError,"拆分"):
            imported("material","混合资料.xlsx",sample._xlsx(sample.FINANCIAL+sample.CREDIT))
        raw=sample._pdf(["营业收入 1000","当前逾期金额 0","企业信用报告",NAME,"虚构测试数据不用于审批"])
        with self.assertRaisesRegex(ValueError,"拆分"):
            imported("material","混合资料.pdf",raw)

    def test_reference_to_verified_inputs_and_export(self):
        reference = imported("reference", OLD_NAME + ".docx", old_report())
        needs = reference["needs"]
        for ext in ("xlsx", "pdf"):
            with self.subTest(format=ext):
                self.workflow(needs, ext)

    def workflow(self, needs, ext):
        case = case_with_name()

        def statuses():
            got = dispatch("needStatus", case=case, needs=needs)["statuses"]
            return dict(zip((item["key"] for item in needs), got))

        prior = statuses()
        self.assertEqual(prior["企业名称"], "已录入")
        self.assertEqual(prior["统一社会信用代码"], "待补充")
        self.assertEqual(prior["资产总额"], "待补充")
        self.assertEqual(prior["当前逾期金额"], "待补充")
        documents = []
        for category, kind in (("financial", "finance"), ("credit", "credit")):
            raw = getattr(sample, category + "_" + ext)()
            name = "虚构原件" + category + "." + ext
            doc = imported("material" if ext == "pdf" else kind, name, raw)
            documents.append(doc)
            self.assertEqual(doc["extraction"]["kind"], kind)
            self.assertIsNone(doc["case"])
            if kind == "credit":
                self.assertNotIn("当前逾期金额", doc["extraction"]["records"][0]["missing"])
            before = deepcopy(case)
            request = review_payload(case, doc)
            with self.assertRaises(ValueError):
                dispatch("applyImport", **dict(request, confirmed=False))
            delta = dispatch("applyImport", **request)["incoming"]
            self.assertEqual(case, before)
            self.assertNotIn(doc["text"], str(delta))
            merge_new(case, delta)
            self.assertEqual(statuses()["资产总额"], "已录入")
            self.assertEqual(statuses()["当前逾期金额"], "已录入" if kind == "credit" else "待补充")

        # The query is authorized after the two business documents are in the case.
        # Capture exactly what the network layer would receive, with no real socket.
        query = dict(source="gleif", term=case["企业与申请"]["企业名称"])
        reply = {"data": [{"type": "lei-records", "id": LEI, "attributes": {
            "lei": LEI, "registration": {"status": "ISSUED"},
            "entity": {"legalName": {"name": NAME}, "status": "ACTIVE",
                       "jurisdiction": "CN", "registeredAs": CODE}}}]}
        with patch.object(public_info, "_fetch", return_value=reply) as fetch:
            plan = dispatch("lookupPreview", **query)
            fetch.assert_not_called()
            result, = dispatch("lookup", **query, confirmed=True, ticket=plan["ticket"])["items"]
            fetch.assert_called_once()
            sent, = fetch.call_args.args
            self.assertEqual(sent, {k: v for k, v in plan.items() if k != "ticket"})
            self.assertEqual(sent["request"], sent["target"])
            self.assertEqual(parse_qs(urlsplit(sent["request"]).query), {
                "filter[entity.legalName]": [NAME], "page[number]": ["1"], "page[size]": ["5"]})
            for doc in documents:
                for private in (doc["name"], doc["text"], doc["fingerprint"]):
                    self.assertNotIn(private, str(sent))

        self.assertEqual(statuses()["统一社会信用代码"], "待补充")
        self.assertTrue(result["usable"])
        # Reproduce the explicitly confirmed selection made by the local review page.
        self.assertEqual(result["subject"], NAME)
        loc = result["agency"] + " · 查询于 " + result["queriedAt"] + " · " + result["url"]
        case["企业与申请"].update({"统一社会信用代码": result["code"], "其他说明": result["text"]})
        case["资料来源"]["企业与申请"].update({"统一社会信用代码": loc, "其他说明": loc})
        result.update(used=True, status="已人工引用")
        self.assertEqual(case["企业与申请"]["统一社会信用代码"], CODE)
        self.assertEqual(statuses()["统一社会信用代码"], "已录入")
        self.assertEqual(statuses()["应收账款"], "待补充")
        self.assertEqual(case["企业征信"]["当前逾期金额"], "0")
        self.assertEqual(len(case["财务数据"]), 1)

        # Save and restore just the structured case. Source references must survive.
        saved = json.dumps(case, ensure_ascii=False).encode()
        restored = imported("material", "本案.json", saved)["case"]
        self.assertEqual(restored, desktop.cleaned(case))
        args = dict(case=restored, mode="report", type="general")
        checked = dispatch("check", **args)
        self.assertEqual(checked["fields"]["负债率1"], "40.00%")
        self.assertEqual(checked["fields"]["未结清信贷余额"], "900.00")
        args["case"] = dispatch("localDraft", **args)["case"]
        preview = dispatch("preview", task="draft", materials=[], config={"provider": "codex"},
                           redact=True, **args)
        self.assertIn('"材料": []', preview["body"])
        self.assertNotIn("【工作表", preview["body"])
        self.assertNotIn("【PDF 第", preview["body"])
        self.assertNotIn(OLD_NAME, preview["body"])
        for source in documents:
            self.assertNotIn(source["text"], preview["body"])
            self.assertNotIn(source["fingerprint"], preview["body"])
            self.assertNotIn(source["text"], saved.decode())
        files = dispatch("export", **args, needs=needs, publicLog=[result])["files"]
        word, = (f for f in files if f["name"].endswith(".docx"))
        report = dispatch("import", kind="material", **word)["text"]
        notes, = (f for f in files if f["name"].endswith(".md"))
        audit = unescape(desktop.decode(notes["data"]).decode())
        self.assertIn(NAME, report)
        self.assertIn("40.00%", report)
        self.assertIn("900.00", report)
        for token in ("已录入　当前逾期金额", "待补充　应收账款", LEI, result["url"],
                      result["queriedAt"], *[d["name"] for d in documents]):
            self.assertIn(token, audit)
        for source, key in zip(documents, ("资产总额", "当前逾期金额")):
            self.assertIn(source["extraction"]["records"][0]["locations"][key], audit)
        for old in (OLD_NAME, "往年旧码", "778855", "114477", "102030", "223344", "只在旧报告中有值"):
            self.assertNotIn(old, report + audit)

    def test_missing_fields_and_corrections_remain_traceable(self):
        doc = intake_review.read("演练.xlsx", sample.financial_xlsx(), "finance")
        row, = doc["extraction"]["records"]
        self.assertIn("货币资金", row["missing"])
        request = review_payload(case_with_name(), doc)
        request["edited"][0].update({"货币资金": 0, "营业成本": "800", "意外栏目": "不应进入案卷"})
        accepted = intake_review.accept(request["case"], request)
        item, = accepted["incoming"]["财务数据"]
        self.assertNotIn("意外栏目", item)
        self.assertEqual(item["货币资金"], "0")
        self.assertEqual(item["营业成本"], "800")
        self.assertEqual(row["values"]["营业成本"], "810")
        trail = item["来源文件及页码"]
        self.assertIn("货币资金 人工补正", trail)
        self.assertIn("营业成本 人工补正", trail)
        self.assertIn(row["locations"]["营业成本"], trail)

    def test_blank_extraction_retains_manual_review_path(self):
        raw = sample._xlsx([("虚构登记摘要",), ("须人工辨认的非标准栏目", "未知")])
        doc = imported("credit", "人工核对.xlsx", raw)
        self.assertEqual(doc["extraction"]["records"], [])
        self.assertIn("未识别", str(doc["extraction"]["warnings"]))
        request = review_payload(case_with_name(), doc)
        with self.assertRaises(ValueError):
            dispatch("applyImport", **request)
        request["edited"][0].update({"报告主体": NAME, "金额单位": "万元", "当前逾期金额": "0"})
        with self.assertRaisesRegex(ValueError, "报告日期"):
            dispatch("applyImport", **request)
        request["edited"][0]["报告日期"] = "2025-01-15"
        change = dispatch("applyImport", **request)["incoming"]
        self.assertEqual(change["企业征信"]["当前逾期金额"], "0")
        self.assertNotIn("未结清信贷余额", change["企业征信"])
        self.assertIn("人工补正", change["资料来源"]["企业征信"]["当前逾期金额"])

    def test_cannot_rename_original_subject_to_avoid_a_conflict(self):
        for kind, make in (("finance", sample.financial_pdf), ("credit", sample.credit_pdf)):
            doc = imported(kind, "其他主体.pdf", make())
            with self.subTest(kind=kind):
                case = case_with_name()
                case["企业与申请"]["企业名称"] = OLD_NAME
                original = deepcopy(case)
                req = review_payload(case, doc)
                if kind == "credit":
                    req["edited"][0]["报告主体"] = OLD_NAME
                with self.assertRaisesRegex(ValueError, "主体冲突"):
                    dispatch("applyImport", **req)
                self.assertEqual(case, original)
        mixed = sample._xlsx([*sample.FINANCIAL, ("编制单位", OLD_NAME)])
        doc = imported("finance", "混合主体.xlsx", mixed)
        self.assertTrue(doc["extraction"]["blocked"])
        with self.assertRaisesRegex(ValueError, "冲突"):
            dispatch("applyImport", **review_payload(case_with_name(), doc))

    def test_enterprise_provenance_and_raw_content_exclusion(self):
        raw = f"企业名称：{NAME}\n统一社会信用代码：{CODE}\n导航：原网页标志不可保留".encode()
        doc = imported("enterprise", "登记摘要.txt", raw)
        self.assertEqual(doc["text"], "")
        self.assertNotIn("原网页标志", str(doc))
        case = case_with_name()
        req = review_payload(case, doc)
        source = dict(agency="企查查", url="https://www.qcc.com/firm/fictional",
                      queriedAt="2025-01-16T12:00:00+08:00")
        for changes in ({"url": source["url"] + "?sid=synthetic"},
                        {"url": "https://invalid.example/file"}, {"queriedAt": "2025-01-16"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                dispatch("applyImport", **req, source={**source, **changes})
        accepted = dispatch("applyImport", **req, source=source)
        self.assertEqual(accepted["source"], source)
        ref = accepted["incoming"]["资料来源"]["企业与申请"]["统一社会信用代码"]
        for part in (*source.values(), "第 2 行"):
            self.assertIn(part, ref)
        case["企业与申请"]["统一社会信用代码"] = "91000000000000000A"
        with self.assertRaisesRegex(ValueError, "统一社会信用代码"):
            dispatch("applyImport", **req, source=source)

    def test_offline_license_can_establish_subject_when_ocr_is_unavailable(self):
        from PIL import Image
        image = io.BytesIO()
        Image.new("RGB", (320, 180), "white").save(image, "PNG")
        with patch("sources._ocr", side_effect=ValueError("无本机文字识别")):
            doc = imported("license", "虚构营业执照.png", image.getvalue())
        self.assertEqual(doc["extraction"]["records"], [])
        page, = doc["pages"]
        self.assertTrue(desktop.decode(page).startswith(b"\xff\xd8"))
        empty = desktop.cleaned({"企业与申请": {}})
        request = review_payload(empty, doc)
        request["edited"][0].update({"企业名称": NAME, "统一社会信用代码": CODE})
        delta = dispatch("applyImport", **request)["incoming"]
        self.assertIn("人工补正", delta["资料来源"]["企业与申请"]["企业名称"])
        self.assertNotIn(page, str(delta))
        credit = imported("credit", "虚构信用报告.pdf", sample.credit_pdf())
        with self.assertRaisesRegex(ValueError, "企业全称"):
            dispatch("applyImport", **review_payload(empty, credit))
        merge_new(empty, delta)
        accepted = dispatch("applyImport", **review_payload(empty, credit))
        self.assertEqual(accepted["incoming"]["企业征信"]["报告主体"], NAME)


if __name__ == "__main__":
    unittest.main()
