"""
DXF-only slab estimation (no workbook / no expected template).

Auto-discovers floor-plan regions directly from the drawing, extracts every
slab tag (S<number>) and closed slab outline, binds each tag to a polygon,
measures L x B x thickness, and writes a standalone report (xlsx + json).

This is meant for verifying the model on a brand-new project slab drawing
where there is no estimator workbook to fill or calibrate against.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import ezdxf
from ezdxf.document import Drawing
from ezdxf.tools.text import plain_mtext
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .binder import (
    SlabTag,
    TagBinding,
    _detect_poly_layers,
    extract_slab_polygons,
    extract_tags_in_viewport_by_names,
)
from .dxf_notes import thickness_near_title
from .geometry import (
    Bounds,
    SlabPolygon,
    is_viable_slab_polygon,
    point_in_polygon,
    point_to_polygon_distance,
)
from .measure import measure_from_binding
from .review import with_slab_review
from .viewport import _clean_text

# Tokens that, combined, identify a slab framing/floor plan title block.
_PLAN_TOKENS = ("PLAN", "LAYOUT", "FRAMING")
_FLOOR_TOKENS = (
    "FLOOR",
    "TERRACE",
    "ROOF",
    "BASEMENT",
    "PODIUM",
    "GROUND",
    "STILT",
    "LEVEL",
    "SLAB",
    "FRAMING",
    "HEADROOM",
    "PLINTH",
    "LMR",
    "OHT",
)
_EXCLUDE_TOKENS = (
    "SCHEDULE", "DETAIL", "SECTION", "LEGEND", "NOTES", "TABLE",
    "NOTE:", "NOTE :", "NOTE-", "TENTATIVE", "AS PER",
)
_TAG_RE = re.compile(r"^S\d{1,3}$", re.IGNORECASE)

# Polygons on these layers are annotation/openings, never slab outlines.
_NON_SLAB_LAYER_TOKENS = (
    "CUTOUT",
    "CUT-OUT",
    "OPENING",
    "NAMING",
    "TITLE",
    "BORDER",
    "DIM",
    "TEXT",
    "LEADER",
    "LEGEND",
    "GRID",
    "HATCH-CUT",
)


def _is_non_slab_layer(layer: str | None) -> bool:
    su = (layer or "").upper()
    return any(tok in su for tok in _NON_SLAB_LAYER_TOKENS)

DEFAULT_MARGIN_MM = 250_000.0
DEFAULT_THICKNESS_M = 0.2
MIN_TAGS_PER_FLOOR = 3
# A single tagged slab panel never spans this much area; larger closed polylines
# are building/floor outlines or wall boundaries, not slabs.
MAX_SLAB_AREA_M2 = 300.0
# Regions overlapping more than this (IoU) are treated as the same floor.
MAX_REGION_OVERLAP_IOU = 0.3
_ACAD_FMT_RE = re.compile(r"%%[uodcpUODCP]", re.IGNORECASE)


def _clean_title(raw: str) -> str:
    """Strip MTEXT inline codes (\\L, \\H..;) and %%u underline codes for display."""
    try:
        plain = plain_mtext(str(raw))
    except Exception:
        plain = str(raw)
    return _ACAD_FMT_RE.sub("", _clean_text(plain)).strip(" .")


def _bounds_iou(a: Bounds, b: Bounds) -> float:
    ix1, iy1 = max(a.xmin, b.xmin), max(a.ymin, b.ymin)
    ix2, iy2 = min(a.xmax, b.xmax), min(a.ymax, b.ymax)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    aa = (a.xmax - a.xmin) * (a.ymax - a.ymin)
    ba = (b.xmax - b.xmin) * (b.ymax - b.ymin)
    denom = aa + ba - inter
    return inter / denom if denom > 0 else 0.0


@dataclass
class FloorRegion:
    name: str
    title_xy: tuple[float, float]
    bounds: Bounds


@dataclass
class SlabRecord:
    floor: str
    tag: str
    bind_method: str
    formula_type: str
    length_or_area_m: float | None
    breadth_m: float | None
    thickness_m: float
    concrete_m3: float | None
    shuttering_m2: float | None
    poly_layer: str | None
    poly_area_m2: float | None
    tag_x: float
    tag_y: float
    bind_distance_m: float | None = None
    review_flags: list[str] = field(default_factory=list)
    needs_review: bool = False


def _finalize_slab_records(records: list[SlabRecord]) -> list[SlabRecord]:
    return [with_slab_review(r) for r in records]


def _title_is_floor_plan(text: str) -> bool:
    su = text.upper()
    if any(tok in su for tok in _EXCLUDE_TOKENS):
        return False
    has_floor = any(tok in su for tok in _FLOOR_TOKENS)
    has_plan = any(tok in su for tok in _PLAN_TOKENS)
    return has_floor and has_plan


def _all_tag_points(doc: Drawing) -> list[tuple[float, float]]:
    msp = doc.modelspace()
    pts: list[tuple[float, float]] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(raw).strip().upper()
        if _TAG_RE.fullmatch(s):
            ins = e.dxf.insert
            pts.append((float(ins.x), float(ins.y)))
    return pts


def _count_tags_near(
    tag_points: list[tuple[float, float]],
    cx: float,
    cy: float,
    radius_mm: float,
) -> int:
    return sum(
        1
        for (x, y) in tag_points
        if abs(x - cx) <= radius_mm and abs(y - cy) <= radius_mm
    )


def _bounds_from_tags(
    tag_points: list[tuple[float, float]],
    cx: float,
    cy: float,
    radius_mm: float,
    margin_mm: float,
) -> Bounds:
    near = [
        (x, y)
        for (x, y) in tag_points
        if abs(x - cx) <= radius_mm and abs(y - cy) <= radius_mm
    ]
    if not near:
        return Bounds(cx - margin_mm, cy - margin_mm, cx + margin_mm, cy + margin_mm)
    xs = [p[0] for p in near]
    ys = [p[1] for p in near]
    return Bounds(min(xs), min(ys), max(xs), max(ys)).expand(margin_mm)


# Two floor titles closer than this are treated as the same title block.
_TITLE_MERGE_DIST_MM = 8_000.0


def discover_floor_titles(doc: Drawing) -> list[tuple[float, float, str]]:
    """Return deduped floor-plan titles as (x, y, name).

    A drawing may lay several floor plans side by side (Ground / First /
    Terrace / Bottom). Each gets its own title; we keep one entry per distinct
    floor so slabs can be split into per-floor tables. Duplicate title blocks
    (same text, or near-identical position) are merged.
    """
    msp = doc.modelspace()
    raw: list[tuple[float, float, str]] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        rawtxt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        text = _clean_title(rawtxt)
        if not text or not _title_is_floor_plan(text):
            continue
        ins = e.dxf.insert
        raw.append((float(ins.x), float(ins.y), text))

    # Merge titles with the same cleaned name, or sitting almost on top of each
    # other, into a single representative position (their average).
    merged: list[list] = []  # [sum_x, sum_y, count, name]
    for x, y, name in raw:
        hit = None
        for m in merged:
            same_name = m[3].upper() == name.upper()
            close = math.hypot(x - m[0] / m[2], y - m[1] / m[2]) < _TITLE_MERGE_DIST_MM
            if same_name or close:
                hit = m
                break
        if hit is None:
            merged.append([x, y, 1, name])
        else:
            hit[0] += x
            hit[1] += y
            hit[2] += 1
    return [(m[0] / m[2], m[1] / m[2], m[3]) for m in merged]


def _title_instances(doc: Drawing, predicate) -> list[tuple[float, float, str]]:
    """Return every (x, y, cleaned-text) title instance matching predicate (un-merged)."""
    msp = doc.modelspace()
    out: list[tuple[float, float, str]] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        rawtxt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        text = _clean_title(rawtxt)
        if text and predicate(text):
            ins = e.dxf.insert
            out.append((float(ins.x), float(ins.y), text))
    return out


# Substrings that mark a top-level "working drawing" block header (e.g. a sheet
# split into SLAB WORKING DWG vs BEAM WORKING DWG side by side).
_WORKING_BLOCK_TOKENS = ("WORKING DWG", "WORKING DRG", "WORKING DRAWING")


def _drawing_bounds(doc: Drawing) -> Bounds:
    msp = doc.modelspace()
    xs: list[float] = []
    ys: list[float] = []
    for e in msp:
        t = e.dxftype()
        if t in ("TEXT", "MTEXT"):
            ins = e.dxf.insert
            xs.append(float(ins.x))
            ys.append(float(ins.y))
        elif t == "LWPOLYLINE":
            for v in e.get_points("xy"):
                xs.append(float(v[0]))
                ys.append(float(v[1]))
    if not xs:
        return Bounds(-1e9, -1e9, 1e9, 1e9)
    return Bounds(min(xs), min(ys), max(xs), max(ys)).expand(2_000.0)


def _nearest_title_index(
    x: float, y: float, titles: list[tuple[float, float, str]]
) -> int:
    best_i = 0
    best_d = float("inf")
    for i, (tx, ty, _name) in enumerate(titles):
        d = math.hypot(x - tx, y - ty)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i


def _poly_bbox(p: SlabPolygon) -> tuple[float, float, float, float]:
    xs = [pt[0] for pt in p.points]
    ys = [pt[1] for pt in p.points]
    return min(xs), min(ys), max(xs), max(ys)


def _bbox_gap(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    """Shortest distance between two axis-aligned bounding boxes (0 if overlapping)."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def _cluster_polys(
    polys: list[SlabPolygon], link_mm: float
) -> list[list[SlabPolygon]]:
    """Group polygons into spatially-connected regions (one per plan on the sheet).

    Two polygons join the same region if their bounding boxes are within
    ``link_mm``. Within a floor plan, panels touch (gap ~0); separate plans are
    divided by a much larger gutter, so each plan becomes its own cluster.
    """
    n = len(polys)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    boxes = [_poly_bbox(p) for p in polys]
    for i in range(n):
        for j in range(i + 1, n):
            if _bbox_gap(boxes[i], boxes[j]) <= link_mm:
                union(i, j)

    groups: dict[int, list[SlabPolygon]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(polys[i])
    return list(groups.values())


def _region_link_mm(polys: list[SlabPolygon]) -> float:
    """Adaptive cluster-link distance: a few panel-widths, never tiny/huge."""
    if not polys:
        return 6_000.0
    areas = sorted(p.area_m2 for p in polys)
    median_m2 = areas[len(areas) // 2]
    typical_width_mm = math.sqrt(max(median_m2, 1.0)) * 1000.0
    return min(max(2.5 * typical_width_mm, 6_000.0), 20_000.0)


def _assign_by_region(
    all_polys: list[SlabPolygon],
    all_tags: list[SlabTag],
    titles: list[tuple[float, float, str]],
) -> tuple[dict[int, list[SlabTag]], dict[int, list[SlabPolygon]]]:
    """Assign panels/tags to floors by region, not by raw nearest-title point.

    Each connected cluster of panels (one plan) is mapped *as a whole* to its
    nearest title, so a single plan is never split across two floor tables when
    a neighbouring title happens to sit closer to part of it.
    """
    tags_by_floor: dict[int, list[SlabTag]] = {i: [] for i in range(len(titles))}
    polys_by_floor: dict[int, list[SlabPolygon]] = {i: [] for i in range(len(titles))}

    if not all_polys:
        for t in all_tags:
            tags_by_floor[_nearest_title_index(t.x, t.y, titles)].append(t)
        return tags_by_floor, polys_by_floor

    clusters = _cluster_polys(all_polys, _region_link_mm(all_polys))
    cluster_boxes: list[tuple[float, float, float, float]] = []
    cluster_floor: list[int] = []
    for cl in clusters:
        cx = sum(p.centroid[0] for p in cl) / len(cl)
        cy = sum(p.centroid[1] for p in cl) / len(cl)
        fi = _nearest_title_index(cx, cy, titles)
        cluster_floor.append(fi)
        polys_by_floor[fi].extend(cl)
        boxes = [_poly_bbox(p) for p in cl]
        cluster_boxes.append(
            (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
        )

    # Tags follow the region whose panel-cluster bbox they fall in (or nearest).
    for t in all_tags:
        best_ci = 0
        best_d = float("inf")
        for ci, box in enumerate(cluster_boxes):
            inside = box[0] <= t.x <= box[2] and box[1] <= t.y <= box[3]
            d = 0.0 if inside else _bbox_gap(box, (t.x, t.y, t.x, t.y))
            if d < best_d:
                best_d = d
                best_ci = ci
        tags_by_floor[cluster_floor[best_ci]].append(t)

    return tags_by_floor, polys_by_floor


# A tag is never bound to an outline whose edge is farther than this from it.
MAX_BIND_DIST_M = 8.0


def _bind_floor_tags(
    tags: list[SlabTag],
    polygons: list[SlabPolygon],
) -> dict[int, TagBinding]:
    """Bind every tag to its own closest outline via global 1:1 assignment.

    Each polygon belongs to exactly one tag and vice versa. We minimise the
    total tag->outline distance (0 when the tag sits inside the outline) so a
    tag can never be pushed onto a far-away leftover polygon, which previously
    scrambled which slab a tag label described.
    """
    bindings: dict[int, TagBinding] = {
        i: TagBinding(
            tag=t.tag, tag_xy=(t.x, t.y), polygon=None, bind_method="unbound",
            bind_distance_m=None,
        )
        for i, t in enumerate(tags)
    }
    if not tags or not polygons:
        return bindings

    # cost[i][j] = distance (m) from tag i to polygon j (0 if tag inside j).
    cost = [
        [
            point_to_polygon_distance(t.x, t.y, p.points) / 1000.0
            for p in polygons
        ]
        for t in tags
    ]

    pairs = _assign_min_cost(cost)
    for i, j in pairs:
        dist_m = cost[i][j]
        if dist_m > MAX_BIND_DIST_M:
            continue  # leave unbound rather than mislabel a far outline
        t = tags[i]
        poly = polygons[j]
        inside = point_in_polygon(t.x, t.y, poly.points)
        bindings[i] = TagBinding(
            tag=t.tag,
            tag_xy=(t.x, t.y),
            polygon=poly,
            bind_method="point_inside" if inside else "nearest",
            bind_distance_m=round(dist_m, 3),
        )
    return bindings


# LLM fallback binding may reach beyond the deterministic cap, but only up to
# MAX_LLM_BIND_DIST_M. Web/CLI: auto-apply <= MAX_BIND_DIST_M; confirm up to
# MAX_LLM_BIND_DIST_M.
_MAX_LLM_BIND_CANDIDATES = 6
MAX_LLM_BIND_DIST_M = 15.0


def _llm_bind_unbound(
    tags: list[SlabTag],
    polygons: list[SlabPolygon],
    bindings: dict[int, TagBinding],
    *,
    floor: str = "",
    responder=None,
    confirmer=None,
) -> list[dict]:
    """Suggest an outline for tags the geometry binder left unbound, via DeepSeek.

    Python computes every candidate's distance and area; the LLM only chooses
    which candidate id, gated by confidence + user confirmation. Accepted
    choices mutate ``bindings`` in place. Returns a per-tag decision log. No-op
    without a key, unbound tags, or candidate polygons.
    """
    from . import deepseek_client as ds

    if not ds.is_configured():
        return []
    unbound_idx = [i for i, b in bindings.items() if b.polygon is None]
    if not unbound_idx or not polygons:
        return []
    used = {b.polygon.handle for b in bindings.values() if b.polygon is not None}
    log: list[dict] = []
    for i in unbound_idx:
        t = tags[i]
        scored: list[tuple[float, SlabPolygon]] = []
        for p in polygons:
            if p.handle in used or not is_viable_slab_polygon(p):
                continue
            d = point_to_polygon_distance(t.x, t.y, p.points) / 1000.0
            if d <= MAX_LLM_BIND_DIST_M:
                scored.append((d, p))
        scored.sort(key=lambda x: x[0])
        scored = scored[:_MAX_LLM_BIND_CANDIDATES]
        if not scored:
            continue
        ids = [f"P{k}" for k in range(len(scored))]
        cand_details = [
            {
                "id": ids[k],
                "distance_m": round(d, 3),
                "area_m2": round(p.area_m2, 3),
                "layer": p.layer,
            }
            for k, (d, p) in enumerate(scored)
        ]
        lines = [
            f"{c['id']}: distance={c['distance_m']:.2f} m, "
            f"area={c['area_m2']:.2f} m2, layer={c['layer']}"
            for c in cand_details
        ]
        context = (
            "A slab tag could not be bound to any outline by geometry. Pick the "
            "outline this tag most likely labels, preferring a small distance and "
            "a plausible slab area. Candidates:\n" + "\n".join(lines)
        )
        sugg = ds.suggest_mapping(
            item_description=f"Slab tag {t.tag} (geometry-unbound)",
            candidates=ids,
            context=context,
        )
        chosen_d = scored[ids.index(sugg.value)][0] if sugg.value in ids else None
        auto_eligible = (
            chosen_d is not None
            and chosen_d <= MAX_BIND_DIST_M
            and not sugg.needs_confirmation
        )
        proposal = {
            "floor": floor,
            "tag": t.tag,
            "suggested": sugg.value,
            "confidence": round(sugg.confidence, 3),
            "rationale": sugg.rationale,
            "distance_m": round(chosen_d, 3) if chosen_d is not None else None,
            "candidates": cand_details,
            "auto_eligible": auto_eligible,
        }
        choice: str | None = None
        if sugg.value in ids and chosen_d is not None and chosen_d <= MAX_LLM_BIND_DIST_M:
            if responder is not None and hasattr(responder, "confirm_binding"):
                if responder.confirm_binding(floor, t.tag, proposal):
                    choice = sugg.value
            else:
                choice = ds.resolve(
                    sugg,
                    confirmer=confirmer,
                    auto_accept_high_confidence=auto_eligible,
                )
                if choice not in ids:
                    choice = None
        entry: dict = {
            "tag": t.tag,
            "floor": floor,
            "candidates": len(scored),
            "suggested": sugg.value,
            "confidence": round(sugg.confidence, 3),
            "accepted": choice,
            "distance_m": proposal["distance_m"],
            "needs_review": bool(
                choice is None
                and sugg.value in ids
                and chosen_d is not None
                and chosen_d > MAX_BIND_DIST_M
            ),
        }
        if choice in ids:
            k = ids.index(choice)
            d, poly = scored[k]
            inside = point_in_polygon(t.x, t.y, poly.points)
            bindings[i] = TagBinding(
                tag=t.tag,
                tag_xy=(t.x, t.y),
                polygon=poly,
                bind_method="llm_inside" if inside else "llm_nearest",
                bind_distance_m=round(d, 3),
            )
            used.add(poly.handle)
            entry["bind_distance_m"] = round(d, 3)
            entry["auto_applied"] = auto_eligible
        log.append(entry)
    return log


def _assign_min_cost(cost: list[list[float]]) -> list[tuple[int, int]]:
    """Return (tag_idx, poly_idx) pairs minimising total cost (1:1)."""
    try:
        import numpy as np
        from scipy.optimize import linear_sum_assignment

        rows, cols = linear_sum_assignment(np.array(cost))
        return list(zip(rows.tolist(), cols.tolist()))
    except Exception:
        # Greedy global nearest-pair fallback (no scipy/numpy available).
        triples = sorted(
            (
                (cost[i][j], i, j)
                for i in range(len(cost))
                for j in range(len(cost[0]))
            ),
            key=lambda t: t[0],
        )
        used_i: set[int] = set()
        used_j: set[int] = set()
        out: list[tuple[int, int]] = []
        for _, i, j in triples:
            if i in used_i or j in used_j:
                continue
            used_i.add(i)
            used_j.add(j)
            out.append((i, j))
        return out


def _run_single_block_report(
    doc: Drawing,
    dxf_path: Path,
    output_xlsx: Path,
    all_tags: list[SlabTag],
    all_polys: list[SlabPolygon],
    *,
    title_filter: str,
    default_thickness_m: float,
    use_llm: bool = False,
    full_bounds: Bounds | None = None,
    llm_state: dict | None = None,
    responder=None,
) -> dict:
    """Measure only the drawing block headed by a title containing ``title_filter``.

    The sheet may place several working drawings side by side (e.g. SLAB WORKING
    DWG vs BEAM WORKING DWG). A tag/outline belongs to the kept block when its
    nearest kept-title anchor is at least as close as its nearest competing block
    header; everything else (the "additional plans") is dropped.
    """
    fl = title_filter.strip().upper()
    keep = _title_instances(doc, lambda t: fl in t.upper())
    if not keep:
        raise ValueError(
            f"No title containing {title_filter!r} found in {dxf_path.name}"
        )
    competitors = _title_instances(
        doc,
        lambda t: fl not in t.upper()
        and any(tok in t.upper() for tok in _WORKING_BLOCK_TOKENS),
    )

    def _belongs(x: float, y: float) -> bool:
        dk = min(math.hypot(x - kx, y - ky) for kx, ky, _ in keep)
        if not competitors:
            return True
        dc = min(math.hypot(x - cx, y - cy) for cx, cy, _ in competitors)
        return dk <= dc

    ftags = [t for t in all_tags if _belongs(t.x, t.y)]
    fpolys = [p for p in all_polys if _belongs(p.centroid[0], p.centroid[1])]
    name = keep[0][2]
    anchor = (
        sum(k[0] for k in keep) / len(keep),
        sum(k[1] for k in keep) / len(keep),
    )
    if responder is None:
        from .responders import ConsoleResponder

        responder = ConsoleResponder()
    thickness = _resolve_thickness(
        doc, full_bounds or _drawing_bounds(doc), anchor, name,
        default_thickness_m=default_thickness_m, use_llm=use_llm,
        state=llm_state if llm_state is not None else {}, responder=responder,
    )

    if ftags:
        frecords, conc, shut, bound, inside = _measure_tagged_floor(
            name, ftags, fpolys, thickness,
            use_llm=use_llm, llm_state=llm_state if llm_state is not None else {},
            responder=responder,
        )
        untagged = False
    else:
        viable = [p for p in fpolys if is_viable_slab_polygon(p)]
        if use_llm:
            frecords, conc, shut, bound, inside = _measure_manual_floor(
                doc, full_bounds or _drawing_bounds(doc), name, viable, thickness,
                responder=responder, llm_state=llm_state,
            )
        else:
            frecords, conc, shut, bound, inside = _measure_untagged_floor(
                name, viable, thickness
            )
        untagged = True

    diagnostics = [
        {
            "floor": name,
            "title_xy": [round(anchor[0], 1), round(anchor[1], 1)],
            "thickness_m": thickness,
            "untagged_estimation": untagged,
            "polygons_total": len(fpolys),
            "polygons_viable": len([p for p in fpolys if is_viable_slab_polygon(p)]),
            "tag_instances": len(ftags),
            "tags_unique": len({t.tag for t in ftags}),
            "slabs_in_table": len(frecords),
            "bound": bound,
            "bound_inside": inside,
            "unbound": len(frecords) - bound,
            "concrete_m3": round(conc, 3),
            "shuttering_m2": round(shut, 3),
        }
    ]
    _write_report_xlsx(output_xlsx, frecords, diagnostics)
    diag_path = output_xlsx.with_name(output_xlsx.stem + "_diagnostics.json")
    summary = {
        "dxf": str(dxf_path),
        "output_xlsx": str(output_xlsx),
        "title_filter": title_filter,
        "floors_detected": 1,
        "slabs_total": len(frecords),
        "slabs_bound": sum(1 for r in frecords if r.length_or_area_m is not None),
        "total_concrete_m3": round(conc, 3),
        "total_shuttering_m2": round(shut, 3),
        "review_items": sum(1 for r in frecords if r.needs_review),
        "floors": diagnostics,
    }
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


# A tag-like label: 1-3 letters then 1-3 digits (e.g. S1, B12, RS3, "S 4").
_SUSPECT_TAG_RE = re.compile(r"^[A-Za-z]{1,3}\s*\d{1,3}$")
# Layers whose tags are NOT slabs (beams, columns, identification, grids). A
# label here is a real element tag (e.g. beam B12), never a slab-tag typo.
_NON_SLAB_TAG_LAYER_TOKENS = (
    "BEAM", "COL", "IDEN", "GRID", "DIM", "DOOR", "WINDOW", "FOOT",
)
# A non-S prefix appearing at least this many times is a genuine tag namespace
# (e.g. beams B1..B59), not scattered typos - it must never be rewritten to S.
_COHERENT_SERIES_MIN = 4


def _collect_suspect_tag_labels(
    doc: Drawing, bounds: Bounds
) -> list[tuple[str, float, float, str]]:
    """Find tag-like labels in bounds that are NOT valid S-tags (likely typos).

    Returns (text, x, y, layer). These are candidates such as 'B1' written where
    the slab series uses an 'S' prefix - i.e. the engineer-typo case. Labels on
    beam/column/identification layers are excluded: a 'B12' on 'S-BEAM-IDEN' is
    a beam tag, not a slab-tag typo.
    """
    msp = doc.modelspace()
    out: list[tuple[str, float, float, str]] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        layer = e.dxf.layer
        if any(tok in (layer or "").upper() for tok in _NON_SLAB_TAG_LAYER_TOKENS):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(raw).strip()
        su = s.upper().replace(" ", "")
        if not _SUSPECT_TAG_RE.fullmatch(s.upper().strip()):
            continue
        if re.fullmatch(r"S\d{1,3}", su):  # already a valid slab tag
            continue
        ins = e.dxf.insert
        if not bounds.contains(ins.x, ins.y, margin=50_000):
            continue
        out.append((s.strip(), float(ins.x), float(ins.y), e.dxf.layer))
    return out


def _llm_normalize_tags(
    doc: Drawing,
    bounds: Bounds,
    existing_tags: list[SlabTag],
    *,
    responder,
) -> tuple[list[SlabTag], list[dict]]:
    """Optionally fix mistyped slab tags (e.g. B1 -> S1) using DeepSeek.

    Pure text/naming work: every suggestion goes through the confidence +
    human-confirmation gate, and corrected tags re-enter the normal geometry
    binding at their original position. No geometry/quantities are produced
    by the LLM. Falls back to ``existing_tags`` unchanged if the API key is
    missing or there are no suspect labels.
    """
    from . import deepseek_client as ds

    if not ds.is_configured():
        return existing_tags, []
    suspects = _collect_suspect_tag_labels(doc, bounds)
    if not suspects:
        return existing_tags, []

    # Drop any non-S prefix that forms a coherent series (e.g. 59x 'B'): that is
    # a real tag namespace (beams/columns), not scattered slab-tag typos.
    def _prefix(text: str) -> str:
        m = re.match(r"^([A-Za-z]{1,3})", text.upper())
        return m.group(1) if m else ""

    prefix_counts: Counter[str] = Counter(_prefix(s[0]) for s in suspects)
    series_prefixes = {p for p, n in prefix_counts.items() if n >= _COHERENT_SERIES_MIN}
    suspects = [s for s in suspects if _prefix(s[0]) not in series_prefixes]
    if not suspects:
        return existing_tags, []

    # Valid S-tag namespace = S<n> for every number seen on real and suspect tags.
    nums: set[int] = set()
    for t in existing_tags:
        m = re.fullmatch(r"S(\d{1,3})", t.tag)
        if m:
            nums.add(int(m.group(1)))
    for txt, *_rest in suspects:
        m = re.search(r"(\d{1,3})", txt)
        if m:
            nums.add(int(m.group(1)))
    valid_namespace = [f"S{n}" for n in sorted(nums)]
    if not valid_namespace:
        return existing_tags, []

    context = (
        "This label sits inside a slab framing/working plan. Real slab tags in "
        "this drawing use the 'S' prefix (S1, S2, ...). A label with a different "
        "prefix is likely an engineer typo for the same-numbered slab tag."
    )
    corrections: list[dict] = []
    added: list[SlabTag] = []
    decided: dict[str, str | None] = {}
    for txt, x, y, layer in suspects:
        key = txt.upper()
        if key not in decided:
            sugg = ds.correct_tag(txt, valid_namespace, context)
            corrected = None
            if sugg.value:
                auto = not sugg.needs_confirmation
                if responder.confirm_tag(
                    txt, sugg.value, sugg.confidence, sugg.rationale, auto
                ):
                    corrected = sugg.value
                    corrections.append(
                        {
                            "from": txt,
                            "to": corrected,
                            "confidence": round(sugg.confidence, 3),
                            "auto_applied": auto,
                        }
                    )
            decided[key] = corrected
        corrected = decided[key]
        if corrected:
            added.append(SlabTag(tag=corrected, x=x, y=y, layer=layer))
    return existing_tags + added, corrections


# Note tokens that may hint at slab thickness / material when no explicit
# "###mm THK" note exists - used only to give the LLM context for an assumption.
_THK_HINT_TOKENS = (
    "SLAB", "THK", "THICK", "DEPTH", "RCC", "GRADE", "DECK", "PT ", "POST TENS",
)


def _gather_thickness_context(doc: Drawing, bounds: Bounds, *, max_notes: int = 20) -> str:
    """Collect drawing notes that might hint at slab thickness, for the LLM."""
    msp = doc.modelspace()
    notes: list[str] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(raw).strip()
        if len(s) < 4:
            continue
        if not any(tok in s.upper() for tok in _THK_HINT_TOKENS):
            continue
        ins = e.dxf.insert
        if not bounds.contains(ins.x, ins.y, margin=50_000):
            continue
        if s not in notes:
            notes.append(s)
        if len(notes) >= max_notes:
            break
    if not notes:
        return "No slab thickness or material notes were found in the drawing."
    return "Notes found in the drawing:\n- " + "\n- ".join(notes)


def _parse_mm(text: str | None) -> int | None:
    """Parse a thickness in mm from free text ('150 mm', '0.15 m', '150')."""
    if not text:
        return None
    s = str(text).lower()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    val = float(m.group(1))
    if "mm" in s:
        mm = val
    elif re.search(r"\bm\b|metre|meter", s) and val < 5:
        mm = val * 1000.0
    elif val < 5:  # bare small number is almost certainly metres (0.15)
        mm = val * 1000.0
    else:
        mm = val
    mm_i = int(round(mm))
    return mm_i if 50 <= mm_i <= 600 else None


def _resolve_thickness(
    doc: Drawing,
    bounds: Bounds,
    anchor_xy: tuple[float, float],
    floor_name: str,
    *,
    default_thickness_m: float,
    use_llm: bool,
    state: dict,
    responder,
) -> float:
    """Thickness from the DXF note, else an LLM assumption decided by ``responder``.

    Deterministic note always wins. The assumption path runs only when
    ``use_llm`` is set, a key is configured, and no note exists. The LLM
    suggestion is computed once and reused across note-less floors (one API
    call), but the responder still decides the final value per floor.
    """
    note = thickness_near_title(doc, anchor_xy)
    if note is not None:
        return note
    if not use_llm:
        return default_thickness_m
    from . import deepseek_client as ds

    if not ds.is_configured():
        return default_thickness_m

    if "thk_sugg" not in state:
        context = _gather_thickness_context(doc, bounds)
        sugg = ds.propose_assumption(
            question=(
                "No slab thickness is noted. What single slab thickness in "
                "millimetres should be assumed for RCC slab quantity estimation?"
            ),
            context=context,
        )
        state["thk_sugg"] = (
            _parse_mm(sugg.value),
            float(sugg.confidence),
            sugg.rationale,
        )
    suggested_mm, conf, rationale = state["thk_sugg"]

    thk_mm = responder.thickness(
        floor_name, suggested_mm, conf, rationale, default_thickness_m * 1000.0
    )
    state.setdefault("assumptions", []).append(
        {
            "type": "slab_thickness",
            "floor": floor_name,
            "suggested_mm": suggested_mm,
            "confidence": round(conf, 3) if conf is not None else None,
            "rationale": rationale,
            "final_mm": int(round(thk_mm)),
        }
    )
    return thk_mm / 1000.0


def run_dxf_only_report(
    dxf_path: Path,
    output_xlsx: Path,
    *,
    default_thickness_m: float = DEFAULT_THICKNESS_M,
    margin_mm: float = DEFAULT_MARGIN_MM,
    title_filter: str | None = None,
    use_llm: bool = False,
    reconstruct_panels: bool = False,
    frame_layers: set[str] | None = None,
    snap_tol_mm: float = 50.0,
    responder=None,
) -> dict:
    """Extract and measure every slab from a DXF with no workbook input.

    Splits the drawing into per-floor regions (e.g. Ground / First / Terrace /
    Bottom) by assigning every slab tag and outline to its nearest floor title,
    then produces one estimation table per floor.

    When ``title_filter`` is given, only the drawing block headed by a title
    containing that text is processed (e.g. "SLAB WORKING DWG"); all other plans
    in the sheet are ignored. The result is a single estimation table.

    When ``use_llm`` is True and a DeepSeek API key is configured, mistyped slab
    tags (e.g. 'B1' where the series is 'S') are normalised via the LLM before
    binding, with a confidence + confirmation gate. Geometry stays deterministic.
    """
    if responder is None:
        from .responders import ConsoleResponder

        responder = ConsoleResponder()

    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.readfile(dxf_path)

    full = _drawing_bounds(doc)
    all_tags = extract_tags_in_viewport_by_names(doc, full, None)
    llm_tag_corrections: list[dict] = []
    if use_llm:
        all_tags, llm_tag_corrections = _llm_normalize_tags(
            doc, full, all_tags, responder=responder
        )
    if reconstruct_panels:
        # Drawings whose slabs are an open framing-line web (no closed panels):
        # rebuild panels by polygonising the line network (requires shapely).
        from .panelize import reconstruct_panels as _reconstruct

        all_polys = _reconstruct(
            doc, full,
            frame_layers=frame_layers,
            max_area_m2=MAX_SLAB_AREA_M2,
            snap_tol_mm=snap_tol_mm,
        )
    else:
        layers = _detect_poly_layers(doc, full)
        all_polys = extract_slab_polygons(doc, full, candidate_layers=layers)
        all_polys = [
            p
            for p in all_polys
            if not _is_non_slab_layer(p.layer) and p.area_m2 <= MAX_SLAB_AREA_M2
        ]

    # Shared across floors: caches a user-confirmed thickness + logs assumptions.
    llm_state: dict = {}

    if title_filter:
        summary = _run_single_block_report(
            doc, dxf_path, output_xlsx, all_tags, all_polys,
            title_filter=title_filter, default_thickness_m=default_thickness_m,
            use_llm=use_llm, full_bounds=full, llm_state=llm_state,
            responder=responder,
        )
        summary["llm_tag_corrections"] = llm_tag_corrections
        summary["llm_assumptions"] = llm_state.get("assumptions", [])
        summary["llm_bindings"] = llm_state.get("bindings", [])
        summary["unbound_estimates"] = llm_state.get("unbound_estimates", [])
        summary["manual_entries"] = llm_state.get("manual_entries", [])
        return summary

    titles = discover_floor_titles(doc)

    if not titles:
        # No floor titles: treat the whole drawing as one region.
        if all_tags:
            cx = sum(t.x for t in all_tags) / len(all_tags)
            cy = sum(t.y for t in all_tags) / len(all_tags)
        else:
            cx, cy = (full.xmin + full.xmax) / 2, (full.ymin + full.ymax) / 2
        titles = [(cx, cy, "ALL SLABS")]

    # Assign each tag and outline to a floor. With reconstructed panels the
    # plans are large framing webs whose titles sit at an edge, so we cluster
    # panels into plan regions and map each region as a whole to its nearest
    # title. Otherwise keep the simple nearest-title point assignment.
    if reconstruct_panels:
        tags_by_floor, polys_by_floor = _assign_by_region(all_polys, all_tags, titles)
    else:
        tags_by_floor = {i: [] for i in range(len(titles))}
        polys_by_floor = {i: [] for i in range(len(titles))}
        for t in all_tags:
            tags_by_floor[_nearest_title_index(t.x, t.y, titles)].append(t)
        for p in all_polys:
            polys_by_floor[
                _nearest_title_index(p.centroid[0], p.centroid[1], titles)
            ].append(p)

    records: list[SlabRecord] = []
    diagnostics: list[dict] = []

    for fi, (tx, ty, name) in enumerate(titles):
        thickness = _resolve_thickness(
            doc, full, (tx, ty), name,
            default_thickness_m=default_thickness_m, use_llm=use_llm,
            state=llm_state, responder=responder,
        )
        ftags = tags_by_floor[fi]
        fpolys = polys_by_floor[fi]
        viable = [p for p in fpolys if is_viable_slab_polygon(p)]

        if ftags:
            frecords, conc, shut, bound, inside = _measure_tagged_floor(
                name, ftags, fpolys, thickness,
                use_llm=use_llm, llm_state=llm_state, responder=responder,
            )
            untagged = False
        elif use_llm:
            # No slab tags (e.g. a beam-only Ground plan): ask the user to enter
            # the slab area(s); falls back to detected outlines on empty input.
            frecords, conc, shut, bound, inside = _measure_manual_floor(
                doc, full, name, viable, thickness,
                responder=responder, llm_state=llm_state,
            )
            untagged = True
        else:
            # No slab tags: estimate every viable slab outline, auto-numbered.
            frecords, conc, shut, bound, inside = _measure_untagged_floor(
                name, viable, thickness
            )
            untagged = True

        records.extend(frecords)
        diagnostics.append(
            {
                "floor": name,
                "title_xy": [round(tx, 1), round(ty, 1)],
                "thickness_m": thickness,
                "untagged_estimation": untagged,
                "polygons_total": len(fpolys),
                "polygons_viable": len(viable),
                "tag_instances": len(ftags),
                "tags_unique": len({t.tag for t in ftags}),
                "slabs_in_table": len(frecords),
                "bound": bound,
                "bound_inside": inside,
                "unbound": len(frecords) - bound,
                "orphan_outlines": sum(
                    1 for r in frecords if r.bind_method == "orphan_outline"
                ),
                "concrete_m3": round(conc, 3),
                "shuttering_m2": round(shut, 3),
            }
        )

    _write_report_xlsx(output_xlsx, records, diagnostics)
    diag_path = output_xlsx.with_name(output_xlsx.stem + "_diagnostics.json")
    total_conc = sum(r.concrete_m3 or 0.0 for r in records)
    total_shut = sum(r.shuttering_m2 or 0.0 for r in records)
    review_count = sum(1 for r in records if r.needs_review)
    summary = {
        "dxf": str(dxf_path),
        "output_xlsx": str(output_xlsx),
        "floors_detected": len(titles),
        "slabs_total": len(records),
        "slabs_bound": sum(1 for r in records if r.length_or_area_m is not None),
        "total_concrete_m3": round(total_conc, 3),
        "total_shuttering_m2": round(total_shut, 3),
        "review_items": review_count,
        "floors": diagnostics,
        "llm_tag_corrections": llm_tag_corrections,
        "llm_assumptions": llm_state.get("assumptions", []),
        "llm_bindings": llm_state.get("bindings", []),
        "unbound_estimates": llm_state.get("unbound_estimates", []),
        "orphan_panels": llm_state.get("orphan_panels", []),
        "manual_entries": llm_state.get("manual_entries", []),
    }
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def _slab_sort_key(tag: str) -> tuple[int, str]:
    m = re.search(r"(\d+)", tag)
    return (int(m.group(1)) if m else 10**9, tag)


def _gap_llm_enabled(use_llm: bool, responder) -> bool:
    """True when gap-filling (unbound / orphan) may call the API."""
    if not use_llm:
        return False
    if responder is None:
        return True
    return responder.enable_gap_llm()


def _measure_tagged_floor(
    floor: str,
    tags: list[SlabTag],
    polys: list[SlabPolygon],
    thickness: float,
    *,
    use_llm: bool = False,
    llm_state: dict | None = None,
    responder=None,
) -> tuple[list[SlabRecord], float, float, int, int]:
    bindings = _bind_floor_tags(tags, polys)
    gap_llm = _gap_llm_enabled(use_llm, responder)
    if gap_llm:
        from .unbound_fill import has_free_outline_candidates

        if has_free_outline_candidates(bindings, polys):
            binds_log = _llm_bind_unbound(
                tags, polys, bindings, floor=floor, responder=responder
            )
            if binds_log and llm_state is not None:
                llm_state.setdefault("bindings", []).extend(
                    {**b, "floor": floor} for b in binds_log
                )
    out: list[SlabRecord] = []
    conc = shut = 0.0
    bound = inside = 0
    for i, tag in enumerate(tags):
        b = bindings[i]
        m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
        if b.polygon is not None:
            bound += 1
        if b.bind_method == "point_inside":
            inside += 1
        conc += m.concrete_qty or 0.0
        shut += m.shuttering_qty or 0.0
        out.append(
            SlabRecord(
                floor=floor,
                tag=tag.tag,
                bind_method=b.bind_method,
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
                bind_distance_m=b.bind_distance_m,
            )
        )
    unbound_before = sum(1 for r in out if r.concrete_m3 is None)
    if unbound_before:
        from .unbound_fill import fill_unbound_slabs

        ec, es, nf = fill_unbound_slabs(
            floor,
            tags,
            polys,
            out,
            bindings,
            thickness,
            use_llm=gap_llm,
            llm_state=llm_state,
            responder=responder,
        )
        conc += ec
        shut += es
        bound += nf

    from .orphan_fill import collect_orphan_polygons, measure_orphan_slabs

    orphans = collect_orphan_polygons(bindings, polys)
    if orphans:
        orec, oc, os, ob = measure_orphan_slabs(
            floor,
            orphans,
            tags,
            out,
            thickness,
            use_llm=use_llm,
            llm_state=llm_state,
            responder=responder,
        )
        out.extend(orec)
        conc += oc
        shut += os
        bound += ob

    out.sort(key=lambda r: _slab_sort_key(r.tag))
    return _finalize_slab_records(out), conc, shut, bound, inside


def _measure_untagged_floor(
    floor: str,
    viable_polys: list[SlabPolygon],
    thickness: float,
) -> tuple[list[SlabRecord], float, float, int, int]:
    """Estimate slabs for a floor with no S-tags from its viable outlines."""
    out: list[SlabRecord] = []
    conc = shut = 0.0
    ordered = sorted(viable_polys, key=lambda p: (-p.centroid[1], p.centroid[0]))
    for idx, poly in enumerate(ordered, start=1):
        b = TagBinding(
            tag=f"U{idx}",
            tag_xy=poly.centroid,
            polygon=poly,
            bind_method="untagged_outline",
            bind_distance_m=0.0,
        )
        m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
        conc += m.concrete_qty or 0.0
        shut += m.shuttering_qty or 0.0
        out.append(
            SlabRecord(
                floor=floor,
                tag=b.tag,
                bind_method=b.bind_method,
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
    return _finalize_slab_records(out), conc, shut, len(out), 0


def _parse_area_input(text: str) -> list[tuple[float, float | None, float | None]]:
    """Parse manual slab input -> list of (area_m2, L, B).

    Accepts panels 'LxB' (metres, comma-separated, e.g. '10x12, 8x6') and/or
    bare total areas in m2 (e.g. '120'). Mixed entries are allowed.
    """
    out: list[tuple[float, float | None, float | None]] = []
    for part in (p.strip().lower() for p in text.split(",")):
        if not part:
            continue
        mxb = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x*]\s*(\d+(?:\.\d+)?)", part)
        if mxb:
            length, breadth = float(mxb.group(1)), float(mxb.group(2))
            out.append((length * breadth, length, breadth))
            continue
        mnum = re.fullmatch(r"(\d+(?:\.\d+)?)", part)
        if mnum:
            out.append((float(mnum.group(1)), None, None))
    return out


def _measure_manual_floor(
    doc: Drawing,
    bounds: Bounds,
    floor: str,
    viable_polys: list[SlabPolygon],
    thickness: float,
    *,
    responder,
    llm_state: dict | None = None,
) -> tuple[list[SlabRecord], float, float, int, int]:
    """For a floor with no slab tags, let the user input slab area(s).

    The LLM only offers guidance (and the already-resolved thickness); the slab
    AREA is supplied by the user via ``responder`` - it is never fabricated by
    the model. An empty response keeps the deterministic detected-outline estimate.
    """
    guidance = ""
    from . import deepseek_client as ds

    if ds.is_configured():
        try:
            sugg = ds.propose_assumption(
                question=(
                    f"Floor '{floor}' is a framing plan showing beams/columns but "
                    "no tagged slab panels. How should its slab concrete be "
                    "estimated, and what should the user measure/enter?"
                ),
                context=_gather_thickness_context(doc, bounds),
            )
            if sugg.rationale:
                guidance = f"  Guidance (DeepSeek): {sugg.rationale}\n"
        except Exception:
            guidance = ""

    detected_area = sum(p.area_m2 for p in viable_polys)
    ans = responder.manual_area(floor, detected_area, len(viable_polys), guidance)
    panels = _parse_area_input(ans or "")
    if not panels:
        return _measure_untagged_floor(floor, viable_polys, thickness)

    out: list[SlabRecord] = []
    conc = shut = 0.0
    for idx, (area, length, breadth) in enumerate(panels, start=1):
        concrete = area * thickness
        # Soffit + edge formwork when L,B known; soffit only for a bare area.
        if length is not None and breadth is not None:
            shutter = area + 2.0 * (length + breadth) * thickness
            formula = "manual_LxB"
        else:
            shutter = area
            formula = "manual_area"
        conc += concrete
        shut += shutter
        out.append(
            SlabRecord(
                floor=floor,
                tag=f"M{idx}",
                bind_method="manual_input",
                formula_type=formula,
                length_or_area_m=round(length if length is not None else area, 3),
                breadth_m=round(breadth, 3) if breadth is not None else None,
                thickness_m=thickness,
                concrete_m3=round(concrete, 3),
                shuttering_m2=round(shutter, 3),
                poly_layer=None,
                poly_area_m2=round(area, 3),
                tag_x=0.0,
                tag_y=0.0,
            )
        )
    if llm_state is not None:
        llm_state.setdefault("manual_entries", []).append(
            {"floor": floor, "panels": len(out), "area_m2": round(sum(p[0] for p in panels), 3),
             "thickness_m": thickness}
        )
    return _finalize_slab_records(out), conc, shut, len(out), 0


_SLAB_HEADERS = [
    "Tag",
    "Bind Method",
    "Formula",
    "Length/Area (m)",
    "Breadth (m)",
    "Thickness (m)",
    "Concrete (m3)",
    "Shuttering (m2)",
    "Poly Layer",
    "Poly Area CAD (m2)",
    "Tag X",
    "Tag Y",
    "Review",
    "Notes",
]
_INVALID_SHEET_CHARS = re.compile(r"[\\/?*\[\]:]")
_REVIEW_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")


def _floor_sheet_name(floor: str, used: set[str]) -> str:
    """Build a short, unique, Excel-safe worksheet name for a floor."""
    su = floor.upper()
    if "GROUND" in su:
        base = "Ground Floor"
    elif "FIRST" in su:
        base = "First Floor"
    elif "SECOND" in su:
        base = "Second Floor"
    elif "TERRACE" in su:
        base = "Terrace"
    elif "OHT" in su or "BOTTOM" in su or "SHR" in su:
        base = "Bottom Level"
    elif "ROOF" in su:
        base = "Roof"
    else:
        base = _INVALID_SHEET_CHARS.sub(" ", floor).strip()
    base = base[:28] if base else "Floor"
    name = base
    n = 2
    while name in used:
        name = f"{base[:27]} {n}"
        n += 1
    used.add(name)
    return name


def _r2(x: float | None) -> float | None:
    """Round a display value to 2 dp (mm/cm-level precision for a BOQ)."""
    return round(x, 2) if x is not None else None


def _review_notes(flags: list[str]) -> str:
    return "; ".join(flags)


def _append_slab_review_sheet(wb: Workbook, records: list[SlabRecord]) -> None:
    flagged = [r for r in records if r.needs_review]
    if not flagged:
        return
    ws = wb.create_sheet("Review")
    ws.append(["Slab line items flagged for manual review"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append([])
    ws.append(
        [
            "Floor",
            "Tag",
            "Bind Method",
            "Concrete (m3)",
            "Review",
            "Notes",
        ]
    )
    for c in range(1, 7):
        ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
    for r in flagged:
        ws.append(
            [
                r.floor,
                r.tag,
                r.bind_method,
                _r2(r.concrete_m3),
                "Yes",
                _review_notes(r.review_flags),
            ]
        )
        row = ws.max_row
        for c in range(1, 7):
            ws.cell(row=row, column=c).fill = _REVIEW_FILL


def _write_report_xlsx(
    output_xlsx: Path,
    records: list[SlabRecord],
    diagnostics: list[dict],
) -> None:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"

    grand_conc = round(sum(r.concrete_m3 or 0.0 for r in records), 2)
    grand_shut = round(sum(r.shuttering_m2 or 0.0 for r in records), 2)
    review_count = sum(1 for r in records if r.needs_review)

    summary.append(["DXF-only Slab Estimation - Per Floor Summary"])
    summary["A1"].font = Font(bold=True, size=13)
    summary.append([])
    summary.append(
        [
            "Floor",
            "Thickness (m)",
            "Slabs",
            "Tags Detected",
            "Bound Inside",
            "Estimation",
            "Concrete (m3)",
            "Shuttering (m2)",
        ]
    )
    for c in range(1, 9):
        summary.cell(row=summary.max_row, column=c).font = Font(bold=True)
    for d in diagnostics:
        summary.append(
            [
                d["floor"],
                _r2(d["thickness_m"]),
                d.get("slabs_in_table", d.get("tag_instances")),
                d["tag_instances"],
                d["bound_inside"],
                "untagged outlines" if d.get("untagged_estimation") else "by tag",
                _r2(d.get("concrete_m3")),
                _r2(d.get("shuttering_m2")),
            ]
        )
    summary.append([])
    summary.append(
        ["TOTAL", None, len(records), None, None, None, grand_conc, grand_shut]
    )
    for c in range(1, 9):
        summary.cell(row=summary.max_row, column=c).font = Font(bold=True)
    if review_count:
        summary.append([])
        summary.append([f"Review items: {review_count} (see Review sheet)"])
        summary["A{}".format(summary.max_row)].font = Font(bold=True)

    # One estimation table per floor.
    used_names: set[str] = set()
    by_floor: dict[str, list[SlabRecord]] = {}
    floor_order: list[str] = []
    for r in records:
        if r.floor not in by_floor:
            by_floor[r.floor] = []
            floor_order.append(r.floor)
        by_floor[r.floor].append(r)

    diag_by_floor = {d["floor"]: d for d in diagnostics}
    for floor in floor_order:
        frecords = by_floor[floor]
        ws = wb.create_sheet(_floor_sheet_name(floor, used_names))
        ws.append([floor])
        ws["A1"].font = Font(bold=True, size=12)
        d = diag_by_floor.get(floor, {})
        if d.get("untagged_estimation"):
            ws.append(
                ["NOTE: no S-tags on this floor; slabs auto-detected from outlines"]
            )
        ws.append([])
        ws.append(_SLAB_HEADERS)
        for c in range(1, len(_SLAB_HEADERS) + 1):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
        for r in frecords:
            ws.append(
                [
                    r.tag,
                    r.bind_method,
                    r.formula_type,
                    _r2(r.length_or_area_m),
                    _r2(r.breadth_m),
                    _r2(r.thickness_m),
                    _r2(r.concrete_m3),
                    _r2(r.shuttering_m2),
                    r.poly_layer,
                    _r2(r.poly_area_m2),
                    _r2(r.tag_x),
                    _r2(r.tag_y),
                    "Yes" if r.needs_review else "",
                    _review_notes(r.review_flags),
                ]
            )
            if r.needs_review:
                row = ws.max_row
                for c in range(1, len(_SLAB_HEADERS) + 1):
                    ws.cell(row=row, column=c).fill = _REVIEW_FILL
        f_conc = round(sum(r.concrete_m3 or 0.0 for r in frecords), 2)
        f_shut = round(sum(r.shuttering_m2 or 0.0 for r in frecords), 2)
        ws.append([])
        ws.append(
            ["TOTAL", f"{len(frecords)} slabs", None, None, None, None, f_conc, f_shut]
        )
        for c in range(1, len(_SLAB_HEADERS) + 1):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)

    _append_slab_review_sheet(wb, records)

    wb.save(output_xlsx)
