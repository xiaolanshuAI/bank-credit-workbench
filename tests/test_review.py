"""All records are fictional and stay in memory."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

root = Path(__file__).resolve().parents[1]
scripts = root / "scripts"
if not scripts.is_dir():
    scripts = root / "bank-credit-report" / "scripts"
sys.path.insert(0, str(scripts))
import intake
import review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.case = intake.skeleton()

    def test_no_data_no_checklist_claim(self):
        self.case["资料来源"]["企业与申请"]["申请金额"] = "空表第3页"
        self.case["财务数据"][0]["来源文件及页码"] = "空白表"
        self.case["审批反馈"][0]["答复"] = " \n\t\u200b"
        rows = review.assess(self.case, "both", True)
        self.assertEqual(rows, [])
        self.assertIn("尚无", review.markdown(rows))

    def test_fields_and_project_scope(self):
        case = self.case
        case["企业与申请"]["申请金额"] = "888817"
        case["企业征信"]["当前逾期金额"] = 0
        case["项目贷款"]["项目名称"] = "虚构的星球项目"
        case["资料来源"]["企业与申请"]["申请金额"] = "申请书第1页"
        case["资料来源"]["项目贷款"]["项目名称"] = "可研第3页"
        original = deepcopy(case)
        general = review.assess(case, "report", False)
        self.assertEqual(general, [
            {"label": "申请金额", "source": "申请书第1页", "status": "已标来源"},
            {"label": "当前逾期金额", "source": "", "status": "待补来源"},
        ])
        project = review.assess(case, "both", True)
        self.assertEqual(project[-1]["label"], "项目名称")
        self.assertEqual(project[-1]["source"], "可研第3页")
        self.assertNotIn("888817", str(project))
        self.assertNotIn("星球", str(project))
        self.assertEqual(case, original)

    def test_placeholders_not_evidence(self):
        self.case["企业征信"]["当前逾期金额"] = "无"
        refs = self.case["资料来源"]["企业征信"]
        for source in ("待核实", "【待 补】", "—", "N／A", "来源待补充。", "未提供",
                       "详见附件", "原始依据待补", "暂未提供原件", "待\u200b核实", 0):
            with self.subTest(source=source):
                refs["当前逾期金额"] = source
                row, = review.assess(self.case, "feedback", False)
                self.assertEqual(row["status"], "待补来源")

    def test_periods_and_zero_without_end_date(self):
        self.case["财务数据"] = [
            {"期末日期": "2024-12-31", "来源文件及页码": "模拟年报第3页"},
            {"资产总额": 0}, {},
        ]
        self.case["项目现金流"] = [
            {"期间": "运营年一", "应付利息": "811123", "依据文件及定位": "模型表A3"},
            {"期间": "运营年二", "应还本金": 0},
        ]
        financial = review.assess(self.case, "report", False)
        self.assertEqual(len(financial), 2)
        self.assertIn("2024-12-31", financial[0]["label"])
        self.assertIn("期间待核", financial[1]["label"])
        rows = review.assess(self.case, "both", True)
        self.assertEqual([r["status"] for r in rows], ["已标来源", "待补来源"] * 2)
        self.assertIn("运营年一", rows[2]["label"])
        self.assertEqual(rows[2]["source"], "模型表A3")
        self.assertNotIn("811123", str(rows))

    def test_feedback_is_not_closed_by_a_locator(self):
        question = {"原编号": "甲", "问题原文": "虚构问题", "依据文件及定位": "回函第5页"}
        self.case["审批反馈"] = [
            dict(question, 答复="待回复", 已补充事实或说明="虚构说明"),
            dict(question, 答复="虚构回复", 待补材料="虚构的材料名称"),
            dict(question, 答复="虚构回复", 待补材料="无。"),
            {"原编号": "乙", "待补材料": "待核实"},
        ]
        self.assertEqual(review.assess(self.case, "report", True), [])
        rows = review.assess(self.case, "feedback", True)
        self.assertEqual(len(rows), 4)
        self.assertNotEqual(rows[0]["label"], rows[1]["label"])
        self.assertIn("待补答复", rows[0]["status"])
        self.assertIn("待核补件", rows[0]["status"])
        self.assertEqual(rows[1]["status"], "待补材料")
        self.assertEqual(rows[2]["status"], "已标来源")
        for status in ("待补原文", "待补答复", "待补来源", "待核补件"):
            self.assertIn(status, rows[3]["status"])
        self.assertNotIn("虚构", str(rows))
        self.assertNotIn("已关闭", review.markdown(rows))

    def test_markdown_is_plain_text_in_one_table_row(self):
        source = "![图](https://example.invalid)\r\n| A\u2028<script>\u202e &lt;www.example.invalid"
        md = review.markdown([{"label": "[表](\x60x\x60)", "source": source, "status": "评|价"}])
        table = [line for line in md.splitlines() if line.startswith("|")]
        self.assertEqual(len(table), 3)
        self.assertEqual(table[-1].count("|"), 4)
        for forbidden in ("https:", "www.", "![", "<script>", "&lt;", "\u202e", "\x60", "]("):
            self.assertNotIn(forbidden, md)
        self.assertIn("&#124;", md)
        self.assertIn("人工对照原件", md)

    def test_real_question_and_answer_can_start_with_missing_data(self):
        self.case["审批反馈"] = [
            {"问题原文": "未提供附件的原因是什么？", "答复": "暂无该附件，原件正在调取。",
             "待补材料": "待补第3号附件", "依据文件及定位": "虚构回函第3段"}
        ]
        row, = review.assess(self.case, "both", False)
        self.assertEqual(row["status"], "待补材料")


if __name__ == "__main__":
    unittest.main()
