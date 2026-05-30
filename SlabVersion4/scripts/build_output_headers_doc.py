"""Build a Word document explaining the estimate workbook's column headers.

Run:  python scripts/build_output_headers_doc.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
OUT_DOCX = ROOT / "docs" / "Slab_Estimate_Output_Headers.docx"


def add_table(doc, headers, rows):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = h
        for p in hdr[i].paragraphs:
            for r in p.runs:
                r.bold = True
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = val
    doc.add_paragraph()


def main() -> None:
    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    doc.add_heading("Slab Estimate Workbook - Output Headers", level=0)
    doc.add_paragraph(
        "Reference for the columns in the estimate workbook "
        "(e.g. Slab-04_Test_estimate.xlsx). Geometry and quantities are computed "
        "deterministically from the DXF; the LLM only proposes text/naming and "
        "assumptions."
    )

    doc.add_heading("Per-floor sheet (e.g. \"Bottom Level\")", level=1)
    add_table(
        doc,
        ["Header", "What it is / how it is computed"],
        [
            ["Tag", "The slab label read from the drawing (S1, S2, ...)."],
            ["Bind Method", "How the tag was matched to a polygon: point_inside (tag sits inside the outline - best), nearest_large, plan_mapped, etc."],
            ["Formula", "RECT if the outline nearly fills its bounding box (>= 95%), else AREA for irregular shapes. Decides which area calc is used."],
            ["Length/Area (m)", "If RECT: the longer side (m). If AREA: the true plan area (m2) from the shoelace formula over the polygon vertices."],
            ["Breadth (m)", "RECT only: the shorter side (m). Blank for AREA."],
            ["Thickness (m)", "Slab depth - from a drawing note near the floor title, else an LLM assumption, else the default."],
            ["Concrete (m3)", "Volume = plan area x thickness. RECT: L x B x t. AREA: true area x t."],
            ["Shuttering (m2)", "Soffit / formwork area = the slab's plan area. RECT: L x B. AREA: true area."],
            ["Poly Layer", "CAD layer the bound polygon sits on (e.g. Wall) - a traceability / sanity check."],
            ["Poly Area CAD (m2)", "The exact polygon area, independent of the formula - cross-check vs Length/Area."],
            ["Tag X / Tag Y", "The tag's drawing coordinates (mm) - locates the slab in the DXF."],
            ["TOTAL row", "Sum of Concrete and Shuttering for that floor."],
        ],
    )

    doc.add_heading("Summary sheet", level=1)
    add_table(
        doc,
        ["Header", "Meaning"],
        [
            ["Floor", "Floor / plan title from the drawing."],
            ["Thickness (m)", "Thickness applied to that floor."],
            ["Slabs", "Number of slab rows in the floor's table."],
            ["Tags Detected", "Count of slab tags found on the plan."],
            ["Bound Inside", "How many tags landed strictly inside a polygon (the high-confidence bindings)."],
            ["Estimation", "'by tag' (tags drove it) or 'untagged outlines' (no tags; auto-detected from shapes)."],
            ["Concrete (m3) / Shuttering (m2)", "Floor totals, with the grand TOTAL at the bottom."],
        ],
    )

    doc.add_heading("Core calculation", level=1)
    p = doc.add_paragraph()
    p.add_run("Each slab's quantity = plan area x thickness").bold = True
    p.add_run(
        " for concrete, and plan area for shuttering - where plan area is L x B "
        "only for true rectangles and the exact polygon area otherwise. All "
        "displayed values are rounded to 2 decimals; full precision is retained "
        "in the diagnostics JSON."
    )

    doc.save(str(OUT_DOCX))
    print(f"Saved: {OUT_DOCX}")


if __name__ == "__main__":
    main()
