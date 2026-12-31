"""Local drafting from fictitious in-memory cases only."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

scripts = Path(__file__).resolve().parents[1] / "scripts"
if scripts.is_dir():
    sys.path.insert(0, str(scripts))
import desktop
import local_draft


class LocalDraftTests(unittest.TestCase):
    def setUp(self):
        self.name = "虚构样本甲公司"
        self.c = desktop.cleaned({"企业与申请": {"企业名称": self.name, "报告基准日": "2026-06-30",
            "主营业务": "纸盒制造", "申请金额": "600", "期限": "12", "资金用途": "采购原料"}})

    def draft(self, mode="both", project=False):
        checked = desktop.examine(self.c, {"mode": mode, "type": "project" if project else "general"})
        original, calculations = deepcopy(self.c), deepcopy(checked)
        result = local_draft.compose(self.c, checked, mode, project)
        self.assertEqual((self.c, checked), (original, calculations))
        self.assertIsNot(result["企业与申请"], self.c["企业与申请"])
        return result

    def test_preserve_work_and_limit_mode(self):
        self.c["分析"]["财务分析"] = " 人工意见。 "
        self.c["审批反馈"] = [{"问题原文": "用途？", "答复": "已手写。"},
                              {"问题原文": "经营情况？", "依据文件及定位": "附件甲第1页"}]
        report = self.draft("report")
        self.assertEqual(report["审批反馈"], self.c["审批反馈"])
        self.assertEqual(report["分析"]["财务分析"], " 人工意见。 ")
        self.assertIn("600.00万元", report["分析"]["调查摘要"])
        self.assertFalse(report["分析"].get("项目风险及建议"))
        replies = self.draft("feedback")
        self.assertEqual(replies["分析"], self.c["分析"])
        self.assertEqual(replies["审批反馈"][0], self.c["审批反馈"][0])
        self.assertIn("纸盒制造", replies["审批反馈"][1]["答复"])
        self.assertEqual("附件甲第1页", replies["审批反馈"][1]["依据文件及定位"])

    def test_financial_units_and_date(self):
        self.c["财务数据"] = [dict(期间起始日="2025-01-01", 期末日期="2025-12-31", 报表口径="合并",
            金额单位="元", 来源文件及页码="模拟报表第2页", 资产总额=100000, 负债总额=30000,
            所有者权益=60000, 营业收入=210000, 经营活动现金流量净额=-15000),
            dict(期间起始日="2026-01-01", 期末日期="2026-12-31", 报表口径="合并", 金额单位="万元", 营业收入=8899)]
        self.c["审批反馈"] = [{"问题原文": "说明经营现金流变动和资产负债率。"}]
        item = self.draft()["审批反馈"][0]
        self.assertIn("21.00万元", item["答复"])
        self.assertIn("现金净流出", item["答复"])
        self.assertIn("差额", item["答复"])
        self.assertNotIn("30.00%", item["答复"])
        self.assertNotIn("8,899", item["答复"])
        self.assertIn("模拟报表第2页", item["依据文件及定位"])

    def test_credit_mismatch_and_overdue(self):
        self.c["审批反馈"] = [{"问题原文": "说明征信逾期。"}]
        self.c["企业征信"] = dict(报告主体="虚构样本乙公司", 报告日期="2026-06-01", 金额单位="万元", 当前逾期金额=78)
        self.c["资料来源"]["企业征信"] = {"当前逾期金额": "虚构信用报告第5页"}
        item = self.draft()["审批反馈"][0]
        self.assertIn("不一致", item["答复"])
        self.assertNotIn("78", item["答复"])
        self.assertNotIn("第5页", item["依据文件及定位"])
        self.c["企业征信"]["报告主体"] = self.name
        item = self.draft()["审批反馈"][0]
        self.assertIn("当前存在逾期", item["答复"])
        self.assertIn("第5页", item["依据文件及定位"])
        self.c["企业征信"]["当前逾期金额"] = 0
        self.assertIn("历史情况需另查", self.draft()["分析"]["征信分析"])
        self.c["企业征信"]["金额单位"] = ""
        self.assertIn("当前逾期情况待核", self.draft()["分析"]["征信分析"])

    def test_project_funding_and_cash_flow(self):
        self.c["项目贷款"] = dict(项目总投资=1000, 计划资本金=300, 已到位资本金=120, 拟用本笔贷款=600, 其他资金=40)
        self.c["资料来源"]["项目贷款"] = {"已到位资本金": "虚构回单第1页"}
        self.c["项目现金流"] = [dict(期间="第一年", 可用于还本付息的现金流=80, 期初贷款余额=0,
            本期提款=600, 应还本金=90, 应付利息=10, 依据文件及定位="模拟测算第3页")]
        self.c["审批反馈"] = [{"问题原文": "资金缺口和资本金到位？"}, {"问题原文": "首年如何还本付息？"}]
        result = self.draft(project=True)
        funding, service = result["审批反馈"]
        self.assertIn("计划资金缺口为60.00万元", funding["答复"])
        self.assertIn("较计划少180.00万元", funding["答复"])
        self.assertIn("虚构回单", funding["依据文件及定位"])
        self.assertIn("差额20.00万元", service["答复"])
        self.assertIn("本息合计100.00万元", service["答复"])
        self.assertIn("模拟测算", service["依据文件及定位"])
        self.assertIn("0.80倍", result["分析"]["项目风险及建议"])

    def test_unrecognized_and_missing_data(self):
        self.c["审批反馈"] = [{"问题原文": "请说明其他事项", "已补充事实或说明": "申请人称明天提交"},
                              {"问题原文": "资本金到位情况？"}]
        item, funding = self.draft("feedback", True)["审批反馈"]
        self.assertIn("申请人称明天提交", item["答复"])
        self.assertIn("待核", item["答复"])
        self.assertIn("原始凭证", item["待补材料"])
        self.assertIn("到账情况待核", funding["答复"])
        self.assertNotIn("0.00万元", funding["答复"])
        with self.assertRaises(ValueError):
            self.draft("other")

    def test_long_generated_text_remains_importable(self):
        self.c["企业与申请"]["主营业务"] = "甲" * 30000
        self.c["审批反馈"] = [{"问题原文": "主营业务情况？"}]
        result = desktop.cleaned(self.draft())
        self.assertEqual(result["企业与申请"]["主营业务"], "甲" * 30000)
        self.assertIn("待核", result["分析"]["经营分析"])
        self.assertIn("待核", result["审批反馈"][0]["答复"])
