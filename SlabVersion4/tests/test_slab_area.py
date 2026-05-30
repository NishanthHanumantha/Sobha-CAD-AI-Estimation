"""Regression tests for slab quantity measurement.

Locks the fix for the bounding-box over-measurement bug: a non-rectangular slab
(e.g. S8 in 'Slab -04 Test.dxf') must be billed by its TRUE polygon area, never
by length x breadth of its oriented bounding box.
"""

from slab_dxf.binder import TagBinding
from slab_dxf.geometry import SlabPolygon, effective_slab_dims
from slab_dxf.measure import measure_from_binding

THK = 0.2


def _binding(tag: str, pts: list[tuple[float, float]]) -> TagBinding:
    poly = SlabPolygon.from_points(tag, "S-FLOOR", pts)
    return TagBinding(tag=tag, tag_xy=poly.centroid, polygon=poly,
                      bind_method="point_inside", bind_distance_m=0.0)


def test_true_rectangle_uses_rect_formula():
    # 5 m x 3 m rectangle (mm).
    b = _binding("R1", [(0, 0), (5000, 0), (5000, 3000), (0, 3000)])
    m = measure_from_binding(b, None, cad_only=True, default_thickness_m=THK)
    assert m.formula_type == "RECT"
    assert m.concrete_qty == round(15.0 * THK, 6)
    assert m.shuttering_qty == 15.0


def test_L_shape_uses_true_area_not_bbox():
    # 6x6 m square with a 3x3 m notch removed -> area 27 m2, bbox 36 m2.
    pts = [(0, 0), (6000, 0), (6000, 6000), (3000, 6000), (3000, 3000), (0, 3000)]
    b = _binding("S8", pts)
    poly = b.polygon
    assert abs(poly.area_m2 - 27.0) < 1e-6
    # Classifier must route the irregular outline to AREA.
    _, _, ft = effective_slab_dims(poly)
    assert ft == "AREA"
    m = measure_from_binding(b, None, cad_only=True, default_thickness_m=THK)
    assert m.formula_type == "AREA"
    # Concrete must use 27 m2, NOT the 36 m2 bounding box.
    assert m.concrete_qty == round(27.0 * THK, 6)
    assert m.shuttering_qty == 27.0
    assert m.concrete_qty < round(36.0 * THK, 6)


def test_rect_never_overshoots_true_area():
    """Safety net: even a RECT-typed slab cannot exceed true area + tolerance."""
    # Slight taper (trapezoid) ~ rectangular but not exact.
    pts = [(0, 0), (8000, 0), (7600, 4000), (400, 4000)]
    b = _binding("T1", pts)
    m = measure_from_binding(b, None, cad_only=True, default_thickness_m=THK)
    billed_area = m.shuttering_qty
    assert billed_area <= b.polygon.area_m2 * 1.05 + 1e-6
