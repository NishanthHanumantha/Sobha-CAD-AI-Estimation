"""
Slab panels that have a closed outline but no S-tag label on the drawing.

When a floor has *some* tags, the main pipeline only outputs tagged rows; outlines
left unused after 1:1 binding were silently dropped. This module measures them and
optionally asks the LLM to suggest the correct S-tag from the floor's tag set.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .binder import SlabTag, TagBinding
from .dxf_only import SlabRecord, _slab_sort_key
from .geometry import (
    SlabPolygon,
    is_relaxed_slab_polygon,
    is_viable_slab_polygon,
    point_in_polygon,
)
from .measure import measure_from_binding

if TYPE_CHECKING:
    from .responders import Responder

ORPHAN_LLM_CONFIDENCE = 0.65


def collect_orphan_polygons(
    bindings: dict[int, TagBinding],
    polys: list[SlabPolygon],
) -> list[SlabPolygon]:
    """Closed outlines on the floor that were not assigned to any tag."""
    used = {b.polygon.handle for b in bindings.values() if b.polygon is not None}
    orphans = [
        p
        for p in polys
        if p.handle not in used
        and (is_viable_slab_polygon(p) or is_relaxed_slab_polygon(p))
    ]
    orphans.sort(key=lambda p: (-p.centroid[1], p.centroid[0]))
    return orphans


def _outline_has_tag_inside(
    poly: SlabPolygon,
    tags: list[SlabTag],
) -> bool:
    for t in tags:
        if re.fullmatch(r"S\d{1,3}", t.tag, re.IGNORECASE):
            if point_in_polygon(t.x, t.y, poly.points):
                return True
    return False


def _tag_namespace(tags: list[SlabTag]) -> list[str]:
    nums: set[int] = set()
    for t in tags:
        m = re.fullmatch(r"S(\d{1,3})", t.tag, re.IGNORECASE)
        if m:
            nums.add(int(m.group(1)))
    return [f"S{n}" for n in sorted(nums)]


def _orphan_context(
    floor: str,
    poly: SlabPolygon,
    tags: list[SlabTag],
    records: list[SlabRecord],
) -> str:
    lines = [
        f"Floor: {floor}",
        f"Orphan panel area: {poly.area_m2:.2f} m2, layer: {poly.layer}",
        f"Centroid: ({poly.centroid[0]:.0f}, {poly.centroid[1]:.0f})",
        f"Tags on floor: {', '.join(sorted({t.tag for t in tags}))}",
    ]
    bound = [r for r in records if r.concrete_m3 is not None][:8]
    if bound:
        lines.append("Sample tagged panels already measured:")
        for r in bound:
            lines.append(
                f"  {r.tag}: area={r.poly_area_m2} m2 at ({r.tag_x}, {r.tag_y})"
            )
    return "\n".join(lines)


def _suggest_orphan_tag(
    floor: str,
    poly: SlabPolygon,
    tags: list[SlabTag],
    records: list[SlabRecord],
    fallback: str,
    responder: Responder | None,
) -> tuple[str, dict]:
    from . import deepseek_client as ds

    meta: dict = {
        "floor": floor,
        "fallback": fallback,
        "area_m2": round(poly.area_m2, 3),
        "model": ds.model_name_unbound(),
    }
    if not ds.is_configured():
        return fallback, meta

    namespace = _tag_namespace(tags)
    candidates = list(namespace) + [fallback]
    context = _orphan_context(floor, poly, tags, records)
    try:
        sugg = ds.suggest_mapping(
            item_description=(
                "This closed slab outline has NO S-tag text inside it. "
                "Choose the slab tag id that should label this panel (from the "
                "drawing's S-tag series), or the fallback id if none fits."
            ),
            candidates=candidates,
            context=context,
            confidence_threshold=ORPHAN_LLM_CONFIDENCE,
            model=ds.model_name_unbound(),
            timeout_s=ds.UNBOUND_API_TIMEOUT_S,
        )
    except ds.DeepSeekError as ex:
        meta["error"] = str(ex)
        return fallback, meta

    choice = sugg.value if sugg.value in candidates else fallback
    auto = not sugg.needs_confirmation and sugg.value in namespace
    proposal = {
        "floor": floor,
        "suggested": choice,
        "fallback": fallback,
        "confidence": round(sugg.confidence, 3),
        "rationale": sugg.rationale,
        "auto_eligible": auto,
    }
    if responder is not None and hasattr(responder, "confirm_orphan_tag"):
        if responder.confirm_orphan_tag(floor, fallback, proposal):
            meta.update({**proposal, "accepted": True})
            return choice, meta
    elif auto or sugg.confidence >= 0.72:
        meta.update({**proposal, "accepted": True})
        return choice, meta
    meta.update({**proposal, "accepted": False})
    return fallback, meta


def measure_orphan_slabs(
    floor: str,
    orphans: list[SlabPolygon],
    tags: list[SlabTag],
    records: list[SlabRecord],
    thickness: float,
    *,
    use_llm: bool,
    llm_state: dict | None = None,
    responder: Responder | None = None,
) -> tuple[list[SlabRecord], float, float, int]:
    """Measure outlines with no tag assignment; optional LLM tag naming."""
    out: list[SlabRecord] = []
    conc = shut = 0.0
    bound = 0
    log: list[dict] = []
    u_idx = 0

    for poly in orphans:
        if _outline_has_tag_inside(poly, tags):
            continue
        u_idx += 1
        fallback = f"U{u_idx}"
        tag_name = fallback
        entry: dict = {"floor": floor, "fallback": fallback}

        gap_llm = use_llm and (
            responder is None or responder.enable_gap_llm()
        )
        run_orphan_llm = gap_llm and (
            responder is None
            or not hasattr(responder, "orphan_llm_requested")
            or responder.orphan_llm_requested(fallback)
        )
        if run_orphan_llm:
            tag_name, entry = _suggest_orphan_tag(
                floor, poly, tags, records + out, fallback, responder
            )
            entry["source"] = "llm_orphan_tag"
        elif use_llm and responder is not None and hasattr(
            responder, "register_orphan_preview"
        ):
            responder.register_orphan_preview(
                floor,
                fallback,
                area_m2=poly.area_m2,
                layer=poly.layer,
            )
            entry["source"] = "orphan_outline"
        else:
            entry["source"] = "orphan_outline"

        b = TagBinding(
            tag_name,
            poly.centroid,
            poly,
            "orphan_outline",
            0.0,
        )
        m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
        if m.concrete_qty is None:
            entry["status"] = "skipped"
            log.append(entry)
            continue
        bound += 1
        conc += m.concrete_qty or 0.0
        shut += m.shuttering_qty or 0.0
        out.append(
            SlabRecord(
                floor=floor,
                tag=tag_name,
                bind_method="orphan_outline",
                formula_type=m.formula_type,
                length_or_area_m=m.length_or_area,
                breadth_m=m.breadth_or_perimeter,
                thickness_m=m.thickness_m,
                concrete_m3=m.concrete_qty,
                shuttering_m2=m.shuttering_qty,
                poly_layer=m.poly_layer,
                poly_area_m2=m.poly_area_m2,
                tag_x=round(poly.centroid[0], 1),
                tag_y=round(poly.centroid[1], 1),
                bind_distance_m=0.0,
            )
        )
        entry["status"] = "estimated"
        entry["tag"] = tag_name
        log.append(entry)

    if llm_state is not None and log:
        llm_state.setdefault("orphan_panels", []).extend(log)
    out.sort(key=lambda r: _slab_sort_key(r.tag))
    return out, conc, shut, bound
