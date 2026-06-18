"""Rule-based review flags for doubtful slab line items."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .dxf_only import SlabRecord

MAX_BIND_DIST_M = 8.0
DISTANT_BIND_M = 2.0
LLM_BIND_METHODS = frozenset(
    {
        "llm_inside",
        "llm_nearest",
        "llm_area",
        "llm_area_rect",
    }
)


def assess_slab(record: SlabRecord) -> list[str]:
    flags: list[str] = []
    if record.concrete_m3 is None:
        flags.append("No quantities")
    if record.bind_method == "unbound":
        flags.append("Unbound tag")
    elif record.bind_method == "tag_missing":
        flags.append("Tag missing in CAD")
    elif record.bind_method == "untagged_outline":
        flags.append("Untagged auto-detect")
    elif record.bind_method == "orphan_outline":
        flags.append("Orphan outline")
    elif record.bind_method == "manual_input":
        flags.append("Manual input")
    elif record.bind_method == "sibling_tag":
        flags.append("Copied from sibling tag")
    if record.bind_method in ("nearest", "llm_nearest"):
        dist = record.bind_distance_m
        if dist is not None and dist > DISTANT_BIND_M:
            flags.append(f"Distant bind ({dist:.1f} m)")
        elif dist is not None and dist > 0:
            flags.append("Tag outside outline")
    if record.bind_method in LLM_BIND_METHODS:
        flags.append("LLM binding")
    if record.bind_method in ("llm_area", "llm_area_rect"):
        flags.append("LLM area estimate")
    if (
        record.bind_distance_m is not None
        and record.bind_distance_m > MAX_BIND_DIST_M
        and record.bind_method not in ("unbound", "tag_missing")
        and "Distant bind" not in " ".join(flags)
    ):
        flags.append(f"Bind beyond {MAX_BIND_DIST_M:.0f} m cap")
    if record.formula_type == "AREA" and record.poly_area_m2:
        rect = (record.length_or_area_m or 0) * (record.breadth_m or 0)
        if rect > 0 and record.poly_area_m2 < rect * 0.85:
            flags.append("Irregular outline (AREA formula)")
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for f in flags:
        if f not in seen:
            seen.add(f)
            unique.append(f)
    return unique


def with_slab_review(record: SlabRecord) -> SlabRecord:
    flags = assess_slab(record)
    return replace(record, review_flags=flags, needs_review=bool(flags))
