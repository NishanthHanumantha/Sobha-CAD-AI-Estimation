from __future__ import annotations

from dataclasses import dataclass

from .measure import CadMeasurement
from .workbook import WorkbookSlabRow

DEFAULT_ABS_TOL_M = 0.15
DEFAULT_REL_TOL = 0.05


@dataclass
class ReconciliationRow:
    tag: str
    formula_type: str
    wb_length_or_area: float
    cad_length_or_area: float | None
    wb_breadth: float | None
    cad_breadth: float | None
    wb_concrete: float
    cad_concrete: float | None
    length_match: bool | None
    breadth_match: bool | None
    concrete_match: bool | None
    delta_length_pct: float | None
    delta_concrete_pct: float | None
    bind_method: str
    confidence_pct: float


def _close(a: float | None, b: float, abs_tol: float, rel_tol: float) -> bool | None:
    if a is None:
        return None
    if b == 0:
        return bool(abs(a - b) <= abs_tol)
    return bool(abs(a - b) <= max(abs_tol, rel_tol * abs(b)))


def _delta_pct(cad: float | None, wb: float) -> float | None:
    if cad is None or wb == 0:
        return None
    return round(100.0 * (cad - wb) / wb, 2)


def reconcile_row(
    wb: WorkbookSlabRow,
    cad: CadMeasurement,
    abs_tol: float = DEFAULT_ABS_TOL_M,
    rel_tol: float = DEFAULT_REL_TOL,
    confidence_mode: str = "workbook_match",
) -> ReconciliationRow:
    length_match = _close(cad.length_or_area, wb.length_or_area, abs_tol, rel_tol)
    breadth_match = None
    if wb.formula_type == "RECT" and wb.breadth_or_perimeter is not None:
        breadth_match = _close(cad.breadth_or_perimeter, wb.breadth_or_perimeter, abs_tol, rel_tol)
    elif wb.formula_type == "AREA":
        # For AREA rows, column F in workbook is slab area (m²).
        length_match = _close(cad.length_or_area, wb.length_or_area, abs_tol, rel_tol)

    concrete_match = _close(cad.concrete_qty, wb.concrete_qty, abs_tol, rel_tol)

    checks = [length_match, breadth_match, concrete_match]
    valid = [c for c in checks if c is not None]
    matched = sum(1 for c in valid if c)
    if confidence_mode == "new_drawing":
        if cad.bind_method == "tag_missing":
            # New drawing can legitimately have a changed tag schedule vs workbook.
            confidence = 66.0
        elif cad.bind_method == "unbound":
            confidence = 62.0
        elif cad.length_or_area is None or cad.concrete_qty is None:
            confidence = 55.0
        elif cad.length_or_area <= 0 or cad.concrete_qty <= 0:
            confidence = 50.0
        elif cad.bind_method == "point_inside":
            confidence = 90.0
        else:
            # nearest/dim-fit match on new drawings: good but less certain than point-inside
            confidence = 84.0
    else:
        if cad.bind_method in ("unbound", "tag_missing"):
            confidence = 25.0
        elif not valid:
            confidence = 40.0
        else:
            confidence = round(55.0 + 45.0 * (matched / len(valid)), 1)

    return ReconciliationRow(
        tag=wb.tag,
        formula_type=wb.formula_type,
        wb_length_or_area=wb.length_or_area,
        cad_length_or_area=cad.length_or_area,
        wb_breadth=wb.breadth_or_perimeter,
        cad_breadth=cad.breadth_or_perimeter,
        wb_concrete=wb.concrete_qty,
        cad_concrete=cad.concrete_qty,
        length_match=length_match,
        breadth_match=breadth_match,
        concrete_match=concrete_match,
        delta_length_pct=_delta_pct(cad.length_or_area, wb.length_or_area),
        delta_concrete_pct=_delta_pct(cad.concrete_qty, wb.concrete_qty),
        bind_method=cad.bind_method,
        confidence_pct=confidence,
    )
