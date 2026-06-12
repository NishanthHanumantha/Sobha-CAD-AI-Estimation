from __future__ import annotations

import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from .beam_extract import BeamPlan
from .measure import BeamQuantities, total_shuttering_m2

_INVALID_SHEET = re.compile(r"[\\/?*\[\]:]")


def _sheet_title(plan_title: str, used: set[str]) -> str:
    su = plan_title.upper()
    if "HEADROOM" in su:
        base = "Headroom Beams"
    elif "TERRACE" in su:
        base = "Terrace Beams"
    elif "BOTTOM" in su or "OHT" in su or "SHR" in su:
        base = "Bottom Level Beams"
    else:
        base = _INVALID_SHEET.sub(" ", plan_title).strip() or "Beams"
    base = base[:28]
    name = base
    n = 2
    while name in used:
        name = f"{base[:27]} {n}"
        n += 1
    used.add(name)
    return name


def _detail_sheet_name(used: set[str]) -> str:
    name = "Sheet1"
    if name not in used:
        used.add(name)
        return name
    n = 2
    while f"Sheet{n}" in used:
        n += 1
    name = f"Sheet{n}"
    used.add(name)
    return name


def _r3(x: float | None) -> float | None:
    return round(x, 3) if x is not None else None


def write_beam_report(
    output_xlsx: Path,
    plan: BeamPlan,
    quantities: list[BeamQuantities],
    *,
    level_label: str = "Headroom level",
) -> dict:
    wb = Workbook()
    used_names: set[str] = set()

    total_conc = round(sum(q.concrete_m3 for q in quantities), 3)
    total_shut = round(sum(total_shuttering_m2(q) for q in quantities), 3)

    # --- Total sheet (BOQ summary) ---
    tot = wb.active
    tot.title = "Total"
    tot.append(["Sl.No", "Description", "Unit", None])
    tot.append([None, None, None, level_label])
    tot.append([None, None, None, 1])
    tot.append(["I", "Concrete", None, None])
    tot.append([None, "Beam", "Cum", total_conc])
    tot.append(["I", "Shuttering", None, None])
    tot.append([None, "Beam", "sqm", total_shut])
    tot["A1"].font = Font(bold=True)

    # --- Detail sheet ---
    detail_name = _detail_sheet_name(used_names)
    ws = wb.create_sheet(detail_name)
    header_title = plan.title
    if "HEADROOM" not in header_title.upper():
        header_title = "Headroom - LVL BEAMS"
    ws.append([None, header_title])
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
        ]
    )
    for c in range(1, 16):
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
            ]
        )

    sum_nos = sum(q.nos for q in quantities)
    sum_L = round(sum(q.length_m for q in quantities), 3)
    avg_B = round(sum(q.breadth_m for q in quantities) / len(quantities), 3)
    sum_bot = round(sum(q.bottom_shuttering_m2 for q in quantities), 3)
    sum_side1 = round(sum(q.side_qty1_m2 for q in quantities), 3)
    sum_side2 = round(sum(q.side_qty2_m2 for q in quantities), 3)
    ws.append(
        [
            None,
            "Terrace Lvl Beam Total",
            sum_nos,
            sum_L,
            avg_B,
            None,
            total_conc,
            sum_bot,
            None,
            0.2,
            None,
            sum_side1,
            0.2,
            None,
            sum_side2,
        ]
    )
    for c in range(2, 16):
        ws.cell(row=ws.max_row, column=c).font = Font(bold=True)

    wb.save(output_xlsx)

    summary = {
        "title": plan.title,
        "beams_detected": len(quantities),
        "total_concrete_m3": total_conc,
        "total_shuttering_m2": total_shut,
        "beams": [
            {
                "tag": q.tag,
                "length_m": q.length_m,
                "breadth_m": q.breadth_m,
                "depth_m": q.depth_m,
                "concrete_m3": q.concrete_m3,
                "shuttering_m2": total_shuttering_m2(q),
            }
            for q in quantities
        ],
    }
    diag_path = output_xlsx.with_name(output_xlsx.stem + "_diagnostics.json")
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
