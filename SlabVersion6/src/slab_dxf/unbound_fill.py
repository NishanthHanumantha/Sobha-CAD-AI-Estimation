"""
Estimate quantities for slab tags that remain unbound after deterministic binding.

Bound slabs are never modified. Unbound rows use a fast local cascade first, then
at most **one** DeepSeek call per tag (``DEEPSEEK_UNBOUND_MODEL``, default
``deepseek-v4-pro``):

  1. Sibling copy (duplicate tag on same floor) — instant
  2. Nearest unused outline — instant
  3. Single LLM resolution: pick nearby panel and/or propose L×B / area

Tag fixes and thickness still use ``DEEPSEEK_MODEL`` (default flash).
"""

from __future__ import annotations

import statistics
from typing import TYPE_CHECKING

from .binder import SlabTag, TagBinding
from .dxf_only import MAX_BIND_DIST_M, MAX_LLM_BIND_DIST_M, SlabRecord
from .geometry import (
    SlabPolygon,
    is_relaxed_slab_polygon,
    is_viable_slab_polygon,
    point_in_polygon,
    point_to_polygon_distance,
)
from .measure import measure_from_binding

_MAX_LLM_BIND_CANDIDATES = 6

if TYPE_CHECKING:
    from .responders import Responder

UNBOUND_LLM_CONFIDENCE = 0.65
UNBOUND_AUTO_CONFIDENCE = 0.72
UNBOUND_NEAREST_AUTO_M = 5.0


def _used_handles(bindings: dict[int, TagBinding]) -> set[str]:
    return {b.polygon.handle for b in bindings.values() if b.polygon is not None}


def has_free_outline_candidates(
    bindings: dict[int, TagBinding],
    polys: list[SlabPolygon],
) -> bool:
    """True when at least one unbound tag could use an unused outline (for _llm_bind_unbound)."""
    if not any(b.polygon is None for b in bindings.values()):
        return False
    used = _used_handles(bindings)
    for p in polys:
        if p.handle in used:
            continue
        if is_viable_slab_polygon(p):
            return True
    return False


def _try_sibling_copy(
    record: SlabRecord,
    peers: list[SlabRecord],
) -> SlabRecord | None:
    for p in peers:
        if p.concrete_m3 is not None and p.tag == record.tag:
            return SlabRecord(
                floor=record.floor,
                tag=record.tag,
                bind_method="sibling_tag",
                formula_type=p.formula_type,
                length_or_area_m=p.length_or_area_m,
                breadth_m=p.breadth_m,
                thickness_m=p.thickness_m,
                concrete_m3=p.concrete_m3,
                shuttering_m2=p.shuttering_m2,
                poly_layer=p.poly_layer,
                poly_area_m2=p.poly_area_m2,
                tag_x=record.tag_x,
                tag_y=record.tag_y,
            )
    return None


def _try_nearest_outline(
    tag: SlabTag,
    polys: list[SlabPolygon],
    used: set[str],
    thickness: float,
) -> tuple[SlabRecord | None, SlabPolygon | None, float | None]:
    scored: list[tuple[float, SlabPolygon]] = []
    for p in polys:
        if p.handle in used:
            continue
        if not (is_viable_slab_polygon(p) or is_relaxed_slab_polygon(p)):
            continue
        d = point_to_polygon_distance(tag.x, tag.y, p.points) / 1000.0
        if d <= MAX_LLM_BIND_DIST_M:
            scored.append((d, p))
    if not scored:
        return None, None, None
    scored.sort(key=lambda x: x[0])
    d, poly = scored[0]
    inside = point_in_polygon(tag.x, tag.y, poly.points)
    method = "nearest_inside" if inside else "nearest_outline"
    b = TagBinding(tag.tag, (tag.x, tag.y), poly, method, round(d, 3))
    m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
    if m.concrete_qty is None:
        return None, None, d
    rec = SlabRecord(
        floor="",
        tag=tag.tag,
        bind_method=method,
        formula_type=m.formula_type,
        length_or_area_m=m.length_or_area,
        breadth_m=m.breadth_or_perimeter,
        thickness_m=m.thickness_m,
        concrete_m3=m.concrete_qty,
        shuttering_m2=m.shuttering_qty,
        poly_layer=m.poly_layer,
        poly_area_m2=m.poly_area_m2,
        tag_x=round(tag.x, 1),
        tag_y=round(tag.y, 1),
    )
    return rec, poly, d


def _floor_context(
    floor: str,
    tag: SlabTag,
    records: list[SlabRecord],
    polys: list[SlabPolygon],
) -> str:
    bound = [r for r in records if r.concrete_m3 is not None]
    areas = [r.poly_area_m2 for r in bound if r.poly_area_m2]
    lines = [f"Floor: {floor}", f"Tag needing estimate: {tag.tag}"]
    if areas:
        lines.append(
            f"Bound panels on floor: n={len(areas)}, "
            f"median area={statistics.median(areas):.2f} m2, "
            f"min={min(areas):.2f}, max={max(areas):.2f}"
        )
    sample = sorted(bound, key=lambda r: r.tag)[:12]
    if sample:
        lines.append("Sample bound slabs (tag, L or area, B, area m2):")
        for r in sample:
            lines.append(
                f"  {r.tag}: {r.length_or_area_m}, {r.breadth_m}, "
                f"cad_area={r.poly_area_m2}"
            )
    near: list[tuple[float, SlabPolygon, bool]] = []
    for p in polys:
        d = point_to_polygon_distance(tag.x, tag.y, p.points) / 1000.0
        if d <= MAX_LLM_BIND_DIST_M:
            near.append((d, p, is_viable_slab_polygon(p)))
    near.sort(key=lambda x: x[0])
    if near:
        lines.append("Nearby outlines (distance m, area m2, layer, viable):")
        for d, p, ok in near[:8]:
            lines.append(
                f"  {d:.2f} m, {p.area_m2:.2f} m2, {p.layer}, viable={ok}"
            )
    return "\n".join(lines)


def _panel_candidates(
    tag: SlabTag,
    polys: list[SlabPolygon],
    used: set[str],
) -> tuple[list[str], list[tuple[float, SlabPolygon, bool]], list[dict]]:
    scored: list[tuple[float, SlabPolygon, bool]] = []
    for p in polys:
        if not (is_viable_slab_polygon(p) or is_relaxed_slab_polygon(p)):
            continue
        d = point_to_polygon_distance(tag.x, tag.y, p.points) / 1000.0
        if d <= MAX_LLM_BIND_DIST_M:
            scored.append((d, p, p.handle in used))
    scored.sort(key=lambda x: x[0])
    scored = scored[:_MAX_LLM_BIND_CANDIDATES]
    ids = [f"P{k}" for k in range(len(scored))]
    details = [
        {
            "id": ids[k],
            "distance_m": round(d, 3),
            "area_m2": round(p.area_m2, 3),
            "layer": p.layer,
            "already_assigned": assigned,
        }
        for k, (d, p, assigned) in enumerate(scored)
    ]
    return ids, scored, details


def _llm_resolve_unbound(
    floor: str,
    tag: SlabTag,
    polys: list[SlabPolygon],
    used: set[str],
    records: list[SlabRecord],
    thickness: float,
    responder: Responder | None,
) -> tuple[SlabRecord | None, dict]:
    from . import deepseek_client as ds

    meta: dict = {
        "tag": tag.tag,
        "floor": floor,
        "source": "llm_unbound",
        "model": ds.model_name_unbound(),
    }
    if not ds.is_configured():
        return None, meta

    ids, scored, cand_details = _panel_candidates(tag, polys, used)
    lines = [
        f"{c['id']}: distance={c['distance_m']:.2f} m, area={c['area_m2']:.2f} m2, "
        f"layer={c['layer']}, already_assigned={'yes' if c['already_assigned'] else 'no'}"
        for c in cand_details
    ]
    context = _floor_context(floor, tag, records, polys)
    if lines:
        context += "\n\nPanel candidates:\n" + "\n".join(lines)

    try:
        res = ds.resolve_unbound_slab(
            tag.tag,
            context,
            ids,
            confidence_threshold=UNBOUND_LLM_CONFIDENCE,
        )
    except ds.DeepSeekError as ex:
        meta["error"] = str(ex)
        if ds.model_name_unbound() != ds.model_name():
            try:
                res = ds.resolve_unbound_slab(
                    tag.tag,
                    context,
                    ids,
                    confidence_threshold=UNBOUND_LLM_CONFIDENCE,
                    model=ds.model_name(),
                )
                meta["fallback_model"] = ds.model_name()
                meta.pop("error", None)
            except ds.DeepSeekError as ex2:
                meta["error"] = f"{ex}; fallback: {ex2}"
                return None, meta
        else:
            return None, meta

    chosen_d = None
    if res.resolution == "panel" and res.panel_choice in ids:
        chosen_d = scored[ids.index(res.panel_choice)][0]

    auto_eligible = (
        not res.needs_confirmation
        and (
            (res.resolution == "panel" and chosen_d is not None and chosen_d <= MAX_BIND_DIST_M)
            or res.resolution == "area"
        )
    )
    proposal = {
        "floor": floor,
        "tag": tag.tag,
        "source": "llm_unbound",
        "resolution": res.resolution,
        "suggested": res.panel_choice,
        "confidence": round(res.confidence, 3),
        "rationale": res.rationale,
        "distance_m": round(chosen_d, 3) if chosen_d is not None else None,
        "area_m2": round(res.area_m2, 3) if res.area_m2 else None,
        "candidates": cand_details,
        "auto_eligible": auto_eligible,
        "model": ds.model_name_unbound(),
    }
    accept = False
    if res.resolution == "panel" and res.panel_choice in ids:
        if responder is not None and hasattr(responder, "confirm_unbound_estimate"):
            accept = responder.confirm_unbound_estimate(floor, tag.tag, proposal)
        else:
            accept = auto_eligible or (
                chosen_d is not None
                and chosen_d <= MAX_BIND_DIST_M
                and res.confidence >= UNBOUND_AUTO_CONFIDENCE
            )
        if accept:
            k = ids.index(res.panel_choice)
            d, poly, was_used = scored[k]
            method = (
                "llm_estimate_shared"
                if was_used
                else (
                    "llm_shared_inside"
                    if point_in_polygon(tag.x, tag.y, poly.points)
                    else "llm_shared_outline"
                )
            )
            b = TagBinding(tag.tag, (tag.x, tag.y), poly, method, round(d, 3))
            m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
            if m.concrete_qty is not None:
                meta.update({**proposal, "accepted": True})
                return SlabRecord(
                    floor=floor,
                    tag=tag.tag,
                    bind_method=method,
                    formula_type=m.formula_type,
                    length_or_area_m=m.length_or_area,
                    breadth_m=m.breadth_or_perimeter,
                    thickness_m=m.thickness_m,
                    concrete_m3=m.concrete_qty,
                    shuttering_m2=m.shuttering_qty,
                    poly_layer=m.poly_layer,
                    poly_area_m2=m.poly_area_m2,
                    tag_x=round(tag.x, 1),
                    tag_y=round(tag.y, 1),
                ), meta

    if res.resolution == "area" and res.area_m2 > 0:
        if responder is not None and hasattr(responder, "confirm_unbound_estimate"):
            accept = responder.confirm_unbound_estimate(floor, tag.tag, proposal)
        else:
            accept = auto_eligible
        meta.update({**proposal, "accepted": accept})
        if not accept:
            return None, meta
        if res.formula == "RECT" and res.length_m and res.breadth_m:
            area = res.length_m * res.breadth_m
            conc = area * thickness
            return SlabRecord(
                floor=floor,
                tag=tag.tag,
                bind_method="llm_area_rect",
                formula_type="RECT",
                length_or_area_m=round(res.length_m, 3),
                breadth_m=round(res.breadth_m, 3),
                thickness_m=thickness,
                concrete_m3=round(conc, 3),
                shuttering_m2=round(area, 3),
                poly_layer=None,
                poly_area_m2=round(area, 3),
                tag_x=round(tag.x, 1),
                tag_y=round(tag.y, 1),
            ), meta
        area = res.area_m2
        conc = area * thickness
        return SlabRecord(
            floor=floor,
            tag=tag.tag,
            bind_method="llm_area",
            formula_type="AREA",
            length_or_area_m=round(area, 3),
            breadth_m=None,
            thickness_m=thickness,
            concrete_m3=round(conc, 3),
            shuttering_m2=round(area, 3),
            poly_layer=None,
            poly_area_m2=round(area, 3),
            tag_x=round(tag.x, 1),
            tag_y=round(tag.y, 1),
        ), meta

    meta.update({**proposal, "accepted": False})
    return None, meta


def _bound_by_tag_name(records: list[SlabRecord]) -> dict[str, SlabRecord]:
    """First bound row per tag (for duplicate labels on the same floor)."""
    out: dict[str, SlabRecord] = {}
    for r in records:
        if r.concrete_m3 is not None and r.tag not in out:
            out[r.tag] = r
    return out


def fill_unbound_slabs(
    floor: str,
    tags: list[SlabTag],
    polys: list[SlabPolygon],
    records: list[SlabRecord],
    bindings: dict[int, TagBinding],
    thickness: float,
    *,
    use_llm: bool,
    llm_state: dict | None = None,
    responder: Responder | None = None,
) -> tuple[float, float, int]:
    """Fill unbound rows; return extra conc, shuttering, newly filled count."""
    used = _used_handles(bindings)
    extra_conc = extra_shut = 0.0
    filled = 0
    log: list[dict] = []
    bound_tags = _bound_by_tag_name(records)

    for i, tag in enumerate(tags):
        rec = records[i]
        if rec.concrete_m3 is not None:
            continue

        updated: SlabRecord | None = None
        entry: dict = {"tag": tag.tag, "floor": floor}

        sibling = None
        if tag.tag in bound_tags:
            sibling = _try_sibling_copy(rec, [bound_tags[tag.tag]])
        if sibling is None:
            sibling = _try_sibling_copy(rec, records)
        if sibling is not None:
            updated = SlabRecord(
                floor=floor,
                tag=sibling.tag,
                bind_method="sibling_tag",
                formula_type=sibling.formula_type,
                length_or_area_m=sibling.length_or_area_m,
                breadth_m=sibling.breadth_m,
                thickness_m=sibling.thickness_m,
                concrete_m3=sibling.concrete_m3,
                shuttering_m2=sibling.shuttering_m2,
                poly_layer=sibling.poly_layer,
                poly_area_m2=sibling.poly_area_m2,
                tag_x=rec.tag_x,
                tag_y=rec.tag_y,
                bind_distance_m=sibling.bind_distance_m,
            )
            entry["source"] = "sibling_tag"
            entry["auto_eligible"] = True

        if updated is None:
            near, near_poly, dist = _try_nearest_outline(tag, polys, used, thickness)
            if near is not None and near_poly is not None:
                updated = SlabRecord(
                    floor=floor,
                    tag=near.tag,
                    bind_method=near.bind_method,
                    formula_type=near.formula_type,
                    length_or_area_m=near.length_or_area_m,
                    breadth_m=near.breadth_m,
                    thickness_m=near.thickness_m,
                    concrete_m3=near.concrete_m3,
                    shuttering_m2=near.shuttering_m2,
                    poly_layer=near.poly_layer,
                    poly_area_m2=near.poly_area_m2,
                    tag_x=rec.tag_x,
                    tag_y=rec.tag_y,
                    bind_distance_m=dist,
                )
                bindings[i] = TagBinding(
                    tag.tag,
                    (tag.x, tag.y),
                    near_poly,
                    near.bind_method,
                    dist,
                )
                used.add(near_poly.handle)
                entry["source"] = near.bind_method
                entry["distance_m"] = dist
                entry["auto_eligible"] = (
                    dist is not None and dist <= UNBOUND_NEAREST_AUTO_M
                )

        if updated is None and use_llm:
            updated, meta = _llm_resolve_unbound(
                floor, tag, polys, used, records, thickness, responder
            )
            entry.update(meta)

        if updated is None:
            entry["status"] = "still_unbound"
            log.append(entry)
            continue

        old_conc = rec.concrete_m3 or 0.0
        old_shut = rec.shuttering_m2 or 0.0
        records[i] = updated
        extra_conc += (updated.concrete_m3 or 0.0) - old_conc
        extra_shut += (updated.shuttering_m2 or 0.0) - old_shut
        filled += 1
        entry["status"] = "estimated"
        log.append(entry)

    if llm_state is not None and log:
        llm_state.setdefault("unbound_estimates", []).extend(log)
    return extra_conc, extra_shut, filled
