from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


MM_TO_M = 1000.0
MM2_TO_M2 = 1_000_000.0


@dataclass(frozen=True)
class Bounds:
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool:
        return (
            self.xmin - margin <= x <= self.xmax + margin
            and self.ymin - margin <= y <= self.ymax + margin
        )

    def expand(self, margin: float) -> Bounds:
        return Bounds(
            self.xmin - margin,
            self.ymin - margin,
            self.xmax + margin,
            self.ymax + margin,
        )


@dataclass
class SlabPolygon:
    handle: str
    layer: str
    points: list[tuple[float, float]]
    area_m2: float
    perimeter_m: float
    length_m: float
    breadth_m: float
    centroid: tuple[float, float]

    @classmethod
    def from_points(cls, handle: str, layer: str, pts: Sequence[tuple[float, float]]) -> SlabPolygon:
        if len(pts) < 3:
            raise ValueError("polygon needs >= 3 points")
        area_mm2 = abs(
            sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1]
                - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
        ) / 2.0
        per_mm = sum(
            math.hypot(
                pts[(i + 1) % len(pts)][0] - pts[i][0],
                pts[(i + 1) % len(pts)][1] - pts[i][1],
            )
            for i in range(len(pts))
        )
        length_m, breadth_m = oriented_rectangle_dims(pts)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return cls(
            handle=handle,
            layer=layer,
            points=list(pts),
            area_m2=area_mm2 / MM2_TO_M2,
            perimeter_m=per_mm / MM_TO_M,
            length_m=length_m,
            breadth_m=breadth_m,
            centroid=(sum(xs) / len(xs), sum(ys) / len(ys)),
        )


def _edge_lengths_mm(pts: Sequence[tuple[float, float]]) -> list[float]:
    n = len(pts)
    return [
        math.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1])
        for i in range(n)
    ]


def oriented_rectangle_dims(
    pts: Sequence[tuple[float, float]],
) -> tuple[float, float]:
    """Length and breadth (m) from true edge geometry, not axis-aligned bbox."""
    n = len(pts)
    if n < 3:
        return 0.0, 0.0

    edges_mm = _edge_lengths_mm(pts)
    if n == 4:
        # Typical slab outline: use the two dominant edge lengths.
        sorted_edges = sorted(edges_mm, reverse=True)
        length_mm = (sorted_edges[0] + sorted_edges[1]) / 2.0
        breadth_mm = (sorted_edges[2] + sorted_edges[3]) / 2.0
        if length_mm < breadth_mm:
            length_mm, breadth_mm = breadth_mm, length_mm
        return length_mm / MM_TO_M, breadth_mm / MM_TO_M

    # General polygon: minimum-area oriented bounding box (rotate to each edge).
    best_area = float("inf")
    best_w = 0.0
    best_h = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        angle = math.atan2(y1 - y0, x1 - x0)
        cos_a = math.cos(-angle)
        sin_a = math.sin(-angle)
        rx: list[float] = []
        ry: list[float] = []
        for x, y in pts:
            dx, dy = x - x0, y - y0
            rx.append(dx * cos_a - dy * sin_a)
            ry.append(dx * sin_a + dy * cos_a)
        w = max(rx) - min(rx)
        h = max(ry) - min(ry)
        area = w * h
        if area > 0 and area < best_area:
            best_area = area
            best_w, best_h = w, h
    length_mm = max(best_w, best_h)
    breadth_mm = min(best_w, best_h)
    return length_mm / MM_TO_M, breadth_mm / MM_TO_M


MAX_SLAB_LENGTH_M = 18.0
MIN_SLAB_BREADTH_M = 0.75
MAX_LENGTH_BREADTH_RATIO = 10.0


def is_relaxed_slab_polygon(poly: SlabPolygon) -> bool:
    """Looser filter for grid association when few outlines exist."""
    if poly.area_m2 < 3.0:
        return False
    if poly.length_m > MAX_SLAB_LENGTH_M:
        return False
    if poly.breadth_m < 0.45:
        return False
    if poly.breadth_m <= 0:
        return False
    if poly.length_m / poly.breadth_m > 15.0:
        return False
    return True


def is_viable_slab_polygon(poly: SlabPolygon) -> bool:
    """Reject beam strips and label boxes masquerading as slabs."""
    if poly.area_m2 < 5.0:
        return False
    if poly.length_m > MAX_SLAB_LENGTH_M:
        return False
    if poly.breadth_m < MIN_SLAB_BREADTH_M:
        return False
    if poly.breadth_m <= 0:
        return False
    if poly.length_m / poly.breadth_m > MAX_LENGTH_BREADTH_RATIO:
        return False
    bbox_area = poly.length_m * poly.breadth_m
    if bbox_area > 0 and poly.area_m2 / bbox_area < 0.45:
        return False
    return True


# A slab is billed by L×B only when it almost fills its oriented bounding box.
# Below this, L×B over-measures the true plan area, so we fall back to the exact
# shoelace polygon area (the AREA formula) instead.
RECT_FORMULA_MIN_RECTANGULARITY = 0.95


def effective_slab_dims(poly: SlabPolygon) -> tuple[float, float | None, str]:
    """Return (length_or_area, breadth_or_none, RECT|AREA) from geometry only.

    Only genuinely rectangular outlines use the L×B (RECT) formula, so that
    length × breadth stays within a few percent of the true plan area. Any
    irregular outline (L-shape, notch, taper, sloped edge) is measured by its
    TRUE polygon area to avoid the bounding-box over-measurement that L×B
    introduces - e.g. an L-shaped panel filling 90% of its bbox would otherwise
    be billed ~11% high.
    """
    if is_viable_slab_polygon(poly):
        bbox_area = poly.length_m * poly.breadth_m
        if bbox_area > 0 and poly.area_m2 / bbox_area >= RECT_FORMULA_MIN_RECTANGULARITY:
            return poly.length_m, poly.breadth_m, "RECT"
    return poly.area_m2, None, "AREA"


def point_in_polygon(x: float, y: float, poly: Sequence[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (
            x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-30) + x1
        ):
            inside = not inside
    return inside


def _point_segment_distance(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx, dy = bx - ax, by - ay
    seg_len2 = dx * dx + dy * dy
    if seg_len2 <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len2
    t = max(0.0, min(1.0, t))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def point_to_polygon_distance(
    x: float, y: float, poly: Sequence[tuple[float, float]]
) -> float:
    """Distance (drawing units) from a point to a polygon; 0.0 if inside."""
    if point_in_polygon(x, y, poly):
        return 0.0
    n = len(poly)
    return min(
        _point_segment_distance(
            x, y, poly[i][0], poly[i][1], poly[(i + 1) % n][0], poly[(i + 1) % n][1]
        )
        for i in range(n)
    )
