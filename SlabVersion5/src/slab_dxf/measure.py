from __future__ import annotations

from dataclasses import dataclass

from .binder import TagBinding
from .geometry import SlabPolygon, effective_slab_dims
from .workbook import WorkbookSlabRow

RECTANGULARITY_THRESHOLD = 0.72
# Hard safety net: a slab billed as RECT (length x breadth) may never exceed its
# true plan area by more than this fraction. If the oriented bounding box is
# bigger (an irregular outline slipped through as RECT), we fall back to the
# exact polygon area so quantities can never be silently over-measured again.
RECT_AREA_OVERSHOOT_TOLERANCE = 0.05


@dataclass
class CadMeasurement:
    tag: str
    formula_type: str
    length_or_area: float | None
    breadth_or_perimeter: float | None
    thickness_m: float
    concrete_qty: float | None
    shuttering_qty: float | None
    bind_method: str
    poly_layer: str | None
    poly_area_m2: float | None


def infer_formula_type(poly: SlabPolygon) -> str:
    bbox_area = poly.length_m * poly.breadth_m
    if bbox_area <= 0:
        return "AREA"
    rectangularity = poly.area_m2 / bbox_area
    if len(poly.points) <= 6 and rectangularity >= RECTANGULARITY_THRESHOLD:
        return "RECT"
    return "AREA"


def infer_thickness_from_workbook(row: WorkbookSlabRow) -> float:
    return row.thickness_m


def measure_from_binding(
    binding: TagBinding,
    row: WorkbookSlabRow | None = None,
    *,
    cad_only: bool = True,
    default_thickness_m: float = 0.2,
) -> CadMeasurement:
    thickness = row.thickness_m if row else default_thickness_m
    # Formula pattern follows workbook; binding alone is CAD-only when cad_only=True.
    formula_type = row.formula_type if row else None

    if binding.polygon is None:
        ft = formula_type or "RECT"
        return CadMeasurement(
            tag=binding.tag,
            formula_type=ft,
            length_or_area=None,
            breadth_or_perimeter=None,
            thickness_m=thickness,
            concrete_qty=None,
            shuttering_qty=None,
            bind_method=binding.bind_method,
            poly_layer=None,
            poly_area_m2=None,
        )

    poly = binding.polygon
    geom_len, geom_br, geom_ft = effective_slab_dims(poly)
    if formula_type is None:
        formula_type = geom_ft if cad_only else infer_formula_type(poly)
    elif cad_only and formula_type == "RECT" and geom_ft == "AREA":
        formula_type = "AREA"

    if formula_type == "AREA":
        area = poly.area_m2
        conc = area * thickness
        return CadMeasurement(
            tag=binding.tag,
            formula_type="AREA",
            length_or_area=round(area, 6),
            breadth_or_perimeter=None,
            thickness_m=thickness,
            concrete_qty=round(conc, 6),
            shuttering_qty=round(area, 6),
            bind_method=binding.bind_method,
            poly_layer=poly.layer,
            poly_area_m2=round(poly.area_m2, 6),
        )

    length, breadth = geom_len, geom_br if geom_br is not None else poly.breadth_m
    if row and not cad_only:
        length, breadth = _orient_to_workbook(length, breadth, row)
    rect_area = length * breadth
    # Safety net: never let the bounding rectangle over-measure the real shape.
    if (
        poly.area_m2 > 0
        and rect_area > poly.area_m2 * (1.0 + RECT_AREA_OVERSHOOT_TOLERANCE)
    ):
        area = poly.area_m2
        conc = area * thickness
        return CadMeasurement(
            tag=binding.tag,
            formula_type="AREA",
            length_or_area=round(area, 6),
            breadth_or_perimeter=None,
            thickness_m=thickness,
            concrete_qty=round(conc, 6),
            shuttering_qty=round(area, 6),
            bind_method=binding.bind_method,
            poly_layer=poly.layer,
            poly_area_m2=round(poly.area_m2, 6),
        )
    conc = rect_area * thickness
    shut = rect_area
    return CadMeasurement(
        tag=binding.tag,
        formula_type="RECT",
        length_or_area=round(length, 6),
        breadth_or_perimeter=round(breadth, 6),
        thickness_m=thickness,
        concrete_qty=round(conc, 6),
        shuttering_qty=round(shut, 6),
        bind_method=binding.bind_method,
        poly_layer=poly.layer,
        poly_area_m2=round(poly.area_m2, 6),
    )


def _orient_to_workbook(
    len_m: float, br_m: float, row: WorkbookSlabRow
) -> tuple[float, float]:
    exp_l = row.length_or_area
    exp_b = row.breadth_or_perimeter or 0.0
    err_direct = abs(len_m - exp_l) + abs(br_m - exp_b)
    err_swap = abs(br_m - exp_l) + abs(len_m - exp_b)
    if err_swap < err_direct:
        return br_m, len_m
    return len_m, br_m
