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


def assess_beam_segment(
    seg: BeamSegment,
    *,
    default_breadth_m: float = DEFAULT_BREADTH_M,
    default_depth_m: float = DEFAULT_DEPTH_M,
) -> list[str]:
    flags: list[str] = []
    if seg.length_m < MIN_BEAM_LENGTH_M:
        flags.append(f"Short length (< {MIN_BEAM_LENGTH_M} m)")
    if not seg.section_from_label:
        flags.append("Default section (no nearby IDEN label)")
    elif seg.section_from_llm:
        flags.append("LLM section estimate")
    elif seg.label_distance_m is not None and seg.label_distance_m > LABEL_DIST_WARN_M:
        flags.append(f"Distant section label (> {LABEL_DIST_WARN_M:.0f} m)")
    if seg.breadth_m >= MAX_BREADTH_M:
        flags.append(f"Unusual breadth (>= {MAX_BREADTH_M} m)")
    if seg.depth_m >= MAX_DEPTH_M:
        flags.append(f"Unusual depth (>= {MAX_DEPTH_M} m)")
    if (
        seg.breadth_m == default_breadth_m
        and seg.depth_m == default_depth_m
        and not seg.section_from_label
    ):
        pass  # already covered by default section
    if seg.slab_tk_start is not None and seg.slab_tk_end is not None:
        flags.append("Slab tk at both ends")
    return flags


def with_beam_review(
    q: BeamQuantities,
    seg: BeamSegment,
    *,
    default_breadth_m: float = DEFAULT_BREADTH_M,
    default_depth_m: float = DEFAULT_DEPTH_M,
) -> BeamQuantities:
    flags = assess_beam_segment(
        seg, default_breadth_m=default_breadth_m, default_depth_m=default_depth_m
    )
    return replace(q, review_flags=flags, needs_review=bool(flags))
