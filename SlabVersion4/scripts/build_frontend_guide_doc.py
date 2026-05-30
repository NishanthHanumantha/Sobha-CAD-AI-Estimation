"""Build a Word document explaining the web tool's frontend functionalities.

Run:  python scripts/build_frontend_guide_doc.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT_DOCX = ROOT / "docs" / "Slab_Estimator_Frontend_Guide.docx"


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

    doc.add_heading("Slab Concrete & Shuttering Estimator", level=0)
    sub = doc.add_paragraph("Web Tool - Frontend Functionality Guide")
    sub.runs[0].italic = True

    doc.add_paragraph(
        "The frontend is a 3-step wizard (cards labelled 1, 2, 3). The user uploads a "
        "DXF, reviews the assumptions the LLM proposes, confirms or corrects them, and "
        "downloads the Excel take-off. Geometry and quantities are always computed "
        "deterministically; the LLM only proposes text/naming and assumptions."
    )

    # STEP 1
    doc.add_heading("Step 1 - Upload drawing & options", level=1)
    doc.add_paragraph(
        "The user selects a .dxf, sets options, and clicks Analyze. The Analyze button "
        "stays disabled until a valid .dxf is chosen."
    )
    add_table(
        doc,
        ["Field", "What it asks", "What to respond"],
        [
            ["Drop zone", "The DXF file to estimate", "Drag a .dxf or click to browse."],
            ["Use DeepSeek LLM (checked)", "Whether the LLM should assist (tag fixes, thickness assumptions, manual-area guidance)", "Leave on for assumption proposals; turn off for a pure-geometry run."],
            ["Reconstruct panels from framing lines", "Whether to rebuild closed panels from open beam/framing lines", "Tick only when slabs are not closed outlines (few/no panels detected). Leave off for normal drawings."],
            ["Default thickness (mm)", "Fallback thickness when no note is found and the LLM cannot suggest one", "Default 150; change to your standard."],
            ["Snap tolerance (mm)", "Gap size to close when polygonizing framing lines", "Default 50; only relevant when reconstruct is on."],
            ["Title filter (optional)", "Restrict to floors whose title matches text", "e.g. SLAB WORKING DWG. Blank = all floors."],
            ["Frame layers override (optional)", "Explicit layer names to treat as framing lines", "Comma-separated, e.g. S-BEAM,S-FLOOR. Use when auto-detection misses layers."],
        ],
    )
    doc.add_paragraph(
        "Analyze uploads everything to /api/analyze, which runs a non-blocking "
        "preliminary pass and returns a preview plus a list of proposals."
    )

    # STEP 2
    doc.add_heading("Step 2 - Review & confirm", level=1)
    doc.add_paragraph(
        "The heart of the tool. It shows a preliminary estimate and three groups of "
        "questions. The user confirms/edits, then clicks Generate Excel."
    )
    doc.add_paragraph(
        "Top stats + per-floor preview: Floors, Slabs (bound), Concrete m3, Shuttering "
        "m2, plus an expandable per-floor table (thickness, tags, bound count, concrete, "
        "shuttering). Informational - nothing to answer."
    )

    doc.add_heading("1. Slab thickness assumptions", level=2)
    doc.add_paragraph(
        'Prompt: "For floor X, no thickness note was found; the LLM suggests N mm '
        '(confidence %)." Each item shows the rationale and a pre-filled mm input.',
        style="List Bullet",
    )
    doc.add_paragraph(
        "Respond: accept the value, or type the correct thickness. The field is "
        "pre-filled with the LLM value, so doing nothing accepts it. If none, the "
        'section reads "None - thicknesses came from drawing notes".',
        style="List Bullet",
    )

    doc.add_heading("2. Tag corrections (mistyped slab tags)", level=2)
    doc.add_paragraph(
        'Prompt: "Fix B1 -> S1?" Each shows a checkbox, confidence, and a pill: green '
        '"high confidence" (pre-checked) or amber "needs review" (unchecked).',
        style="List Bullet",
    )
    doc.add_paragraph(
        "Respond: leave checked to apply, uncheck to reject. Review the amber ones "
        "carefully.",
        style="List Bullet",
    )

    doc.add_heading("3. Floors with no slab tags - enter area", level=2)
    doc.add_paragraph(
        'Prompt: "Floor X has no tagged panels; detected N m2 in K outlines." Shows LLM '
        "guidance and a text box.",
        style="List Bullet",
    )
    doc.add_paragraph(
        "Respond: type a total area (e.g. 120) and/or panels LxB (e.g. 10x12, 8x6), or "
        "leave blank to keep the detected outline area.",
        style="List Bullet",
    )
    doc.add_paragraph(
        "Generate Excel sends only the confirmations to /api/finalize: thickness "
        "{floor: mm}, tag_corrections [FROM-tags accepted], manual_areas {floor: text}. "
        "The same engine re-runs deterministically and writes the workbook. Back returns "
        "to Step 1."
    )

    # STEP 3
    doc.add_heading("Step 3 - Result", level=1)
    for b in [
        "Final stats (Floors, Slabs bound, Concrete m3, Shuttering m2).",
        "Download Excel button -> the take-off file.",
        "Estimate another drawing resets everything for a fresh run.",
    ]:
        doc.add_paragraph(b, style="List Bullet")

    # DESIGN POINT
    doc.add_heading("The key design point", level=1)
    doc.add_paragraph(
        "A browser cannot pause on a console input() prompt, so the work is split into "
        "two passes over the SAME engine (run_dxf_only_report):"
    )
    add_table(
        doc,
        ["Pass", "Backend", "Behaviour"],
        [
            ["Analyze", "AutoResponder", "Never blocks; auto-applies high-confidence items and records every proposal so the UI can surface them."],
            ["Finalize", "DictResponder", "Built from the user's confirmations (edited thicknesses, accepted tag fixes, typed areas); writes the Excel."],
        ],
    )
    doc.add_paragraph(
        "So everything in Step 2 is the LLM proposing (text/naming/assumptions only); "
        "the user makes the final call, and geometry/quantities stay deterministic."
    )

    note = doc.add_paragraph()
    note.add_run("Note: ").bold = True
    note.add_run(
        "LLM assumptions only activate if DEEPSEEK_API_KEY is set in .env. Without it "
        "the tool still works fully but falls back to defaults (no thickness/tag "
        "proposals)."
    )

    doc.save(str(OUT_DOCX))
    print(f"Saved: {OUT_DOCX}")


if __name__ == "__main__":
    main()
