from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .assumptions import slab_thickness_to_dict
from .beam_extract import BeamPlan
from .measure import BeamQuantities, total_shuttering_m2

_REVIEW_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
_LLM_FILL = PatternFill(start_color="FFE699", end_color="FFE699", fill_type="solid")


def _review_notes(flags: list[str]) -> str:
    return "; ".join(flags)


def _is_llm_row(flags: list[str]) -> bool:
    return any(
        f.startswith("LLM ")
        or "LLM-assumed" in f
        or f.startswith("Section label corrected")
        or f.startswith("Section label assumed")
        or f.startswith("Slab thickness assumed")
        for f in flags
    )


def _append_assumptions_sheet(wb: Workbook, assumptions: dict[str, Any]) -> None:
    st = slab_thickness_to_dict(assumptions.get("slab_thickness"))
    fixes = assumptions.get("section_label_fixes") or []
    estimates = assumptions.get("section_estimates") or []
    show_st = st is not None and not st.get("from_drawing", True)
    if not show_st and not fixes and not estimates:
        return
    ws = wb.create_sheet("Assumptions")
    ws.append(["LLM / plan assumptions (review before use)"])
    ws["A1"].font = Font(bold=True, size=12)
    row = 2
    if show_st and st is not None:
        ws.cell(row=row, column=1, value="Slab thickness (shuttering deduction)")
        ws.cell(row=row, column=1).font = Font(bold=True)
        row += 1
        ws.append(["Value (mm)", st["value_mm"]])
        ws.append(["Source", st["source"]])
        if st.get("source") == "llm" or not st.get("from_drawing", True):
            for c in range(1, 3):
                ws.cell(row=ws.max_row, column=c).fill = _LLM_FILL
        if st.get("rationale"):
            ws.append(["Rationale", st["rationale"]])
        row = ws.max_row + 2
    if fixes:
        ws.cell(row=row, column=1, value="Section label corrections (Case 2)")
        ws.cell(row=row, column=1).font = Font(bold=True)
        row += 1
        ws.append(["Raw label", "Corrected", "B (m)", "D (m)", "Rationale"])
        for c in range(1, 6):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
        for fix in fixes:
            ws.append(
                [
                    fix.get("raw_label"),
                    fix.get("corrected"),
                    fix.get("breadth_m"),
                    fix.get("depth_m"),
                    fix.get("rationale"),
                ]
            )
            for c in range(1, 6):
                ws.cell(row=ws.max_row, column=c).fill = _LLM_FILL
        row = ws.max_row + 2
    if estimates:
        ws.cell(row=row, column=1, value="Section estimates — no valid label (Case 3)")
        ws.cell(row=row, column=1).font = Font(bold=True)
        row += 1
        ws.append(["Nearest label", "L (m)", "B (m)", "D (m)", "Rationale"])
        for c in range(1, 6):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
        for est in estimates:
            ws.append(
                [
                    est.get("nearest_label"),
                    est.get("length_m"),
                    est.get("breadth_m"),
                    est.get("depth_m"),
                    est.get("rationale"),
                ]
            )
            for c in range(1, 6):
                ws.cell(row=ws.max_row, column=c).fill = _LLM_FILL


def _append_detail_sheet(
    wb: Workbook,
    plan: BeamPlan,
    quantities: list[BeamQuantities],
    *,
    total_conc: float,
    total_shut: float,
) -> None:
    ws = wb.create_sheet("Sheet1")
    ws.append([None, plan.title])
    ws["B1"].font = Font(bold=True, size=12)
    ws.append(
        [
            "Sl No",
            "Desc",
            "Nos",
            "L",
            "B",
            "D",
            "Concrete",
            "Bottom Shuttering",
            "Side Total",
            "Slab tk",
            "d(m)",
            "qty(m2)",
            "Slab tk",
            "d(m)",
            "qty(m2)",
            "Total Shuttering",
            "Review",
            "Notes",
        ]
    )
    for c in range(1, 19):
        ws.cell(row=ws.max_row, column=c).font = Font(bold=True)

    for i, q in enumerate(quantities, start=1):
        ws.append(
            [
                i,
                q.tag,
                q.nos,
                q.length_m,
                q.breadth_m,
                q.depth_m,
                q.concrete_m3,
                q.bottom_shuttering_m2,
                q.side_total_m2,
                q.slab_tk_start,
                q.depth1_m,
                q.side_qty1_m2,
                q.slab_tk_end,
                q.depth2_m if q.slab_tk_end is not None else q.depth_m,
                q.side_qty2_m2,
                total_shuttering_m2(q),
                "Yes" if q.needs_review else "",
                _review_notes(q.review_flags),
            ]
        )
        if q.needs_review:
            row = ws.max_row
            fill = _LLM_FILL if _is_llm_row(q.review_flags) else _REVIEW_FILL
            for c in range(1, 19):
                ws.cell(row=row, column=c).fill = fill

    if quantities:
        sum_nos = sum(q.nos for q in quantities)
        sum_L = round(sum(q.length_m for q in quantities), 3)
        avg_B = round(sum(q.breadth_m for q in quantities) / len(quantities), 3)
        sum_bot = round(sum(q.bottom_shuttering_m2 for q in quantities), 3)
        sum_side1 = round(sum(q.side_qty1_m2 for q in quantities), 3)
        sum_side2 = round(sum(q.side_qty2_m2 for q in quantities), 3)
        ws.append(
            [
                None,
                "Total",
                sum_nos,
                sum_L,
                avg_B,
                None,
                total_conc,
                sum_bot,
                None,
                None,
                None,
                sum_side1,
                None,
                None,
                sum_side2,
                total_shut,
            ]
        )
        for c in range(2, 19):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)


def _append_review_sheet(wb: Workbook, quantities: list[BeamQuantities]) -> None:
    flagged = [q for q in quantities if q.needs_review]
    if not flagged:
        return
    ws = wb.create_sheet("Review")
    ws.append(["Beam line items flagged for manual review"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append(
        [
            "Sl No",
            "Tag",
            "L (m)",
            "B (m)",
            "D (m)",
            "Concrete (m3)",
            "Review",
            "Notes",
        ]
    )
    for c in range(1, 9):
        ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
    for i, q in enumerate(flagged, start=1):
        ws.append(
            [
                i,
                q.tag,
                q.length_m,
                q.breadth_m,
                q.depth_m,
                q.concrete_m3,
                "Yes",
                _review_notes(q.review_flags),
            ]
        )
        row = ws.max_row
        fill = _LLM_FILL if _is_llm_row(q.review_flags) else _REVIEW_FILL
        for c in range(1, 9):
            ws.cell(row=row, column=c).fill = fill


def write_beam_report(
    output_xlsx: Path,
    plan: BeamPlan,
    quantities: list[BeamQuantities],
    *,
    assumptions: dict[str, Any] | None = None,
) -> dict:
    wb = Workbook()
    assumptions = assumptions or {}

    total_conc = round(sum(q.concrete_m3 for q in quantities), 3)
    total_shut = round(sum(total_shuttering_m2(q) for q in quantities), 3)
    review_count = sum(1 for q in quantities if q.needs_review)
    llm_review_count = sum(1 for q in quantities if q.needs_review and _is_llm_row(q.review_flags))

    tot = wb.active
    tot.title = "Total"
    tot.append(["Sl.No", "Description", "Unit", None])
    tot.append(["I", "Concrete", None, None])
    tot.append([None, "Beam", "Cum", total_conc])
    tot.append(["I", "Shuttering", None, None])
    tot.append([None, "Beam", "sqm", total_shut])
    st_raw = assumptions.get("slab_thickness")
    st = slab_thickness_to_dict(st_raw)
    if st is not None and not st.get("from_drawing", True):
        src_note = "LLM" if st.get("source") == "llm" else "assumed"
        tot.append([])
        tot.append(
            [
                None,
                f"Slab thickness ({src_note}): {st['value_mm']} mm — see Assumptions sheet",
                None,
                None,
            ]
        )
        tot.cell(row=tot.max_row, column=2).fill = _LLM_FILL
    if review_count:
        tot.append([])
        note = f"Review items: {review_count} (see Review sheet)"
        if llm_review_count:
            note += f"; {llm_review_count} from LLM assumptions"
        tot.append([None, note, None, None])
    tot["A1"].font = Font(bold=True)

    _append_detail_sheet(wb, plan, quantities, total_conc=total_conc, total_shut=total_shut)
    _append_assumptions_sheet(wb, assumptions)
    _append_review_sheet(wb, quantities)

    if "Sheet1" not in wb.sheetnames:
        raise RuntimeError("Beam Excel report is missing the Sheet1 detail tab")

    wb.save(output_xlsx)

    summary = {
        "title": plan.title,
        "beams_detected": len(quantities),
        "total_concrete_m3": total_conc,
        "total_shuttering_m2": total_shut,
        "review_items": review_count,
        "llm_review_items": llm_review_count,
        "excel_sheets": list(wb.sheetnames),
        "assumptions": {
            "slab_thickness": st,
            "section_label_fixes": assumptions.get("section_label_fixes") or [],
            "section_estimates": assumptions.get("section_estimates") or [],
        },
        "beams": [
            {
                "tag": q.tag,
                "length_m": q.length_m,
                "breadth_m": q.breadth_m,
                "depth_m": q.depth_m,
                "concrete_m3": q.concrete_m3,
                "shuttering_m2": total_shuttering_m2(q),
                "needs_review": q.needs_review,
                "review_flags": q.review_flags,
                "llm_assumption": _is_llm_row(q.review_flags),
            }
            for q in quantities
        ],
    }
    diag_path = output_xlsx.with_name(output_xlsx.stem + "_diagnostics.json")
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
