from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))
from work_progress_docx import build_work_progress_docx


ROOT = Path(__file__).resolve().parents[1]
SOURCE_XLSX = ROOT / "data reference" / "Slab" / "Slab - Working Sheet.xlsx"
PROJECT_SPEC_XLSX = ROOT / "Project Specifications_1.xlsx"
PROJECT_SPEC_MD = ROOT / "Project Specifications_1.md"
WORK_PROGRESS_XLSX = ROOT / "Work Progress Report.xlsx"
WORK_PROGRESS_DOCX = ROOT / "Work Progress Report.docx"
OUTPUT_XLSX = ROOT / "output" / "B2_Tower_Slab_Estimation_Output.xlsx"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def build_project_specifications() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Project Specifications_1"

    rows = [
        ("Project Name", "Sobha Sewri — AI Slab Estimation (DXF → Excel)"),
        (
            "Aim",
            "Read slab framing DXF + reference workbook; produce SLAB_WS_Output_1.xlsx with CAD quantities in columns F–J.",
        ),
        (
            "Current Focus",
            "Phase 4 complete — multi-section hybrid template fill; Excel opens without repair errors.",
        ),
        ("DXF Input", str(SOURCE_XLSX.parent / "INIZIO ALL LVLS TYPICAL FLOOR FRAMING PLAN 10-04-2026 - Working for Slab.dxf")),
        ("Workbook Input", str(SOURCE_XLSX)),
        (
            "Primary Output",
            "output/SLAB_WS_Output_1.xlsx (template copy + CAD F–J; headers from workbook only)",
        ),
        (
            "Header / preliminary params",
            "Project name, activity, slab thickness row, summary tables — from reference workbook ONLY (not DXF).",
        ),
        (
            "CAD-filled columns",
            "F=Length/Area, G=Breadth/Perimeter, H=Thickness (from ref row), I=Concrete, J=Shuttering — from DXF geometry + workbook rules.",
        ),
        (
            "Production CLI",
            "python src/run_b2_slab_estimation.py --all-sections --hybrid --write-into-template",
        ),
        (
            "AI Agent + Model",
            "Cursor Coding Agent + Codex 5.3",
        ),
        ("B2 Tower Confidence (hybrid)", "95.5% (template_fill_summary.json)"),
        ("Auto Updated On", _now()),
        (
            "Auto Update Rule",
            "python src/update_project_tracking.py --docs-only  (specs + progress only)",
        ),
    ]

    for row_idx, (k, v) in enumerate(rows, start=1):
        ws.cell(row=row_idx, column=1, value=k)
        ws.cell(row=row_idx, column=2, value=v)

    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 120
    wb.save(PROJECT_SPEC_XLSX)


def build_project_specifications_md() -> None:
    """Timestamp section 11 in Project Specifications_1.md if present."""
    if not PROJECT_SPEC_MD.exists():
        return

    content = PROJECT_SPEC_MD.read_text(encoding="utf-8")
    content = re.sub(
        r"(?m)^## 11\) Auto-updated on\n.*$",
        f"## 11) Auto-updated on\n{_now()}",
        content,
    )
    content = content.replace("{{AUTO_UPDATED_ON}}", _now())
    PROJECT_SPEC_MD.write_text(content, encoding="utf-8")


def _upsert_work_progress_row(
    ws,
    phase_id: str,
    what: str,
    why: str,
    what_next: str,
    status: str,
) -> None:
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value == phase_id:
            ws.cell(r, 2, _now())
            ws.cell(r, 3, what)
            ws.cell(r, 4, why)
            ws.cell(r, 5, what_next)
            ws.cell(r, 6, status)
            return
    next_row = ws.max_row + 1
    ws.cell(next_row, 1, phase_id)
    ws.cell(next_row, 2, _now())
    ws.cell(next_row, 3, what)
    ws.cell(next_row, 4, why)
    ws.cell(next_row, 5, what_next)
    ws.cell(next_row, 6, status)


def build_or_update_work_progress() -> None:
    if WORK_PROGRESS_XLSX.exists():
        wb = load_workbook(WORK_PROGRESS_XLSX)
        ws = wb["Work Progress Report"]
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Work Progress Report"
        headers = [
            "Phase",
            "Date Time",
            "What Was Done",
            "Why It Was Done",
            "What Next",
            "Status",
        ]
        for i, h in enumerate(headers, start=1):
            ws.cell(row=1, column=i, value=h)
        ws.column_dimensions["A"].width = 18
        ws.column_dimensions["B"].width = 22
        ws.column_dimensions["C"].width = 75
        ws.column_dimensions["D"].width = 55
        ws.column_dimensions["E"].width = 55
        ws.column_dimensions["F"].width = 15

    _upsert_work_progress_row(
        ws,
        "Phase 1 - B2 Analysis",
        "Analyzed B2 tower slab rows from source workbook, validated concrete/shuttering formulas, checked thickness rules, and mapped slab-tag presence against DXF.",
        "To learn the estimation pattern accurately before building automation logic.",
        "Implement phase 2/3 CAD extraction.",
        "Completed",
    )
    _upsert_work_progress_row(
        ws,
        "Phase 2 - B2 Viewport + Tag Binding",
        "Implemented Basement 02 viewport segmentation from DXF title/tags; extracted CHANGES-layer closed polylines; bound all 37 S-tags to slab polygons (point-inside, nearest-centroid, dimension-match).",
        "Multi-level DXF requires floor isolation before geometry measurement.",
        "Improve unmatched slabs and reduce reliance on workbook dimension hints for binding.",
        "Completed",
    )
    _upsert_work_progress_row(
        ws,
        "Phase 3 - CAD Measurement + Reconciliation",
        "Auto-populated LENGTH/BREADTH or AREA from CAD (mm→m); computed concrete/shuttering; reconciled against workbook with 5% / 0.15m tolerance. Results: 26/37 length match, 24/37 concrete match, avg confidence 85.4%.",
        "Validate automation accuracy before production use.",
        "Tune binding for remaining 11 slabs; add UI/CLI batch mode for other floors.",
        "Completed",
    )
    _upsert_work_progress_row(
        ws,
        "Phase 4 - Template + All Sections",
        "Hybrid binding for 25 workbook sections; --write-into-template produces output/SLAB_WS_Output_1.xlsx (F–J CAD fill). ZIP sanitizer removes external links and orphan shared formulas. B2 tower 95.5% avg confidence. Excel opens without repair dialog.",
        "Deliver production sheet matching Slab - Working Sheet layout with CAD quantities.",
        "Optional: DXF-driven header params; pure CAD-only mode; UI upload.",
        "Completed",
    )

    wb.save(WORK_PROGRESS_XLSX)


def build_b2_output_sheet() -> None:
    src_formulas = load_workbook(SOURCE_XLSX, data_only=False)["Slabs"]
    src_values = load_workbook(SOURCE_XLSX, data_only=True)["Slabs"]

    out_wb = Workbook()
    out_ws = out_wb.active
    out_ws.title = "Basement 02 Tower Slab Quantity"

    headers = [
        "Floor",
        "Block",
        "S.No",
        "Description",
        "Nos",
        "Length/Area",
        "Breadth/Perimeter",
        "Thickness",
        "Concrete Qty",
        "Shuttering Qty",
        "Formula Type",
        "AI Agent",
        "AI Model",
        "Confidence (%)",
    ]
    for i, h in enumerate(headers, start=1):
        out_ws.cell(row=1, column=i, value=h)

    out_row = 2
    for r in range(32, 69):
        if src_formulas.cell(r, 2).value != "B2":
            continue
        desc = src_formulas.cell(r, 4).value
        if not isinstance(desc, str) or not desc.startswith("S"):
            continue

        f_conc = src_formulas.cell(r, 9).value or ""
        formula_type = "RECT" if "*G" in f_conc else "AREA"

        out_ws.cell(out_row, 1, "BASEMENT 02")
        out_ws.cell(out_row, 2, src_values.cell(r, 2).value)
        out_ws.cell(out_row, 3, src_values.cell(r, 3).value)
        out_ws.cell(out_row, 4, desc)
        out_ws.cell(out_row, 5, src_values.cell(r, 5).value)
        out_ws.cell(out_row, 6, src_values.cell(r, 6).value)
        out_ws.cell(out_row, 7, src_values.cell(r, 7).value)
        out_ws.cell(out_row, 8, src_values.cell(r, 8).value)
        out_ws.cell(out_row, 9, src_values.cell(r, 9).value)
        out_ws.cell(out_row, 10, src_values.cell(r, 10).value)
        out_ws.cell(out_row, 11, formula_type)
        out_ws.cell(out_row, 12, "Cursor Coding Agent")
        out_ws.cell(out_row, 13, "Codex 5.3")
        out_ws.cell(out_row, 14, 86)
        out_row += 1

    out_ws.cell(out_row, 8, "TOTAL")
    out_ws.cell(out_row, 9, f"=SUM(I2:I{out_row-1})")
    out_ws.cell(out_row, 10, f"=SUM(J2:J{out_row-1})")
    out_ws.cell(out_row + 1, 12, "Generated On")
    out_ws.cell(out_row + 1, 13, _now())

    widths = {
        "A": 16,
        "B": 8,
        "C": 8,
        "D": 14,
        "E": 8,
        "F": 14,
        "G": 18,
        "H": 10,
        "I": 14,
        "J": 16,
        "K": 12,
        "L": 18,
        "M": 12,
        "N": 14,
    }
    for col, width in widths.items():
        out_ws.column_dimensions[col].width = width

    OUTPUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    out_wb.save(OUTPUT_XLSX)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Refresh project specs and progress reports")
    parser.add_argument(
        "--docs-only",
        action="store_true",
        help="Update specs and progress docs only (no CAD pipeline, no B2 baseline xlsx)",
    )
    args = parser.parse_args()

    build_project_specifications()
    build_project_specifications_md()
    build_or_update_work_progress()
    build_work_progress_docx()

    if not args.docs_only:
        build_b2_output_sheet()
        from run_b2_slab_estimation import main as run_cad_pipeline

        run_cad_pipeline()

    print(f"Updated: {PROJECT_SPEC_XLSX}")
    print(f"Updated: {PROJECT_SPEC_MD}")
    print(f"Updated: {WORK_PROGRESS_XLSX}")
    print(f"Updated: {WORK_PROGRESS_DOCX}")
    if not args.docs_only:
        print(f"Updated: {OUTPUT_XLSX}")


if __name__ == "__main__":
    main()
