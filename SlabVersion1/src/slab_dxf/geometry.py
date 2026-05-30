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
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        w = (max(xs) - min(xs)) / MM_TO_M
        h = (max(ys) - min(ys)) / MM_TO_M
        length_m = max(w, h)
        breadth_m = min(w, h)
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
