"""Offline structural matching on fictitious documents, including a filled report."""
import copy
import io
import json
from pathlib import Path
import sys
import unittest

root = Path(__file__).resolve().parents[1]
scripts = root / "scripts"
if not scripts.is_dir():
    scripts = root / "bank-credit-report" / "scripts"
sys.path.insert(0, str(scripts))
import intake
from requirements_map import plan, satisfied


def fields(rows):
    return {(r["group"], r["key"]) for r in rows}


class RequirementTests(unittest.TestCase):
    def setUp(self):
        self.c = intake.skeleton()

    def test_placeholders_aliases_and_duplicate_keys(self):
        inventory = [
            {"text": "客户名称：{{借款人名称}}", "fields": ["借款人名称"]},
            {"text": "{{授信额度}}万元，{{贷款期限}}个月。"},
            {"text": "贷款用途（万元）", "cell": "t1r1c1"},
            {"text": "申请金额（万元）", "cell": "t1r1c3"},
            {"fields": ["企业名称", "财务数据[1].营业收入", "营收1", "营收2"]},
        ]
        self.c["企业与申请"]["企业名称"] = "演示新客户"
        before = copy.deepcopy((inventory, self.c))
        rows = plan(inventory, self.c, False)
        self.assertEqual([r["key"] for r in rows], ["企业名称", "申请金额", "期限", "资金用途", "营业收入"])
        self.assertTrue(all(r["material"] and not r["uncertain"] for r in rows))
        self.assertNotIn("演示新客户", str(rows))
        self.assertEqual((inventory, self.c), before)

    def test_scalar_and_list_status(self):
        self.c["企业与申请"]["注册资本"] = 0
        self.assertTrue(satisfied(self.c, "企业与申请", "注册资本"))
        self.assertFalse(satisfied(self.c, "", ""))
        self.assertFalse(satisfied(self.c, "项目现金流", "应付利息"))
        for value in (" ", "\u200b", "待核实", "【待补：财务分析】", "N/A", "—", "{{财务分析}}", None):
            with self.subTest(value=value):
                self.c["分析"]["财务分析"] = value
                self.assertFalse(satisfied(self.c, "分析", "财务分析"))
        self.c["分析"]["财务分析"] = "模拟分析"
        self.assertTrue(satisfied(self.c, "分析", "财务分析"))
        for group, label, key in [("项目现金流", "期间", "应付利息"), ("财务数据", "期末日期", "资产总额"),
                                  ("审批反馈", "原编号", "答复")]:
            with self.subTest(group=group):
                self.c[group] = [{label: "甲", key: 0}, {}, {label: "乙", key: "待确认"}]
                self.assertFalse(satisfied(self.c, group, key))
                self.c[group][-1][key] = "0"
                self.assertTrue(satisfied(self.c, group, key))

    def test_old_business_is_never_used_in_the_new_case(self):
        from docx import Document
        import fill_docx
        doc = Document()
        doc.add_heading("第一章：企业基本情况", level=1)
        doc.add_paragraph("企业名称：虚构蓝星金属有限公司")
        doc.add_paragraph("法定代表人：甲某某")
        doc.add_paragraph("营业规模曾达 979999 万元，后续拟申请更多。")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "申请贷款金额（万元）"
        table.cell(0, 1).text = "886171.78 万元"
        table.cell(1, 0).text = "贷款用途"
        table.cell(1, 1).text = "购买虚构设备订单JX-567"
        doc.add_paragraph("（二）虚构蓝星金属有限公司特设章节")
        doc.add_paragraph("{{甲某某担保贷款886171}}")
        stream = io.BytesIO()
        doc.save(stream)
        rows = plan(fill_docx.inspect(stream), self.c, False)
        output = json.dumps(rows, ensure_ascii=False)
        for sensitive in ("甲某某", "虚构", "979999", "886171", "JX", "567"):
            self.assertNotIn(sensitive, output)
        self.assertTrue({"企业名称", "注册资本", "资金用途", "申请金额", "法定代表人"} <= {r["label"] for r in rows})
        self.assertEqual(sum(r["uncertain"] for r in rows), 3)
        self.assertFalse(any(satisfied(self.c, r["group"], r["key"]) for r in rows))

    def test_uncertain_columns_never_echo_input(self):
        rows = plan([{"text": "秘密业务", "cell": "t1r1c1"}, {"cell": "t1r1c2", "text": ""},
                     {"text": "自定义秘密标题", "style": "Heading 2"},
                     {"text": "客户秘密栏目：________"}, {"text": "{{秘密项目}}"},
                     {"fields": ["秘密项目"]}], self.c, True)
        self.assertEqual(len(rows), 4)
        self.assertNotIn("秘密", str(rows))
        self.assertTrue(all(not r["group"] and not r["key"] and r["uncertain"] for r in rows))

    def test_sections_and_derived_dependencies(self):
        inventory = [{"text": s} for s in (
            "一、授信申请情况", "2.1 财务分析", "（三）企业征信", "四、项目建设与审批进展",
            "五、投资与资金来源", "六、项目现金流与本息偿付", "七、审批反馈",
        )]
        general = fields(plan(inventory, self.c, False))
        self.assertTrue({("企业与申请", "申请金额"), ("企业征信", "报告日期"), ("财务数据", "净利润"),
                         ("分析", "财务分析"), ("审批反馈", "问题原文")} <= general)
        self.assertFalse(any(g.startswith("项目") for g, k in general))
        project = fields(plan(inventory, self.c, True))
        self.assertTrue({("项目贷款", "审批及备案"), ("项目贷款", "已到位资本金"), ("项目现金流", "应还本金")} <= project)
        computed = fields(plan([{"fields": ["负债率2", "资本金到位率", "DSCR"]}], self.c, True))
        self.assertEqual(computed, {("财务数据", "资产总额"), ("财务数据", "负债总额"),
                                    ("项目贷款", "计划资本金"), ("项目贷款", "已到位资本金"),
                                    ("项目现金流", "可用于还本付息的现金流"),
                                    ("项目现金流", "应还本金"), ("项目现金流", "应付利息")})

    def test_every_schema_key_has_an_evidence_prompt(self):
        groups = {**intake.GROUPS, **intake.LISTS, "分析": intake.NARRATIVE}
        for group, keys in groups.items():
            for key in keys:
                with self.subTest(group=group, key=key):
                    row, = plan([{"fields": [group + "." + key]}], self.c, True)
                    self.assertEqual((row["group"], row["key"]), (group, key))
                    self.assertFalse(row["uncertain"])
                    self.assertTrue(row["material"])

    def test_bundled_templates(self):
        import fill_docx
        for template, key in (("企业授信调查报告模板", "经营分析"), ("项目贷款调查报告模板", "建设主体"),
                              ("审批反馈回复模板", "答复")):
            with self.subTest(template=template):
                inventory = fill_docx.inspect(scripts.parent / "assets" / (template + ".docx"))
                rows = plan(inventory, self.c, template.startswith("项目"))
                self.assertIn(key, [r["key"] for r in rows])
                self.assertFalse([r for r in rows if r["uncertain"]])
                self.assertEqual(len(fields(rows)), len(rows))


if __name__ == "__main__":
    unittest.main()
