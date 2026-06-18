from __future__ import annotations

from dataclasses import dataclass, field

from .beam_extract import BeamSegment


@dataclass
class BeamQuantities:
    tag: str
    nos: int
    length_m: float
    breadth_m: float
    depth_m: float
    concrete_m3: float
    bottom_shuttering_m2: float
    side_total_m2: float
    side_qty1_m2: float
    side_qty2_m2: float
    slab_tk_start: float | None
    slab_tk_end: float | None
    depth1_m: float | None
    depth2_m: float | None
    review_flags: list[str] = field(default_factory=list)
    needs_review: bool = False


def _side_qty(nos: int, length_m: float, depth_m: float) -> float:
    return round(nos * length_m * depth_m, 3)


def measure_beam(
    tag: str,
    seg: BeamSegment,
    *,
    nos: int = 1,
) -> BeamQuantities:
    """Quantities aligned with BeamTest4_EO.xlsx formulas."""
    L, B, D = seg.length_m, seg.breadth_m, seg.depth_m
    concrete = round(nos * L * B * D, 3)
    bottom = round(nos * L * B, 3)

    tk1 = seg.slab_tk_start
    tk2 = seg.slab_tk_end

    if tk1 is not None:
        d1 = round(D - tk1, 3)
        qty1 = _side_qty(nos, L, d1)
    else:
        d1 = None
        qty1 = round(nos * L, 3)

    if tk2 is not None:
        d2 = round(D - tk2, 3)
        qty2 = _side_qty(nos, L, d2)
    else:
        d2 = D
        qty2 = _side_qty(nos, L, d2)

    side_total = round(qty1 + qty2, 3)
    return BeamQuantities(
        tag=tag,
        nos=nos,
        length_m=L,
        breadth_m=B,
        depth_m=D,
        concrete_m3=concrete,
        bottom_shuttering_m2=bottom,
        side_total_m2=side_total,
        side_qty1_m2=qty1,
        side_qty2_m2=qty2,
        slab_tk_start=tk1,
        slab_tk_end=tk2,
        depth1_m=d1,
        depth2_m=d2 if tk2 is not None else D,
    )


def total_shuttering_m2(q: BeamQuantities) -> float:
    return round(q.bottom_shuttering_m2 + q.side_qty1_m2 + q.side_qty2_m2, 3)
