from __future__ import annotations

import math
import re

import ezdxf
from ezdxf.document import Drawing

from .viewport import _clean_text

# "MM" is optional: drawings often write "ALL SLABS ARE 200 THK U.O.N".
_ALL_SLABS_THK_RE = re.compile(
    r"ALL\s+SLABS\s+ARE\s+(\d{2,3})\s*(?:MM)?\s*THK",
    re.IGNORECASE,
)
_GENERIC_THK_RE = re.compile(
    r"(\d{2,3})\s*(?:MM)?\s*THK",
    re.IGNORECASE,
)


def _parse_thickness_mm(text: str) -> int | None:
    s = _clean_text(text)
    m = _ALL_SLABS_THK_RE.search(s)
    if m:
        return int(m.group(1))
    m = _GENERIC_THK_RE.search(s)
    if m:
        v = int(m.group(1))
        if 80 <= v <= 400:
            return v
    return None


def thickness_near_title(
    doc: Drawing,
    title_xy: tuple[float, float],
    *,
    radius_mm: float = 500_000.0,
) -> float | None:
    """Nearest 'ALL SLABS ARE ###mm THK' note to a floor title (metres)."""
    tx, ty = title_xy
    best_mm: int | None = None
    best_dist = float("inf")
    msp = doc.modelspace()
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        mm = _parse_thickness_mm(raw)
        if mm is None:
            continue
        ins = e.dxf.insert
        dist = math.hypot(ins.x - tx, ins.y - ty)
        if dist <= radius_mm and dist < best_dist:
            best_dist = dist
            best_mm = mm
    if best_mm is None:
        return None
    return round(best_mm / 1000.0, 3)


def build_floor_thickness_map(
    doc: Drawing,
    anchors: list,
) -> dict[str, float]:
    """Map section title -> thickness (m) from DXF general notes."""
    out: dict[str, float] = {}
    for anchor in anchors:
        t = thickness_near_title(doc, anchor.title_xy)
        if t is not None:
            out[anchor.section_id] = t
    return out


def resolve_row_thickness(
    row_thickness_m: float,
    floor_thickness_m: float | None,
) -> float:
    """Use DXF floor note unless the workbook row is clearly a thickened slab."""
    if floor_thickness_m is None:
        return row_thickness_m
    if row_thickness_m > floor_thickness_m + 0.05:
        return row_thickness_m
    return floor_thickness_m
