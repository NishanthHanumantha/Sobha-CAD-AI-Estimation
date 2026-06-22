"""Rule-based review flags for doubtful beam line items."""

from __future__ import annotations

from dataclasses import replace

from .beam_extract import BeamSegment
from .measure import BeamQuantities

MIN_BEAM_LENGTH_M = 0.5
LABEL_DIST_WARN_M = 15.0
MAX_BREADTH_M = 0.5
MAX_DEPTH_M = 1.5
DEFAULT_BREADTH_M = 0.2
DEFAULT_DEPTH_M = 0.6


def _section_mm(b_m: float, d_m: float) -> str:
    return f"{int(round(b_m * 1000))}×{int(round(d_m * 1000))} mm"


def assess_beam_segment(
    seg: BeamSegment,
    *,
    default_breadth_m: float = DEFAULT_BREADTH_M,
    default_depth_m: float = DEFAULT_DEPTH_M,
    slab_tk_assumed: bool = False,
) -> list[str]:
    flags: list[str] = []
    if seg.length_m < MIN_BEAM_LENGTH_M:
        flags.append(f"Short length (< {MIN_BEAM_LENGTH_M} m)")
    if seg.section_from_llm and seg.section_llm_kind == "label_fix":
        raw = seg.section_label_raw or "?"
        flags.append(
            f"Section label corrected: {raw!r} → {_section_mm(seg.breadth_m, seg.depth_m)}"
        )
    elif seg.section_from_llm and seg.section_llm_kind == "no_label":
        raw = seg.section_label_raw
        if raw:
            flags.append(
                f"Section label assumed (invalid label {raw!r}): "
                f"{_section_mm(seg.breadth_m, seg.depth_m)}"
            )
        else:
            flags.append(
                f"Section label assumed (no IDEN label): "
                f"{_section_mm(seg.breadth_m, seg.depth_m)}"
            )
    elif not seg.section_from_label:
        flags.append("Default section (no nearby IDEN label)")
    elif seg.label_distance_m is not None and seg.label_distance_m > LABEL_DIST_WARN_M:
        flags.append(f"Distant section label (> {LABEL_DIST_WARN_M:.0f} m)")
    if seg.breadth_m >= MAX_BREADTH_M:
        flags.append(f"Unusual breadth (>= {MAX_BREADTH_M} m)")
    if seg.depth_m >= MAX_DEPTH_M:
        flags.append(f"Unusual depth (>= {MAX_DEPTH_M} m)")
    if slab_tk_assumed and (seg.slab_tk_start is not None or seg.slab_tk_end is not None):
        flags.append("Slab thickness assumed (not on drawing) for side shuttering")
    if seg.slab_tk_start is not None and seg.slab_tk_end is not None:
        flags.append("Slab tk at both ends")
    return flags


def with_beam_review(
    q: BeamQuantities,
    seg: BeamSegment,
    *,
    default_breadth_m: float = DEFAULT_BREADTH_M,
    default_depth_m: float = DEFAULT_DEPTH_M,
    slab_tk_assumed: bool = False,
) -> BeamQuantities:
    flags = assess_beam_segment(
        seg,
        default_breadth_m=default_breadth_m,
        default_depth_m=default_depth_m,
        slab_tk_assumed=slab_tk_assumed,
    )
    return replace(q, review_flags=flags, needs_review=bool(flags))
