"""Read a local evidence PDF by physical page. Nothing is sent to a service."""
import argparse
import re
from pathlib import Path

def main():
    import pypdfium2 as pdfium
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("directory",type=Path)
    p.add_argument("--images",default="auto",help="auto、all 或需另存图片的页码，如 1,2,8")
    a=p.parse_args()
    wanted=set()
    if a.images not in ("auto","all"):
        wanted={int(x) for x in a.images.split(",")}
    with pdfium.PdfDocument(a.source) as pdf:
        if any(n<1 or n>len(pdf) for n in wanted):
            p.error("页码超出文档范围。")
        dest=a.directory
        dest.mkdir(mode=0o700,parents=True,exist_ok=False)
        overview=[]
        for idx in range(len(pdf)):
            page=pdf[idx]
            textpage=page.get_textpage()
            body=textpage.get_text_bounded().replace("\r\n","\n")
            textpage.close()
            n=idx+1
            label=f"p{n:04d}"
            (dest/(label+".txt")).write_text(body,encoding="utf-8")
            stripped=re.sub(r"\s+","",body)
            phrases=["报告时间","报告日期","信息概要","授信","未结清","已结清","逾期","还款责任","担保","异议","余额","资产负债表","利润表","现金流量表"]
            tags=[key for key in phrases if key in stripped]
            poor=len(stripped)<60 or "�" in stripped or not re.search(r"[一-鿿]",stripped)
            render=poor or n in wanted or a.images=="all"
            if render:
                bitmap=page.render(scale=min(2.5,3800/max(page.get_size())))
                bitmap.to_pil().save(dest/(label+".png"))
                bitmap.close()
            overview.append(f"{n}\t{len(stripped)}\t{'需看图' if poor else '复核原页'}\t{'、'.join(tags)}")
            page.close()
        (dest/"页码索引.tsv").write_text("PDF页\t非空字符\t检查\t关键词\n"+"\n".join(overview)+"\n",encoding="utf-8")
        print(f"共 {len(pdf)} 页，已保留页码。空白或乱码页需辨读图像，关键词仅供定位。")
if __name__=="__main__":
    main()
