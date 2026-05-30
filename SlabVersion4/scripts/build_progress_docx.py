"""
Generate Work_Progress_Report.docx from the project progress content.

Run:  python scripts/build_progress_docx.py
Output: Work_Progress_Report.docx (project root of SlabVersion3)
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Work_Progress_Report.docx"

CODE_BG = RGBColor(0x2B, 0x2B, 0x2B)


def add_code_block(doc: Document, code: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(12)
    run = p.add_run(code.strip("\n"))
    run.font.name = "Consolas"
    run.font.size = Pt(9)


def add_table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = h
        for par in hdr[i].paragraphs:
            for r in par.runs:
                r.font.bold = True
                r.font.size = Pt(9)
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = str(val)
            for par in cells[i].paragraphs:
                for r in par.runs:
                    r.font.size = Pt(9)
    doc.add_paragraph()


def main() -> None:
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    title = doc.add_heading("Slab CAD Estimation — Work Progress Report", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    sub = doc.add_paragraph("Last updated: 29 May 2026")
    sub.runs[0].italic = True

    # 1. Overview
    doc.add_heading("1. What the model does (overview)", level=1)
    doc.add_paragraph(
        "The system reads a structural slab framing DXF drawing and automatically "
        "produces the estimator quantities (slab length, breadth, thickness, concrete "
        "volume, and shuttering area) that an engineer would otherwise measure and type "
        "into an Excel \u201cworking sheet\u201d by hand."
    )
    p = doc.add_paragraph()
    p.add_run("Important framing: ").bold = True
    p.add_run(
        "this is not a trained / statistical machine-learning model. It is a "
        "deterministic CAD-geometry pipeline \u2014 a sequence of rule-based steps that "
        "parse the drawing\u2019s vector geometry and compute quantities directly. A Large "
        "Language Model (Google Gemini) is used in one optional, narrow step (mapping "
        "workbook sections to drawing titles), not for the measurement itself. Details "
        "in Section 6."
    )
    add_table(
        doc,
        ["Input", "Output"],
        [
            ["Slab framing plan DXF (e.g. Slab-02.dxf)", "Filled estimator workbook + diagnostics JSON"],
            ["(Optional) estimator workbook template defining slab tag rows",
             "Per-slab L \u00d7 B \u00d7 thickness, concrete (m\u00b3), shuttering (m\u00b2)"],
        ],
    )

    # 2. Accuracy
    doc.add_heading("2. Approximate accuracy (current)", level=1)
    doc.add_paragraph(
        "Measured on the reference project Slab-02, comparing the model output against "
        "the manually prepared estimator workbook, across 227 paired slab rows."
    )
    add_table(
        doc,
        ["Column", "Quantity", "MAPE (mean % error)", "MAE (avg abs error)", "Read"],
        [
            ["H", "Thickness", "10.9 %", "0.012 m", "Best \u2014 read from DXF notes"],
            ["G", "Breadth", "29.8 %", "0.67 m", "Moderate"],
            ["F", "Length", "41.7 %", "2.37 m", "Weak"],
            ["J", "Shuttering (L\u00d7B)", "48.8 %", "4.37 m\u00b2", "Weak (compounds L,B)"],
            ["I", "Concrete (L\u00d7B\u00d7t)", "57.3 %", "0.75 m\u00b3", "Weakest (compounds all)"],
        ],
    )
    doc.add_paragraph("Supporting binding statistics (Ground Floor section, 48 rows):")
    for b in [
        "~25\u201328 of 48 rows are bound to real CAD geometry; the rest fall back to template values.",
        "Length within \u00b115 % of expected for ~30 of 48 Ground Floor slabs.",
        "Thickness is reliable because most floors carry a single \u201cALL SLABS ARE ###mm THK\u201d note.",
    ]:
        doc.add_paragraph(b, style="List Bullet")
    p = doc.add_paragraph()
    p.add_run("Headline: ").bold = True
    p.add_run(
        "thickness is essentially solved; breadth is usable; length is the main error "
        "driver, and because concrete and shuttering are products of length \u00d7 breadth "
        "(\u00d7 thickness), the error compounds into them. So the practical accuracy today "
        "is \u201cgood for thickness, rough for volumes.\u201d"
    )
    note = doc.add_paragraph()
    note.add_run(
        "Note: these numbers are for the messy reference drawing (Slab-02), which mixes a "
        "tag schedule and a framing plan in the same file. A cleaner drawing is expected "
        "to score better; that is exactly what the new DXF-only test mode (Section 8) is for."
    ).italic = True

    # 3. Steps
    doc.add_heading("3. Main steps implemented (pipeline)", level=1)
    steps = [
        "Read DXF \u2014 parse the drawing with ezdxf into text labels and closed polylines.",
        "Floor viewport detection \u2014 locate each floor\u2019s framing-plan title and build a "
        "bounding region around its slab tags (viewport.py, floor_partition.py).",
        "Tag extraction \u2014 collect every slab mark S1, S2, \u2026 inside each floor region (binder.py).",
        "Slab outline extraction \u2014 collect closed polylines / hatches that represent slab "
        "boundaries; filter out beams, columns and label boxes (geometry.py: is_viable_slab_polygon).",
        "Tag \u2192 outline binding \u2014 associate each slab tag with the correct slab polygon using "
        "grid match, plan mapping, leader/line anchors, and containment/nearest fallback.",
        "Dimensioning \u2014 compute true edge-based length and breadth (oriented rectangle, not "
        "axis-aligned box) (geometry.py: oriented_rectangle_dims).",
        "Thickness resolution \u2014 read \u201cALL SLABS ARE ###mm THK\u201d notes near each floor title (dxf_notes.py).",
        "Quantity calculation \u2014 concrete = L \u00d7 B \u00d7 t (or area \u00d7 t); shuttering = L \u00d7 B (or area) (measure.py).",
        "Write-back & calibration \u2014 fill the estimator workbook layout and compute MAPE/MAE per column.",
    ]
    for i, s in enumerate(steps, 1):
        doc.add_paragraph(s, style="List Number")

    # 4. Working well
    doc.add_heading("4. What is working well", level=1)
    for b in [
        "Thickness extraction \u2014 single biggest win; ~11 % error, near-exact where a floor note exists.",
        "Floor/viewport detection \u2014 correctly isolates each floor plan and de-duplicates repeated title blocks.",
        "Oriented L \u00d7 B geometry \u2014 measuring true polygon edges removed a large systematic length error.",
        "Viable-slab filtering \u2014 rejects thin beam strips and tiny label boxes that produced absurd dimensions.",
        "Grid + plan-position mapping \u2014 recovers tag\u2192slab links even when the tag sits in a schedule table.",
        "Robust workbook write-back \u2014 preserves the estimator template and only updates computed cells.",
    ]:
        doc.add_paragraph(b, style="List Bullet")

    # 5. Errors
    doc.add_heading("5. Where we still get errors", level=1)
    add_table(
        doc,
        ["Problem", "Cause", "Effect"],
        [
            ["Too few plan outlines", "~10\u201315 viable slab polygons per floor vs 33\u201366 workbook rows",
             "Many rows can\u2019t bind to real geometry; keep template defaults"],
            ["Schedule vs plan split", "Tags in a schedule table while slabs are on the plan",
             "Binding must \u201cteleport\u201d tags across the sheet; some land on the wrong slab"],
            ["Leaders don\u2019t reach the plan", "Few leader entities, sitting near the schedule",
             "Leader-based anchoring contributes ~0 links on this file"],
            ["Duplicate tag marks", "The same S# appears multiple times",
             "Instance-to-row pairing can mismatch when counts differ"],
            ["Error compounding", "Concrete and shuttering are products of L \u00d7 B (\u00d7 t)",
             "A 20 % length error becomes a larger volume error"],
        ],
    )

    # 6. AI agent & LLM
    doc.add_heading("6. AI agent, model, and LLM usage", level=1)
    doc.add_heading("Development assistant (AI agent)", level=2)
    for b in [
        "Built inside Cursor IDE using its agentic coding assistant, which produced and iterated "
        "the Python pipeline, ran calibration, and tuned the binding logic.",
        "The assistant is a development tool \u2014 it is not part of the runtime that processes drawings.",
    ]:
        doc.add_paragraph(b, style="List Bullet")
    doc.add_heading("Runtime \u201cintelligence\u201d", level=2)
    for b in [
        "ezdxf \u2014 CAD/DXF geometry parsing (the core engine).",
        "openpyxl \u2014 Excel reading/writing.",
        "Rule-based algorithms \u2014 all measurement and tag-binding logic is deterministic Python "
        "(no neural network, no training data).",
    ]:
        doc.add_paragraph(b, style="List Bullet")
    doc.add_heading("The LLM (Google Gemini)", level=2)
    for label, text in [
        ("Model: ", "gemini-2.5-flash (configurable via --gemini-model)."),
        ("Where: ", "a single optional step \u2014 section-to-title mapping (llm_mapper.py, enabled with --auto-map-llm)."),
        ("Purpose: ", "given the workbook\u2019s section names and the DXF title texts, the LLM returns which "
         "DXF title tokens locate each section\u2019s framing plan, helping the pipeline generalise to new "
         "projects without hand-coding every title."),
        ("Safety / fallback: ", "LLM output is validated against actual DXF titles; family rules prevent "
         "semantic mis-maps; a fully deterministic fallback runs if no API key is set or the call fails. "
         "Temperature is 0.1 and the response is forced to JSON."),
        ("What the LLM does NOT do: ", "it never measures geometry, never computes quantities, and never "
         "sees the slab polygons \u2014 it only suggests text-token mappings."),
    ]:
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(label).bold = True
        p.add_run(text)

    # 7. Version history
    doc.add_heading("7. Version history", level=1)
    add_table(
        doc,
        ["Version", "Status", "Notes"],
        [
            ["SlabVersion1", "Archived", "Early snapshot"],
            ["SlabVersion2", "Baseline (frozen)", "Grid match, leaders, HATCH, oriented dimensions"],
            ["SlabVersion3", "Active (today)", "Copy of V2 + configurable input DXF + new DXF-only auto-discovery mode"],
        ],
    )
    doc.add_paragraph("Accuracy evolution on Slab-02 (concrete column, MAPE):")
    add_table(
        doc,
        ["Stage", "Concrete MAPE"],
        [
            ["Baseline (unique-tag bind)", "~28 %"],
            ["Unfiltered fallback layers (regressed)", "~78 %"],
            ["Plan bind + oriented dims + viable filter", "~57 % (with far fewer false binds)"],
        ],
    )
    note2 = doc.add_paragraph()
    note2.add_run(
        "The MAPE rose from the naive 28 % because the baseline \u201clooked\u201d accurate by copying "
        "template values for unbound rows. The current pipeline only reports a dimension when it "
        "genuinely binds CAD geometry, so the percentage reflects real CAD-derived rows."
    ).italic = True

    # 8. Next steps
    doc.add_heading("8. Next steps for improvement", level=1)
    doc.add_heading("Short term (binding & geometry)", level=2)
    for b in [
        "DIMENSION / MULTILEADER parsing \u2014 read dimension strings near tags to recover L \u00d7 B "
        "when no clean slab polygon exists.",
        "Global grid matching \u2014 sort all tags together to fix duplicate-tag pairing on dense floors.",
        "More geometry sources \u2014 leader-to-polyline graph walking; treat connected line chains as boundaries.",
        "Per-project tuning of distance thresholds (grid match radius, plan-map distance).",
    ]:
        doc.add_paragraph(b, style="List Bullet")
    doc.add_heading("Medium term (generalisation)", level=2)
    for b in [
        "Validate on a new, cleaner project drawing using the new --dxf-only mode (already implemented in SlabVersion3).",
        "Project config files \u2014 capture per-project layer names, thickness defaults, and title tokens.",
        "Confidence scoring per slab \u2014 flag low-confidence binds for human review instead of silent fallback.",
    ]:
        doc.add_paragraph(b, style="List Bullet")
    doc.add_heading("Longer term", level=2)
    for b in [
        "Calibration harness for multiple reference drawings to track accuracy across projects.",
        "Optionally expand LLM use to layer-name disambiguation (still validated against geometry).",
    ]:
        doc.add_paragraph(b, style="List Bullet")

    # 9. How to run
    doc.add_heading("9. How to run", level=1)
    doc.add_paragraph("A. Fill an estimator template and calibrate (reference project):")
    add_code_block(
        doc,
        "cd SlabVersion3\n"
        "$env:PYTHONPATH=\"src\"\n"
        "python src/run_b2_slab_estimation.py `\n"
        "  --write-into-expected-template `\n"
        "  --output Output2\\SLAB2_enhanced.xlsx `\n"
        "  --calibrate-against \"Expected Output for Comparision\\Slab-02.xlsx\" `\n"
        "  --calibration-report Output2\\slab2_enhanced_report.json",
    )
    doc.add_paragraph("B. Test a brand-new drawing with no workbook (DXF-only auto-discovery):")
    add_code_block(
        doc,
        "cd SlabVersion3\n"
        "$env:PYTHONPATH=\"src\"\n"
        "python src/run_b2_slab_estimation.py `\n"
        "  --dxf \"data reference\\Slab\\<YourNewDrawing>.dxf\" `\n"
        "  --dxf-only",
    )
    doc.add_paragraph(
        "Output: Output2\\<YourNewDrawing>_dxf_only.xlsx (per-slab Slabs sheet + Floors "
        "summary) and a _diagnostics.json next to it."
    )
    doc.add_paragraph(
        "C. (Optional) LLM-assisted section mapping \u2014 set GEMINI_API_KEY, then add "
        "--auto-map-llm to a workbook-based run."
    )

    doc.save(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
