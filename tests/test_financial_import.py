"""The fixtures and all generated binary files use fictitious data in memory."""
import io
from pathlib import Path
import sys
import unittest

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "scripts"), str(root / "tests")]
import credit_import
import financial_import
import import_samples
import intake
import sources


def xlsx(*sheets):
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets:
        sheet = book.create_sheet(title)
        for values in rows:
            sheet.append(values)
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return sources.read_source("模拟用.xlsx", stream.getvalue(), "material")["text"]


class FinancialImportTests(unittest.TestCase):
    def test_real_sample_bytes_reach_both_parsers(self):
        for kind, parser in (("financial", financial_import), ("credit", credit_import)):
            expected = None
            for ext in ("xlsx", "pdf"):
                with self.subTest(kind=kind, ext=ext):
                    data = getattr(import_samples, kind + "_" + ext)()
                    src = sources.read_source("模拟." + ext, data, "material")
                    self.assertNotIn("本机OCR", src["text"])
                    result = parser.extract(src["text"])
                    self.assertEqual(result["subject"], import_samples.NAME)
                    self.assertEqual(result["warnings"], [])
                    row, = result["records"]
                    values = row["values"]
                    self.assertEqual(set(values), set(row["locations"]))
                    if kind == "financial":
                        self.assertTrue(set(values) <= set(intake.FIN))
                        self.assertEqual([values[k] for k in ("资产总额", "负债总额", "所有者权益")],
                                         ["1000", "400", "600"])
                    else:
                        self.assertEqual([values[k] for k in ("未结清信贷余额", "授信总额", "当前逾期金额")],
                                         ["900", "1000", "0"])
                    if expected is not None:
                        self.assertEqual(values, expected)
                    expected = values

    def test_horizontal_balance_sheet_and_separate_income(self):
        src = xlsx(("合并资产负债表", [
            ["编制单位：星舟演练制造有限公司", "单位：人民币万元"],
            ["统一社会信用代码", "91300000X00000000A"],
            ["资产", "2024年12月31日", "2023年12月31日", "负债和权益", "2024-12-31", "2023-12-31"],
            ["资产总计", "1,000.00", 800, "负债合计", 400, 360],
            ["存货", None, 100, "股东权益合计", 600, 440],
        ]), ("合并利润表", [
            ["单位（万元）"], ["项目", "2024年度", "2023年度"],
            ["一、营业收入", 1200, 1050], ["减：营业成本", 810, 800],
            ["四、净利润（净亏损以负号填列）", 0, "（22.35）"],
        ]))
        got = financial_import.extract(src)
        self.assertEqual(got["subject"], import_samples.NAME)
        self.assertEqual(got["code"], "91300000X00000000A")
        current, old = got["records"]
        self.assertEqual(current["values"]["期末日期"], "2024-12-31")
        self.assertEqual(current["values"]["资产总额"], "1000.00")
        self.assertEqual(current["values"]["净利润"], "0")
        self.assertEqual(current["values"]["营业成本"], "810")
        self.assertNotIn("存货", current["values"])
        self.assertEqual(old["values"]["净利润"], "-22.35")
        self.assertEqual(old["values"]["负债总额"], "360")
        self.assertIn("合并资产负债表!F4", old["locations"]["负债总额"])
        self.assertIn("合并利润表!C5", old["locations"]["净利润"])

    def test_vertical_periods_and_scope(self):
        text = xlsx(("模拟数据", [
            ["期间", "报表口径", "金额单位", "资产总计", "负债合计", "经营活动产生的现金流量净额"],
            ["2024年1-6月", "合并", "元", 1000, 400, "−4.2"],
            ["2023年1月1日至2023年6月30日", "单体", "千元", 300, 104, 0],
        ]))
        a, b = financial_import.extract(text)["records"]
        self.assertEqual(a["values"]["期间起始日"], "2024-01-01")
        self.assertEqual(a["values"]["期末日期"], "2024-06-30")
        self.assertEqual(a["values"]["经营活动现金流量净额"], "-4.2")
        self.assertEqual(b["values"]["期间起始日"], "2023-01-01")
        self.assertEqual(b["values"]["报表口径"], "单体")
        self.assertEqual(b["values"]["金额单位"], "千元")
        self.assertIn("F3", b["locations"]["经营活动现金流量净额"])

    def test_pdf_page_locations_and_no_prior_inference(self):
        src = """【PDF 第 2 页】
母公司资产负债表
编制单位：星舟演练制造有限公司 2024年6月30日 单位：万元
项目 行次 期末余额 年初余额
总资产 31 2,200.00 200
负债总计 51 500 60
货币资金 8 40
【PDF 第 3 页】
母公司利润表
2024年1-6月 单位：万元
项目 本年累计金额 本月金额
净利润 (9.60) 4
"""
        result = financial_import.extract(src)
        record, = result["records"]
        self.assertEqual(record["values"]["报表口径"], "单体")
        self.assertEqual(record["values"]["资产总额"], "2200.00")
        self.assertNotIn("货币资金", record["values"])
        self.assertEqual(record["values"]["净利润"], "-9.60")
        self.assertIn("PDF 第 2 页第 4 行", record["locations"]["资产总额"])
        self.assertIn("未对齐", str(result["warnings"]))
        self.assertIn("年初", str(result["warnings"]))

    def test_conflicting_amount_formula_and_period(self):
        text = xlsx(("合并资产负债表", [
            ["单位：万元"], ["项目", "2024年12月31日"],
            ["资产总计", 1000], ["总资产", 1001], ["资产总额", 1000],
            ["负债合计", "=B3-600"], ["股东权益合计", 600], ["应付帐款", "—"],
        ]))
        result = financial_import.extract(text)
        r, = result["records"]
        self.assertEqual(set(r["values"]) - set(intake.FIN[:4]), {"所有者权益"})
        self.assertIn("公式", str(result["warnings"]))
        self.assertIn("不一致", str(result["warnings"]))
        self.assertNotIn("期间起始日", r["values"])

    def test_companies_and_ambiguous_columns_not_merged(self):
        text = "【PDF 第 1 页】\n编制单位：星舟演练制造有限公司\n资产总计 31 50 100\n"
        self.assertFalse(financial_import.extract(text)["records"])
        result = financial_import.extract(text + "编制单位：另一家演练有限公司\n货币资金 0")
        self.assertEqual(result["records"], [])
        self.assertEqual(result["subject"], "")
        self.assertIn("多个编制主体", str(result["warnings"]))

    def test_different_units_and_scopes_stay_separate(self):
        text = xlsx(*[(name, [["金额单位", unit], ["项目", "2024年度"], ["净利润", amount]])
                      for name, unit, amount in [("母公司利润表", "元", 330),
                                                 ("合并利润表", "万元", 450),
                                                 ("合并利润表续", "元", 900)]])
        result = financial_import.extract(text)
        self.assertEqual(len(result["records"]), 3)
        self.assertIn("已分列", str(result["warnings"]))

    def test_different_period_starts_are_not_combined(self):
        t = """【PDF 第 1 页】
合并利润表
项目 2024年1-6月 2024年4月至2024年6月
净利润（万元） 320 150"""
        result = financial_import.extract(t)
        self.assertEqual([r["values"]["期间起始日"] for r in result["records"]],
                         ["2024-01-01", "2024-04-01"])
        self.assertIn("累计数", str(result["warnings"]))


if __name__ == "__main__":
    unittest.main()
