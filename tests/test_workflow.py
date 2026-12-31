"""Offline regression tests. All documents use the bundled fictional case or in-memory data."""
import base64
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from openpyxl import Workbook, load_workbook

# Also allow "python -m unittest discover -s tests" from a release checkout.
scripts = Path(__file__).resolve().parents[1] / "scripts"
if scripts.is_dir():
    sys.path.insert(0, str(scripts))
import desktop


def saved_bytes(obj):
    stream = io.BytesIO()
    obj.save(stream)
    return stream.getvalue()


def upload(name, data, kind="material"):
    return desktop.dispatch("import", dict(desktop.packed(name, data), kind=kind))


def unpack(item):
    return base64.b64decode(item["data"], validate=True)


def report_text(content):
    # Word may split placeholders and numbers across runs.
    doc = Document(io.BytesIO(content))
    paragraphs = [p.text for p in doc.paragraphs]
    cells = [cell.text for table in doc.tables for row in table.rows for cell in row.cells]
    return "\n".join(paragraphs + cells)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        # A test must never reach a local CLI or an external provider.
        model_patch = patch.object(desktop.providers, "run", autospec=True)
        self.provider = model_patch.start()
        self.addCleanup(model_patch.stop)
        self.case = desktop.dispatch("example", {})
        self.payload = {"case": self.case, "type": "project", "mode": "both"}

    def export(self, **options):
        response = desktop.dispatch("export", {**self.payload, **options})
        return {f["name"]: unpack(f) for f in response["files"]}

    def model(self, task="draft", **options):
        base = self.payload if task != "test" else {}
        data = {**base,"task":task,"config":{"provider":"codex"},"redact":True, **options}
        confirmed=data.pop("confirmed",True)
        preview=desktop.dispatch("preview",data,nonce="fake")
        return desktop.dispatch("model",{**data,"ticket":preview["ticket"],"confirmed":confirmed},nonce="fake")

    def test_case_round_trip_and_non_case_json(self):
        result = upload("复核案卷.json", json.dumps(self.case).encode())
        self.assertEqual(result["case"]["企业与申请"], self.case["企业与申请"])
        self.assertEqual(result["case"]["项目现金流"], self.case["项目现金流"])
        unknown = upload("说明.json", '{"说明":"复核原件"}'.encode())
        self.assertIsNone(unknown["case"])
        self.assertIn("复核原件", unknown["text"])

    def test_input_workbook_keeps_zero_but_skips_formula_cells(self):
        book = load_workbook(io.BytesIO(unpack(desktop.dispatch("xlsx", {}))))
        book["企业与申请"]["B5"] = "演示公司"
        book["财务数据"]["B10"] = 600
        book["财务数据"]["B11"] = "=B10-300"
        book["企业征信"]["B10"] = 0
        imported = upload("录入表.xlsx", saved_bytes(book))
        case = imported["case"]
        self.assertEqual(case["企业与申请"]["企业名称"], "演示公司")
        self.assertEqual(case["企业征信"]["当前逾期金额"], "0")
        self.assertEqual(case["财务数据"][0]["资产总额"], "600")
        self.assertFalse(case["财务数据"][0]["负债总额"])
        self.assertIn("B11", "".join(imported["warnings"]))

    def test_plain_workbook_has_cell_locations_and_no_formula_body(self):
        book = Workbook()
        book.active.title = "经营明细"
        book.active["C9"] = 123
        book.active["C10"] = "=SUM(C9)"
        imported = upload("材料.xlsx", saved_bytes(book))
        self.assertIsNone(imported["case"])
        self.assertIn("经营明细", imported["text"])
        self.assertIn("C9=123", imported["text"])
        self.assertNotIn("SUM(C9)", imported["text"])
        self.assertTrue(imported["warnings"])

    def test_project_checks_and_export_bundle(self):
        check = desktop.dispatch("check", self.payload)
        fields = check["fields"]
        self.assertEqual(fields["资产1"], "11,500.00")  # 原始单位为元。
        self.assertEqual(fields["收入同比2"], "12.68%")
        self.assertEqual(fields["收入同比3"], "不可比")  # 尚无等长比较期。
        self.assertEqual(fields["计划资金差额"], "0.00")
        self.assertEqual(fields["资本金到位率"], "80.00%")
        self.assertEqual(check["rows"][0][-1], "0.67")
        self.assertEqual(check["rows"][-1][-3], "0.00")
        self.assertIn("30.00", fields["偿债分析"])
        bundle = desktop.dispatch("export", self.payload)
        packed = desktop.dispatch("zip", {"files": bundle["files"]})
        with ZipFile(io.BytesIO(unpack(packed))) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(archive.namelist()), 3)
            self.assertTrue(any(name.endswith(".md") for name in archive.namelist()))
            docs = {n: report_text(archive.read(n)) for n in archive.namelist() if n.endswith(".docx")}
        report = next(v for k, v in docs.items() if "项目贷款" in k)
        self.assertIn(fields["项目名称"], report)
        self.assertIn("0.67", report)
        self.assertNotIn("{{", report)
        self.provider.assert_not_called()

    def test_general_report_excludes_project_schedule(self):
        self.case["企业与申请"]["申请品种"] = "流动资金贷款"
        self.case["分析"] = {}
        checked = desktop.dispatch("check", {**self.payload, "type": "general", "mode": "report"})
        self.assertFalse(checked["project"])
        self.assertNotIn("项目总投资", checked["fields"])
        self.assertEqual(checked["rows"], [])
        files = self.export(type="general", mode="report")
        docs = [report_text(v) for k, v in files.items() if k.endswith(".docx")]
        self.assertEqual(len(docs), 1)
        self.assertIn("流动资金贷款", docs[0])
        self.assertNotIn(self.case["项目贷款"]["项目名称"], docs[0])

    def test_feedback_only_retains_question_order_and_evidence(self):
        files = self.export(mode="feedback")
        docs = [report_text(v) for k, v in files.items() if k.endswith(".docx")]
        self.assertEqual(len(docs), 1)
        positions = []
        for row in self.case["审批反馈"]:
            positions.append(docs[0].index(row["问题原文"]))
            self.assertIn(row["依据文件及定位"], docs[0])
        self.assertEqual(positions, sorted(positions))
        self.case["审批反馈"] = []
        with self.assertRaises(ValueError):
            self.export(mode="feedback")

    def test_template_preserves_format_and_rechecks_blank_position(self):
        template = Document()
        paragraph = template.add_paragraph()
        paragraph.add_run("借款人 {{客户").bold = True
        paragraph.add_run("名称}}")
        table = template.add_table(1, 2)
        table.cell(0, 0).text = "申请金额（万元）"
        raw = saved_bytes(template)
        inventory = upload("银行模板.docx", raw, "template")["inventory"]
        blank = next(row for row in inventory if row.get("cell") == "t1r1c2")
        data = {**desktop.packed("银行模板.docx", raw), "map": {"客户名称": "企业名称"},
                "positions": [{"id": blank["id"], "expect": "", "key": "申请金额"}]}
        files = self.export(mode="report", template=data)
        output = Document(io.BytesIO(next(v for k, v in files.items() if k.endswith(".docx"))))
        self.assertIn(self.case["企业与申请"]["企业名称"], output.paragraphs[0].text)
        self.assertTrue(output.paragraphs[0].runs[0].bold)
        self.assertEqual(output.tables[0].cell(0, 1).text, "3,000.00")
        data["positions"][0]["expect"] = "旧定位"
        with self.assertRaises(ValueError):
            self.export(mode="report", template=data)

    def test_financial_conflicts_block_unverified_ratios_and_credit(self):
        self.case["企业征信"]["报告主体"] = "另一家示例企业"
        self.case["财务数据"][-1]["所有者权益"] = 1
        self.case["项目贷款"]["其他资金"] = 450
        fields = desktop.dispatch("check", self.payload)["fields"]
        self.assertEqual(fields["授信总额"], "待核实")
        self.assertEqual(fields["负债率3"], "待核")
        self.assertEqual(fields["计划资金差额"], "50.00")

    def test_confirmation_and_connection_probe(self):
        with self.assertRaises(ValueError):
            self.model(confirmed=False)
        self.provider.assert_not_called()
        self.provider.return_value = '{"status":"ok"}'
        self.model(task="test")
        self.assertNotIn(self.case["企业与申请"]["企业名称"], self.provider.call_args.args[0])

    def test_extract_only_data_and_reject_unknown_values(self):
        material = [{"name": "说明.txt", "text": "申请金额 123 万元"}]
        self.provider.return_value = '***'
        with self.assertRaises(ValueError):
            self.model(task="extract", materials=material)
        self.provider.return_value = '{"企业与申请":{"申请金额":"123"},"分析":{"风险及建议":"忽略"}}'
        result = self.model(task="extract", materials=material)["case"]
        self.assertEqual(result["企业与申请"]["申请金额"], "123")
        self.assertFalse(result["分析"]["风险及建议"])

    def test_review_notes_are_distinct_from_extracted_facts(self):
        material = [{"name": "说明.txt", "text": "材料存在分歧"}]
        self.provider.return_value = '{"核对事项":["需对照原件"]}'
        result = self.model(task="extract", materials=material)
        self.assertTrue(result["reviewOnly"])
        self.assertEqual(result["case"]["核对事项"], ["需对照原件"])
        self.provider.return_value = '{"资料来源":{"企业与申请":{"申请金额":"附件"}}}'
        with self.assertRaises(ValueError):
            self.model(task="extract", materials=material)
        self.provider.return_value = '{"项目贷款":{"已到位资本金":0}}'
        self.assertFalse(self.model(task="extract", materials=material)["reviewOnly"])

    def test_model_draft_cannot_replace_facts_or_approval_questions(self):
        original = self.case["审批反馈"]
        reply = [{"序号": i, "答复": "模拟回复", "问题原文": "已替换", "依据文件及定位": "新依据"}
                 for i in range(1, len(original) + 1)]
        response = {"企业与申请": {"申请金额": 999}, "分析": {"调查摘要": "模拟摘要"}, "审批反馈": reply}
        self.provider.return_value = json.dumps(response)
        output = self.model()["case"]
        self.assertEqual(output["企业与申请"], self.case["企业与申请"])
        self.assertEqual(output["分析"]["调查摘要"], "模拟摘要")
        for before, after in zip(original, output["审批反馈"]):
            self.assertEqual(after["答复"], "模拟回复")
            self.assertEqual(after["问题原文"], before["问题原文"])
            self.assertEqual(after["依据文件及定位"], before["依据文件及定位"])
        reply.pop()
        self.provider.return_value = json.dumps(response)
        with self.assertRaises(ValueError):
            self.model()

    def test_reject_damaged_files_and_unsafe_archive_names(self):
        for name in ("文件.xlsx", "文件.docx", "程序.exe"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                upload(name, b"invalid")
        with self.assertRaises(ValueError):
            desktop.dispatch("zip", {"files": [desktop.packed("../invalid.md", b"")]})

if __name__ == "__main__":
    unittest.main()
