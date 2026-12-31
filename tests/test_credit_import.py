"""Synthetic text in the worksheet and PDF line formats emitted by sources.read_source."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import credit_import
import intake


class CreditImportTests(unittest.TestCase):
    def parse(self, text):
        obj = credit_import.extract(text)
        self.assertEqual(set(obj), {"subject", "code", "records", "warnings"})
        for r in obj["records"]:
            self.assertTrue(set(r["values"]) <= set(intake.CREDIT))
            self.assertEqual(set(r["values"]), set(r["locations"]))
            self.assertTrue(all(isinstance(v, str) and v for v in r["values"].values()))
            self.assertTrue(all(r["locations"].values()))
        return obj

    def test_sheet_pairs_and_formula(self):
        obj = self.parse("""【工作表 虚拟征信表】
A1=企业名称　B1=虚构样本甲有限公司
A2=统一社会信用代码　B2=91330000000000000X
A3=报告生成日期　B3=2025-08-31　C3=金额单位　D3=人民币万元
A4=授信额度合计　B4=8,050.00　
A5=未结清信贷业务余额　B5=1,240
A6=当前逾期金额　B6=0
A7=历史逾期记录　B7=曾有1笔已结清
A8=相关还款责任余额　B8=【公式或错误值待核】
A9=对外担保余额　B9=30
A10=异常情况说明　B10=资料待补""")
        self.assertEqual(obj["subject"], "虚构样本甲有限公司")
        self.assertEqual(obj["code"], "91330000000000000X")
        r, = obj["records"]
        v = r["values"]
        self.assertEqual(v["报告日期"], "2025-08-31")
        self.assertEqual(v["金额单位"], "万元")
        self.assertEqual(v["授信总额"], "8050.00")
        self.assertEqual(v["未结清信贷余额"], "1240")
        self.assertEqual(v["当前逾期金额"], "0")
        self.assertIn("1笔已结清", v["历史逾期及结清情况"])
        self.assertNotIn("相关还款责任余额", v)
        self.assertIn("对外担保余额", v["对外担保明细"])
        self.assertEqual(r["locations"]["当前逾期金额"], "虚拟征信表!B6")
        self.assertIn("B8", str(obj["warnings"]))

    def test_sheet_horizontal_sparse_values(self):
        obj = self.parse("""【工作表 概要】
A1=报告主体　B1=报告日期　C1=授信总额度（万元）　D1=未结清贷款余额（万元）　E1=当前逾期笔数　F1=当前逾期余额（万元）　G1=相关还款责任余额（万元）
A2=虚构样本甲有限公司　B2=2025/8/31　C2=2,300　E2=4　F2=56　G2=12""")
        r, = obj["records"]
        self.assertEqual(r["values"]["当前逾期金额"], "56")
        self.assertNotIn("未结清信贷余额", r["values"])
        self.assertEqual(r["values"]["相关还款责任余额"], "12")
        self.assertEqual(r["locations"]["相关还款责任余额"], "概要!G2")
        self.assertEqual(r["locations"]["金额单位"], "概要!C1")

    def test_pdf_multiple_pairs_tables_and_location(self):
        obj = self.parse("""【PDF 第 1 页】
企业信用报告
被查询企业名称：虚构样本甲有限公司　统一社会信用代码：91330000000000000X
报告生成时间：2025年8月31日 15:24:31
金额单位：人民币万元
总授信额度：2,000.00；未结清贷款余额：650.50
历史逾期金额：18
【PDF 第 2 页】
当前逾期笔数 当前逾期金额 相关还款责任余额
0 0.00 21
对外担保情况：为虚构样本乙公司担保
关注及不良类情况：待提供明细
查询记录及统计期间：近一年3次
报告范围与完整性：首页和概要""")
        r, = obj["records"]
        v = r["values"]
        self.assertEqual(v["报告日期"], "2025-08-31")
        self.assertEqual(v["授信总额"], "2000.00")
        self.assertEqual(v["未结清信贷余额"], "650.50")
        self.assertEqual(v["当前逾期金额"], "0.00")
        self.assertIn("18", v["历史逾期及结清情况"])
        self.assertEqual(v["相关还款责任余额"], "21")
        self.assertEqual(v["查询记录及统计期间"], "近一年3次")
        self.assertEqual(r["locations"]["相关还款责任余额"], "PDF 第 2 页 第 2 行")
        self.assertEqual(obj["subject"], "虚构样本甲有限公司")

    def test_conflicting_identity_or_date_never_merged(self):
        for row in ["A3=虚构乙公司　B3=20250516　C3=9999", "A3=虚构甲公司　B3=20250517　C3=9999",
                    "【工作表 另一张表】\nA1=统一社会信用代码　B1=91330000000000000X\nA2=统一社会信用代码　B2=91330000000000000Y"]:
            with self.subTest(row=row):
                obj = self.parse("""【工作表 概要】
A1=报告主体　B1=报告日期　C1=授信总额(元)
A2=虚构甲公司　B2=20250516　C2=3456
""" + row)
                self.assertEqual(obj["records"], [])
                self.assertIn("冲突", str(obj["warnings"]))

    def test_ambiguous_fields_and_conflicting_amounts(self):
        obj = self.parse("""【PDF 第 2 页】
企业征信报告
报告主体：虚构样本甲公司
被担保企业名称：虚构样本乙公司
金额单位：万元
当前逾期笔数：13
历史逾期金额：200
逾期金额：37
对外担保余额：55
授信总额：1200
授信总额：1300
未结清贷款余额：800
未结清贷款余额：800.00""")
        v = obj["records"][0]["values"]
        self.assertEqual(obj["subject"], "虚构样本甲公司")
        self.assertNotIn("当前逾期金额", v)
        self.assertNotIn("相关还款责任余额", v)
        self.assertNotIn("授信总额", v)
        self.assertEqual(v["未结清信贷余额"], "800")
        self.assertIn("冲突", str(obj["warnings"]))

    def test_mixed_unknown_units_and_invalid_date(self):
        obj = self.parse("""【PDF 第 1 页】
企业信用报告
报告日期：2025-02-30
授信总额：50万元
当前逾期余额：20元""")
        self.assertIn("冲突", str(obj["warnings"]))
        self.assertEqual(obj["records"], [])
        self.assertIn("报告日期", str(obj["warnings"]))
        obj = self.parse("【PDF 第 1 页】\n当前逾期余额 0\n授信总额 1 100")
        self.assertEqual(obj["records"][0]["values"], {"当前逾期金额": "0"})
        self.assertIn("金额单位", str(obj["warnings"]))

    def test_empty_or_non_credit(self):
        for text in ("", "【工作表 年报】\nA1=企业名称　B1=虚拟甲公司\nA2=净利润　B2=256",
                     "【PDF 第 1 页】\n当前逾期次数 1\n历史最高逾期天数 2"):
            self.assertEqual(self.parse(text)["records"], [])

    def test_explicit_balance_column_only(self):
        obj = self.parse("""【工作表 征信摘要】
A1=报告主体　B1=虚拟纸业有限公司
A2=项目　B2=笔数　C2=余额（万元）
A3=未结清信贷业务　B3=3　C3=700
A4=相关还款责任　B4=2　C4=110
A5=当前逾期　B5=1　C5=0
A6=历史逾期　B6=8　C6=900""")
        row, = obj["records"]
        self.assertEqual(row["values"]["当前逾期金额"], "0")
        self.assertEqual(row["values"]["相关还款责任余额"], "110")
        self.assertEqual(row["values"]["未结清信贷余额"], "700")
        self.assertEqual(row["locations"]["未结清信贷余额"], "征信摘要!C3")
        self.assertEqual(row["locations"]["金额单位"], "征信摘要!C2")

    def test_extra_quantity_labels_do_not_displace_amounts(self):
        obj = self.parse("""【PDF 第 1 页】
企业(机构)名称：虚构样本乙公司  报告编号：1234
授信总额：400万元  当前逾期笔数：2  当前逾期余额：10万元
被担保企业名称：虚构样本甲公司""")
        self.assertEqual(obj["subject"], "虚构样本乙公司")
        self.assertEqual(obj["records"][0]["values"]["当前逾期金额"], "10")
        self.assertEqual(obj["records"][0]["values"]["授信总额"], "400")
