"""
Build Work Progress Report.docx aligned with docs/CAD_AI_SteelEstimator_Progress_Report.docx structure.
Requires: python-docx
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT
from docx.shared import Pt

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DOC = ROOT / "Work Progress Report.docx"


def _set_title_font(run, size_pt: float = 22, bold: bool = True):
    font = run.font
    font.size = Pt(size_pt)
    font.bold = bold


def build_work_progress_docx() -> Path:
    dt_line = datetime.now().strftime("%d %B %Y")

    doc = Document()

    tp = doc.add_paragraph(style="Title")
    tr = tp.add_run("AI Concrete Slab Estimator (CAD → Excel)")
    _set_title_font(tr)

    doc.add_paragraph("Progress Report — Session Summary")

    pf = Path(__file__).resolve().parents[1]
    doc.add_paragraph(f"Date: {dt_line}")
    doc.add_paragraph(f"Project folder: {pf}")

    doc.add_paragraph(style="Heading 1").add_run(
        "1. Purpose of This Project"
    )
    doc.add_paragraph(
        "Build an AI-assisted tool that reads Sobha Sewri slab framing CAD (DXF), "
        "measures slab geometry per floor section, and fills the official slab working "
        "sheet template with concrete and shuttering quantities — with documented agent, "
        "model, and confidence metadata for reviewers."
    )

    doc.add_paragraph(style="Heading 1").add_run(
        "2. Main Design Decision (What & Why)"
    )
    doc.add_paragraph(
        "The reference Excel workbook defines layout, sections, tags, thickness, and "
        "RECT vs AREA rules. The DXF supplies plan geometry. Hybrid binding uses workbook "
        "dimensions to disambiguate tags that sit far from slab polylines on this project DXF."
    )

    bullets_2 = [
        "Reference workbook first: RECT (L×B×T) and AREA (Area×T) patterns must be validated before trusting CAD totals.",
        "Template output: Copy Slab - Working Sheet.xlsx, strip broken external links, patch only columns F–J — preserves project name, activity, and summary blocks.",
        "ezdxf for DXF: TEXT/MTEXT tags and closed polylines; viewport titles isolate each floor in one multi-level file.",
        "Excel integrity: ZIP-level edits remove external links and orphan shared-formula records so SLAB_WS_Output_1.xlsx opens without Excel repair.",
    ]
    for b in bullets_2:
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(b)

    doc.add_paragraph(style="Heading 1").add_run("3. Pipeline (Production)")
    doc.add_paragraph(
        "Reference workbook → section index + slab rows → copy template → sanitize xlsx → "
        "DXF viewport + tag bind (hybrid) → measure L/B or area → compute qty → patch F–J → "
        "output/SLAB_WS_Output_1.xlsx + template_fill_summary.json"
    )

    doc.add_paragraph(style="Heading 1").add_run(
        "4. What Was Completed"
    )
    bullets_4 = [
        "Phase 1: Decoded B2 tower workbook pattern (37 slabs; RECT vs AREA; thickness 0.2 m / 0.275 m).",
        "Phase 2: Basement 02 viewport in DXF; bound S-tags to CHANGES-layer polygons (src/slab_dxf/).",
        "Phase 3: CAD measurement + reconciliation Excel; 26/37 length and 24/37 concrete matches (B2 tower, early hybrid).",
        "Phase 4: All 25 workbook sections; hybrid template fill to output/SLAB_WS_Output_1.xlsx; B2 tower 95.5% avg confidence; Excel opens clean (no repair dialog).",
        "CLI: python src/run_b2_slab_estimation.py --all-sections --hybrid --write-into-template",
        "Docs: Project Specifications_1.md/.xlsx, Work Progress Report.xlsx/.docx (this file).",
    ]
    for b in bullets_4:
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(b)

    doc.add_paragraph(style="Heading 1").add_run("5. Data Sources in Output Sheet")
    table2 = doc.add_table(rows=1, cols=2)
    table2.rows[0].cells[0].text = "Sheet area"
    table2.rows[0].cells[1].text = "Source"
    data_sources = [
        ("Rows 1–2: Project name, Activity, Slab thickness parameters", "Reference workbook only"),
        ("Rows 4–25: Floor summary tables (tower/podium totals)", "Reference workbook only"),
        ("Columns A–E: Floor, Block, S.No, Tag, Nos", "Reference workbook (unchanged by pipeline)"),
        ("Columns F–J: Length, Breadth, Thickness, Concrete, Shuttering", "DXF geometry + workbook thickness/formula rules"),
    ]
    for a, b in data_sources:
        row_cells = table2.add_row().cells
        row_cells[0].text = a
        row_cells[1].text = b

    doc.add_paragraph(style="Heading 1").add_run("6. Key Output Files")
    table = doc.add_table(rows=1, cols=2)
    hdr = table.rows[0].cells
    hdr[0].text = "File"
    hdr[1].text = "Description"

    outputs = [
        (
            r"output\SLAB_WS_Output_1.xlsx",
            "Primary deliverable — reference template with CAD quantities in F–J (all sections).",
        ),
        (
            r"output\template_fill_summary.json",
            "Per-section confidence and match statistics.",
        ),
        (
            r"data reference\Slab\Slab - Working Sheet.xlsx",
            "Reference layout, headers, section list, thickness and formula pattern.",
        ),
        (
            r"data reference\Slab\INIZIO ALL LVLS TYPICAL FLOOR FRAMING PLAN 10-04-2026 - Working for Slab.dxf",
            "Multi-level slab framing CAD source.",
        ),
        (
            r"Project Specifications_1.md",
            "Living project specification.",
        ),
        (
            r"Project Specifications_1.xlsx",
            "Key-value spec snapshot.",
        ),
        (
            r"Work Progress Report.xlsx",
            "Phase log (tabular).",
        ),
        (
            r"src\run_b2_slab_estimation.py",
            "CLI: template fill, hybrid/CAD-only, all sections.",
        ),
        (
            r"src\slab_dxf\xlsx_clean.py",
            "Template copy, external-link removal, shared-formula repair, F–J cell patch.",
        ),
    ]

    for path_desc, descr in outputs:
        row_cells = table.add_row().cells
        row_cells[0].text = path_desc.replace("\\", "/")
        row_cells[1].text = descr

    doc.add_paragraph(style="Heading 1").add_run(
        "7. Main Libraries Used"
    )
    libs = [
        ("openpyxl", "Read reference workbook structure; legacy exports."),
        ("ezdxf", "DXF layers, TEXT/MTEXT tags, polylines."),
        ("python-docx", "This progress report."),
    ]
    for lib, txt in libs:
        p = doc.add_paragraph()
        p.add_run(f"{lib} — ").bold = True
        p.add_run(txt)

    doc.add_paragraph(style="Heading 1").add_run(
        "8. User Interface"
    )
    doc.add_paragraph(
        "CLI only. Future: batch upload UI similar to steel estimator once DXF conventions are stable."
    )

    doc.add_paragraph(style="Heading 1").add_run(
        "9. How to Continue Next Session"
    )
    steps = [
        "Open project folder in Cursor.",
        "Regenerate template: python src/run_b2_slab_estimation.py --all-sections --hybrid --write-into-template",
        "Refresh docs only: python src/update_project_tracking.py --docs-only",
        "Review output/template_fill_summary.json for low-confidence sections.",
        "Next (optional): DXF-driven header fields; pure CAD-only mode; engineer sign-off workflow.",
    ]
    for s in steps:
        p = doc.add_paragraph(style="List Number")
        p.add_run(s)

    doc.add_paragraph(style="Heading 1").add_run(
        "10. Known Limitations"
    )
    lims = [
        "Header and summary blocks are not extracted from DXF — they remain from the reference workbook.",
        "Per-slab thickness (column H) follows the reference row, not DXF thickness notes.",
        "Some floors (e.g. stilt, terrace) have lower match rates than B2 (~78–85%).",
        "Hybrid binding uses workbook dimensions for disambiguation — not 100% geometry-only CAD.",
        "Quantities require licensed structural engineer review before commercial use.",
    ]
    for b in lims:
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(b)

    doc.add_paragraph(style="Heading 1").add_run(
        "11. Saving Your Work"
    )
    doc.add_paragraph(
        "All source data, specs, scripts, and reports live under:"
    )
    doc.add_paragraph(str(pf))

    footer = doc.add_paragraph("— End of report —")
    footer.alignment = WD_PARAGRAPH_ALIGNMENT.CENTER

    OUTPUT_DOC.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.save(OUTPUT_DOC)
        return OUTPUT_DOC
    except PermissionError:
        alt = OUTPUT_DOC.with_name("Work Progress Report (generated).docx")
        doc.save(alt)
        return alt
