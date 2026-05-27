"""Audit xlsx package for Excel repair issues."""
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


def audit(label: str, p: Path) -> None:
    print("===", label, p)
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        print("parts", len(names))
        ct = z.read("[Content_Types].xml").decode()
        overrides = re.findall(r'PartName="(/xl/[^"]+)"', ct)
        print("Content_Types overrides:", overrides)
        print("externalLink in CT", "externalLink" in ct)
        print("calcChain in CT", "calcChain" in ct)
        wb = z.read("xl/workbook.xml").decode()
        print("externalReferences", "externalReferences" in wb)
        print("definedNames", "definedNames" in wb)
        print("external definedName count", len(re.findall(r"definedName[^>]*>[^<]*\\[\\d+\\]", wb)))
        rels = z.read("xl/_rels/workbook.xml.rels").decode()
        print("externalLink in rels", "externalLink" in rels)
        print("calcChain in rels", "calcChain" in rels)
        try:
            ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            print("sheet XML parse OK")
        except ET.ParseError as e:
            print("sheet XML FAIL", e)
    print()


if __name__ == "__main__":
    p = Path("output/_test_clean2.xlsx")
    from slab_dxf.xlsx_clean import copy_workbook_preserve_template

    copy_workbook_preserve_template(
        Path("data reference/Slab/Slab - Working Sheet.xlsx"), p
    )
    audit("CLEAN", p)
    audit("OUT", Path("output/SLAB_WS_Output_1.xlsx"))
