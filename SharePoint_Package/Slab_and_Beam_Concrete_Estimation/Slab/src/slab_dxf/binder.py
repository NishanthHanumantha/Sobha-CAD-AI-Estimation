from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Protocol

import ezdxf
from ezdxf.document import Drawing

from .geometry import (
    Bounds,
    SlabPolygon,
    is_viable_slab_polygon,
    point_in_polygon,
)
from .viewport import FloorViewport, _clean_text

# Project-specific slab boundary layers seen across different drawings.
DEFAULT_SLAB_POLY_LAYERS = frozenset(
    {
        "CHANGES",
        "AREAS",
        "HATCH",
        "S-FLOOR",
        "S_FRAMES",
        "S-FRAMES",
    }
)
MIN_SLAB_AREA_M2 = 0.25
MIN_MATCH_AREA_M2 = 2.0
# Real slab outlines are usually >= ~5 m²; smaller closed polys are beam caps / labels.
MIN_PRIMARY_SLAB_AREA_M2 = 5.0
PLAN_POOL_MARGIN_MM = 350_000.0
# Tags farther than this from the floor title are treated as schedule/table (not on-plan).
SCHEDULE_TAG_OFFSET_MM = 180_000.0
# Tags on this project DXF are often offset from slab polylines (schedule vs plan).
MAX_CENTROID_DIST_M = 450.0
MAX_PLAN_MAP_DIST_M = 200.0
# Fallback beam/column closed polylines — stricter than frame layers.
FALLBACK_MIN_AREA_M2 = 2.5
FALLBACK_MAX_AREA_M2 = 600.0
FALLBACK_MIN_RECTANGULARITY = 0.38
HYBRID_MAX_DIMENSION_FIT_M = 0.75
HYBRID_MAX_RELATIVE_FIT = 0.12


def _canonical_tag(tag: str) -> str:
    """Normalize workbook/DXF tag variants like S12-PL -> S12."""
    return re.sub(r"-PL$", "", tag.strip().upper())


def _tag_aliases(tag: str) -> set[str]:
    base = _canonical_tag(tag)
    return {base, f"{base}-PL"}


@dataclass
class SlabTag:
    tag: str
    x: float
    y: float
    layer: str


@dataclass
class TagBinding:
    tag: str
    tag_xy: tuple[float, float]
    polygon: SlabPolygon | None
    bind_method: str
    bind_distance_m: float | None


def extract_slab_polygons(
    doc: Drawing,
    bounds: Bounds,
    candidate_layers: set[str] | None = None,
) -> list[SlabPolygon]:
    msp = doc.modelspace()
    polys: list[SlabPolygon] = []
    layers = candidate_layers or _detect_poly_layers(doc, bounds)

    poly_types = ("LWPOLYLINE", "POLYLINE")
    for e in msp:
        if e.dxftype() not in poly_types:
            continue
        if e.dxf.layer not in layers:
            continue
        closed = e.closed if e.dxftype() == "LWPOLYLINE" else e.is_closed
        if not closed:
            continue
        if e.dxftype() == "LWPOLYLINE":
            pts = [(v[0], v[1]) for v in e.get_points("xy")]
        else:
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
        if len(pts) < 3:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) < bounds.xmin or min(xs) > bounds.xmax:
            continue
        if max(ys) < bounds.ymin or min(ys) > bounds.ymax:
            continue
        area_m2 = abs(
            sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1]
                - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
        ) / 2.0 / 1_000_000.0
        if area_m2 < 0.05 or area_m2 > 5000:
            continue
        polys.append(SlabPolygon.from_points(e.dxf.handle, e.dxf.layer, pts))

    return polys


def _detect_poly_layers(doc: Drawing, bounds: Bounds) -> set[str]:
    """Detect candidate slab polyline layers for the current viewport.

    Uses known defaults first, but falls back to frequent closed-poly layers so
    new projects with different layer naming can still run.
    """
    msp = doc.modelspace()
    hit = Counter()
    fallback = Counter()
    for e in msp:
        if e.dxftype() != "LWPOLYLINE" or not e.closed:
            continue
        pts = [(v[0], v[1]) for v in e.get_points("xy")]
        if len(pts) < 3:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) < bounds.xmin or min(xs) > bounds.xmax:
            continue
        if max(ys) < bounds.ymin or min(ys) > bounds.ymax:
            continue
        area_m2 = abs(
            sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1]
                - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
        ) / 2.0 / 1_000_000.0
        if not (0.05 <= area_m2 <= 5000):
            continue
        layer = str(e.dxf.layer)
        if layer in DEFAULT_SLAB_POLY_LAYERS:
            hit[layer] += 1
        fallback[layer] += 1

    large_layers: set[str] = set()
    layer_max_area: dict[str, float] = {}
    for e in msp:
        if e.dxftype() != "LWPOLYLINE" or not e.closed:
            continue
        pts = [(v[0], v[1]) for v in e.get_points("xy")]
        if len(pts) < 3:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) < bounds.xmin or min(xs) > bounds.xmax:
            continue
        if max(ys) < bounds.ymin or min(ys) > bounds.ymax:
            continue
        area_m2 = abs(
            sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1]
                - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
        ) / 2.0 / 1_000_000.0
        layer = str(e.dxf.layer)
        layer_max_area[layer] = max(layer_max_area.get(layer, 0.0), area_m2)
    for layer, max_a in layer_max_area.items():
        if max_a >= MIN_PRIMARY_SLAB_AREA_M2:
            large_layers.add(layer)

    out = set(hit.keys()) if hit else set()
    out.update(large_layers)
    if out:
        return out
    return {k for k, _ in fallback.most_common(6)} if fallback else set(DEFAULT_SLAB_POLY_LAYERS)


def extract_plan_slab_polygons(
    doc: Drawing,
    title_xy: tuple[float, float],
    *,
    margin_mm: float = PLAN_POOL_MARGIN_MM,
    candidate_layers: set[str] | None = None,
    include_hatch: bool = True,
) -> list[SlabPolygon]:
    """Closed polylines on the framing plan near the floor title (not the tag schedule)."""
    tx, ty = title_xy
    bounds = Bounds(tx - margin_mm, ty - margin_mm, tx + margin_mm, ty + margin_mm)
    layers = candidate_layers or _detect_poly_layers(doc, bounds)
    polys = extract_slab_polygons(doc, bounds, candidate_layers=layers)
    if include_hatch:
        from .cad_extras import extract_hatch_polygons

        hatch = extract_hatch_polygons(doc, bounds)
        polys = _merge_polygons(polys, hatch)
    return polys


def _merge_polygons(*pools: list[SlabPolygon]) -> list[SlabPolygon]:
    merged: dict[str, SlabPolygon] = {}
    for pool in pools:
        for p in pool:
            merged[p.handle] = p
    return list(merged.values())


def tag_schedule_centroid(
    tags: list[SlabTag],
    title_xy: tuple[float, float],
) -> tuple[float, float] | None:
    schedule = [t for t in tags if _is_schedule_tag(t, title_xy)]
    if not schedule:
        return None
    return (
        sum(t.x for t in schedule) / len(schedule),
        sum(t.y for t in schedule) / len(schedule),
    )


def _is_schedule_tag(cand: SlabTag, title_xy: tuple[float, float]) -> bool:
    return math.hypot(cand.x - title_xy[0], cand.y - title_xy[1]) > SCHEDULE_TAG_OFFSET_MM


def _map_schedule_xy_to_plan(
    cand: SlabTag,
    schedule_center: tuple[float, float],
    plan_center: tuple[float, float],
) -> tuple[float, float]:
    return (
        plan_center[0] + cand.x - schedule_center[0],
        plan_center[1] + cand.y - schedule_center[1],
    )


def _pick_plan_polygon_mapped(
    cand: SlabTag,
    plan_polys: list[SlabPolygon],
    used: set[str],
    schedule_center: tuple[float, float],
    plan_center: tuple[float, float],
) -> tuple[SlabPolygon | None, str, float | None]:
    """Associate a schedule-table tag with a plan-view slab by relative position."""
    large = [
        p
        for p in plan_polys
        if p.handle not in used
        and p.area_m2 >= MIN_PRIMARY_SLAB_AREA_M2
        and is_viable_slab_polygon(p)
    ]
    if not large:
        return None, "unbound", None
    mx, my = _map_schedule_xy_to_plan(cand, schedule_center, plan_center)
    best: SlabPolygon | None = None
    best_dist = float("inf")
    for poly in large:
        dist_m = math.hypot(poly.centroid[0] - mx, poly.centroid[1] - my) / 1000.0
        if dist_m > MAX_PLAN_MAP_DIST_M:
            continue
        score = dist_m - math.log(poly.area_m2 + 1.0) * 2.0
        if score < best_dist:
            best_dist = score
            best = poly
    if best is None:
        return None, "unbound", None
    dist_m = math.hypot(best.centroid[0] - mx, best.centroid[1] - my) / 1000.0
    return best, "plan_mapped", round(dist_m, 3)


def extract_tags_in_viewport(doc: Drawing, bounds: Bounds) -> list[SlabTag]:
    return extract_tags_in_viewport_by_names(doc, bounds, None)


def extract_tags_in_viewport_by_names(
    doc: Drawing,
    bounds: Bounds,
    allowed_tag_names: set[str] | None,
) -> list[SlabTag]:
    msp = doc.modelspace()
    tags: list[SlabTag] = []
    allowed = {t.strip().upper() for t in (allowed_tag_names or set())}
    allowed_expanded: set[str] = set()
    for t in allowed:
        allowed_expanded.update(_tag_aliases(t))
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt).strip()
        su = s.upper()
        if allowed:
            if su not in allowed_expanded:
                continue
        elif not re.fullmatch(r"S\d{1,3}", su):
            continue
        ins = e.dxf.insert
        if not bounds.contains(ins.x, ins.y, margin=50_000):
            continue
        tags.append(SlabTag(tag=su, x=ins.x, y=ins.y, layer=e.dxf.layer))
    return tags


_PRIMARY_SLAB_LAYERS = frozenset({"S_FRAMES", "S-FRAMES", "S-FLOOR", "CHANGES", "AREAS", "HATCH"})


def _layer_bind_penalty(layer: str) -> float:
    su = layer.upper()
    if su in _PRIMARY_SLAB_LAYERS:
        return 0.0
    if su in ("S-BEAM-IDEN", "S-COLS"):
        return 18.0
    return 6.0


def _score_tag_poly(tag: SlabTag, poly: SlabPolygon, inside: bool, dist_m: float) -> float:
    if poly.area_m2 < MIN_SLAB_AREA_M2:
        return 1e6
    if not is_viable_slab_polygon(poly):
        if poly.area_m2 < MIN_PRIMARY_SLAB_AREA_M2:
            return 500.0 + (MIN_PRIMARY_SLAB_AREA_M2 - poly.area_m2) * 80.0 + dist_m
        return 400.0 + dist_m
    area_bonus = -math.log(poly.area_m2 + 1.0) * 6.0
    layer_penalty = _layer_bind_penalty(poly.layer)
    if inside:
        return dist_m * 0.25 + area_bonus + layer_penalty
    return dist_m + 12.0 + area_bonus + layer_penalty


def _pick_polygon_for_tag(
    cand: SlabTag,
    polygons: list[SlabPolygon],
    used: set[str],
    *,
    plan_polys: list[SlabPolygon] | None = None,
    title_xy: tuple[float, float] | None = None,
    schedule_center: tuple[float, float] | None = None,
    probe_xy: tuple[float, float] | None = None,
) -> tuple[SlabPolygon | None, str, float | None]:
    """Choose slab polygon: prefer large plan outlines; map schedule tags to plan."""
    on_schedule = (
        title_xy is not None
        and schedule_center is not None
        and _is_schedule_tag(cand, title_xy)
    )
    px, py = probe_xy if probe_xy is not None else (cand.x, cand.y)
    probe = SlabTag(tag=cand.tag, x=px, y=py, layer=cand.layer)
    if (
        plan_polys
        and title_xy is not None
        and schedule_center is not None
        and on_schedule
        and probe_xy is None
    ):
        mapped = _pick_plan_polygon_mapped(
            cand, plan_polys, used, schedule_center, title_xy
        )
        if mapped[0] is not None:
            return mapped

    containing = [
        p
        for p in polygons
        if p.handle not in used
        and p.area_m2 >= MIN_PRIMARY_SLAB_AREA_M2
        and point_in_polygon(probe.x, probe.y, p.points)
    ]
    if containing:
        poly = max(containing, key=lambda p: p.area_m2)
        dist_m = (
            math.hypot(poly.centroid[0] - probe.x, poly.centroid[1] - probe.y) / 1000.0
        )
        method = "point_inside"
        if probe_xy and title_xy and on_schedule:
            method = "leader_anchor"
        return poly, method, round(dist_m, 3)

    pool = [
        p
        for p in polygons
        if p.handle not in used
        and p.area_m2 >= MIN_PRIMARY_SLAB_AREA_M2
        and is_viable_slab_polygon(p)
    ]
    if not pool:
        pool = [
            p
            for p in polygons
            if p.handle not in used and p.area_m2 >= MIN_MATCH_AREA_M2
        ]
    if not pool:
        pool = [p for p in polygons if p.handle not in used and p.area_m2 >= MIN_SLAB_AREA_M2]

    best: SlabPolygon | None = None
    best_score = float("inf")
    best_dist: float | None = None
    for poly in pool:
        dist_m = math.hypot(poly.centroid[0] - probe.x, poly.centroid[1] - probe.y) / 1000.0
        if dist_m > MAX_CENTROID_DIST_M:
            continue
        score = _score_tag_poly(probe, poly, inside=False, dist_m=dist_m)
        if score < best_score:
            best_score = score
            best = poly
            best_dist = round(dist_m, 3)
    if best is not None and best.area_m2 >= MIN_PRIMARY_SLAB_AREA_M2:
        return best, "nearest_large", best_dist

    if plan_polys and title_xy is not None and schedule_center is not None:
        return _pick_plan_polygon_mapped(
            cand, plan_polys, used, schedule_center, title_xy
        )
    if best is not None:
        return best, "nearest_small", best_dist
    return None, "unbound", None


class _RowTag(Protocol):
    sheet_row: int
    tag: str


class _RowDims(_RowTag, Protocol):
    formula_type: str
    length_or_area: float
    breadth_or_perimeter: float | None


def filter_fallback_slab_polygons(polygons: list[SlabPolygon]) -> list[SlabPolygon]:
    """Drop beam slivers and oversized column caps from fallback layer pools."""
    out: list[SlabPolygon] = []
    for p in polygons:
        if p.area_m2 < FALLBACK_MIN_AREA_M2 or p.area_m2 > FALLBACK_MAX_AREA_M2:
            continue
        bbox_area = p.length_m * p.breadth_m
        if bbox_area <= 0:
            continue
        if p.area_m2 / bbox_area < FALLBACK_MIN_RECTANGULARITY:
            continue
        out.append(p)
    return out


def _dimension_fit_m(poly: SlabPolygon, row: _RowDims) -> float:
    if row.formula_type == "AREA":
        return abs(poly.area_m2 - row.length_or_area)
    if row.breadth_or_perimeter is not None:
        return min(
            abs(poly.length_m - row.length_or_area)
            + abs(poly.breadth_m - row.breadth_or_perimeter),
            abs(poly.breadth_m - row.length_or_area)
            + abs(poly.length_m - row.breadth_or_perimeter),
        )
    return abs(poly.area_m2 - row.length_or_area)


def _relative_dimension_fit(poly: SlabPolygon, row: _RowDims) -> float:
    """Max relative error vs workbook L/B or area (0–1 scale)."""
    if row.formula_type == "AREA":
        exp = row.length_or_area
        if exp <= 0:
            return 1.0
        return abs(poly.area_m2 - exp) / exp
    if row.breadth_or_perimeter is not None and row.length_or_area > 0:
        e1 = (
            abs(poly.length_m - row.length_or_area) / row.length_or_area
            + abs(poly.breadth_m - row.breadth_or_perimeter)
            / max(row.breadth_or_perimeter, 1e-6)
        ) / 2.0
        e2 = (
            abs(poly.breadth_m - row.length_or_area) / row.length_or_area
            + abs(poly.length_m - row.breadth_or_perimeter)
            / max(row.breadth_or_perimeter, 1e-6)
        ) / 2.0
        return min(e1, e2)
    exp = row.length_or_area
    if exp <= 0:
        return 1.0
    return abs(poly.area_m2 - exp) / exp


def _pick_polygon_hybrid_for_row(
    cand: SlabTag,
    polygons: list[SlabPolygon],
    used: set[str],
    row: _RowDims,
    *,
    max_dimension_fit_m: float = HYBRID_MAX_DIMENSION_FIT_M,
) -> tuple[SlabPolygon | None, str, float | None]:
    best: SlabPolygon | None = None
    best_score = float("inf")
    best_dist: float | None = None
    best_method = "unbound"

    for poly in polygons:
        if poly.handle in used:
            continue
        inside = point_in_polygon(cand.x, cand.y, poly.points)
        dist_m = math.hypot(poly.centroid[0] - cand.x, poly.centroid[1] - cand.y) / 1000.0
        if not inside and dist_m > MAX_CENTROID_DIST_M:
            continue
        fit = _dimension_fit_m(poly, row)
        if fit > max_dimension_fit_m:
            continue
        if _relative_dimension_fit(poly, row) > HYBRID_MAX_RELATIVE_FIT:
            continue
        score = dist_m * 0.25 + fit * 12.0 + _layer_bind_penalty(poly.layer)
        if inside:
            score -= 8.0
        if score < best_score:
            best_score = score
            best = poly
            best_dist = round(dist_m, 3)
            best_method = "dimension_match" if fit < 0.35 else "dimension_match_soft"

    if best is not None:
        return best, best_method, best_dist
    return None, "unbound", None


def bind_rows_cad_only(
    rows: list[_RowTag],
    polygons: list[SlabPolygon],
    tag_instances: list[SlabTag],
    *,
    anchor_xy: tuple[float, float] | None = None,
    used_handles: set[str] | None = None,
    enforce_unique: bool = True,
    plan_polys: list[SlabPolygon] | None = None,
    schedule_center: tuple[float, float] | None = None,
    tag_anchor_map: dict[tuple[str, int, int], tuple[float, float]] | None = None,
) -> dict[int, TagBinding]:
    """Bind one workbook row per CAD tag instance (handles duplicate tag names)."""
    used = used_handles if used_handles is not None else set()
    bindings: dict[int, TagBinding] = {}
    sched_ctr = schedule_center
    if sched_ctr is None and anchor_xy is not None:
        sched_ctr = tag_schedule_centroid(tag_instances, anchor_xy)

    rows_by_tag: dict[str, list[_RowTag]] = defaultdict(list)
    for row in rows:
        rows_by_tag[_canonical_tag(row.tag)].append(row)
    for tag_rows in rows_by_tag.values():
        tag_rows.sort(key=lambda r: r.sheet_row)

    instances_by_tag: dict[str, list[SlabTag]] = defaultdict(list)
    for t in tag_instances:
        instances_by_tag[_canonical_tag(t.tag)].append(t)
    if anchor_xy is not None:
        for insts in instances_by_tag.values():
            insts.sort(
                key=lambda t: (t.x - anchor_xy[0]) ** 2 + (t.y - anchor_xy[1]) ** 2
            )

    for tag, tag_rows in rows_by_tag.items():
        insts = instances_by_tag.get(tag, [])
        for i, row in enumerate(tag_rows):
            if i >= len(insts):
                bindings[row.sheet_row] = TagBinding(
                    row.tag, (0.0, 0.0), None, "tag_missing", None
                )
                continue
            cand = insts[i]
            tkey = (cand.tag, int(round(cand.x)), int(round(cand.y)))
            probe_xy = tag_anchor_map.get(tkey) if tag_anchor_map else None
            poly, method, dist_m = _pick_polygon_for_tag(
                cand,
                polygons,
                used if enforce_unique else set(),
                plan_polys=plan_polys,
                title_xy=anchor_xy,
                schedule_center=sched_ctr,
                probe_xy=probe_xy,
            )
            if poly is not None and enforce_unique:
                used.add(poly.handle)
            bindings[row.sheet_row] = TagBinding(
                tag=row.tag,
                tag_xy=(cand.x, cand.y),
                polygon=poly,
                bind_method=method,
                bind_distance_m=dist_m,
            )
    return bindings


def bind_rows_hybrid(
    rows: list[_RowDims],
    polygons: list[SlabPolygon],
    tag_instances: list[SlabTag],
    *,
    anchor_xy: tuple[float, float] | None = None,
    used_handles: set[str] | None = None,
    used_tag_xy: set[tuple[str, int, int]] | None = None,
    max_dimension_fit_m: float = HYBRID_MAX_DIMENSION_FIT_M,
) -> dict[int, TagBinding]:
    """Per-row bind using workbook L×B / area hints (pass 2 for unbound rows)."""
    used = used_handles if used_handles is not None else set()
    consumed = used_tag_xy if used_tag_xy is not None else set()
    bindings: dict[int, TagBinding] = {}

    rows_by_tag: dict[str, list[_RowDims]] = defaultdict(list)
    for row in rows:
        rows_by_tag[_canonical_tag(row.tag)].append(row)
    for tag_rows in rows_by_tag.values():
        tag_rows.sort(key=lambda r: r.sheet_row)

    instances_by_tag: dict[str, list[SlabTag]] = defaultdict(list)
    for t in tag_instances:
        key = (_canonical_tag(t.tag), int(round(t.x)), int(round(t.y)))
        if key in consumed:
            continue
        instances_by_tag[_canonical_tag(t.tag)].append(t)
    if anchor_xy is not None:
        for insts in instances_by_tag.values():
            insts.sort(
                key=lambda t: (t.x - anchor_xy[0]) ** 2 + (t.y - anchor_xy[1]) ** 2
            )

    for tag, tag_rows in rows_by_tag.items():
        insts = instances_by_tag.get(tag, [])
        for i, row in enumerate(tag_rows):
            if i >= len(insts):
                bindings[row.sheet_row] = TagBinding(
                    row.tag, (0.0, 0.0), None, "tag_missing", None
                )
                continue
            cand = insts[i]
            poly, method, dist_m = _pick_polygon_hybrid_for_row(
                cand,
                polygons,
                used,
                row,
                max_dimension_fit_m=max_dimension_fit_m,
            )
            if poly is not None:
                used.add(poly.handle)
            bindings[row.sheet_row] = TagBinding(
                tag=row.tag,
                tag_xy=(cand.x, cand.y),
                polygon=poly,
                bind_method=method,
                bind_distance_m=dist_m,
            )
    return bindings


def bind_tags_cad_only(
    doc: Drawing,
    viewport: FloorViewport,
    tag_names: list[str],
    anchor_xy: tuple[float, float] | None = None,
    used_handles: set[str] | None = None,
    candidate_layers: set[str] | None = None,
    enforce_unique: bool = True,
    polygon_pool: list[SlabPolygon] | None = None,
) -> dict[str, TagBinding]:
    """Bind slab tags to polygons using geometry only (no workbook dimensions)."""
    if polygon_pool is not None:
        polygons = polygon_pool
    else:
        polygons = extract_slab_polygons(
            doc, viewport.bounds, candidate_layers=candidate_layers
        )
    all_tags = extract_tags_in_viewport_by_names(doc, viewport.bounds, set(tag_names))
    used = used_handles if used_handles is not None else set()

    by_name: dict[str, list[SlabTag]] = {}
    for t in all_tags:
        by_name.setdefault(t.tag, []).append(t)
        canon = _canonical_tag(t.tag)
        if canon != t.tag:
            by_name.setdefault(canon, []).append(t)

    if anchor_xy is None and tag_names:
        pts: list[tuple[float, float]] = []
        for name in tag_names:
            for t in by_name.get(name, []):
                pts.append((t.x, t.y))
        if pts:
            anchor_xy = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    bindings: dict[str, TagBinding] = {}

    for name in tag_names:
        candidates = by_name.get(name, [])
        if not candidates:
            candidates = by_name.get(_canonical_tag(name), [])
        if not candidates:
            bindings[name] = TagBinding(name, (0.0, 0.0), None, "tag_missing", None)
            continue

        if anchor_xy is not None and len(candidates) > 1:
            candidates = sorted(
                candidates,
                key=lambda t: (t.x - anchor_xy[0]) ** 2 + (t.y - anchor_xy[1]) ** 2,
            )

        best_binding: TagBinding | None = None
        best_rank: tuple[int, float, float] | None = None

        for cand in candidates:
            poly, method, dist_m = _pick_polygon_for_tag(cand, polygons, used)
            if poly is None:
                continue
            rank = (
                0 if method == "point_inside" else 1,
                -(poly.area_m2),
                dist_m or 0.0,
            )
            if best_rank is None or rank < best_rank:
                best_rank = rank
                best_binding = TagBinding(
                    tag=name,
                    tag_xy=(cand.x, cand.y),
                    polygon=poly,
                    bind_method=method,
                    bind_distance_m=dist_m,
                )

        if best_binding is None:
            best_binding = TagBinding(
                name, (candidates[0].x, candidates[0].y), None, "unbound", None
            )
        elif best_binding.polygon is not None and enforce_unique:
            used.add(best_binding.polygon.handle)

        bindings[name] = best_binding

    return bindings


def bind_workbook_tags(
    doc: Drawing,
    viewport: FloorViewport,
    workbook_tags: list[str],
    workbook_lookup: dict | None = None,
    *,
    cad_only: bool = True,
    used_handles: set[str] | None = None,
    anchor_xy: tuple[float, float] | None = None,
    candidate_layers: set[str] | None = None,
    enforce_unique: bool = True,
) -> dict[str, TagBinding]:
    if cad_only:
        return bind_tags_cad_only(
            doc,
            viewport,
            workbook_tags,
            anchor_xy=anchor_xy,
            used_handles=used_handles,
            candidate_layers=candidate_layers,
            enforce_unique=enforce_unique,
        )

    # Legacy hybrid binding (workbook dimension hints) — kept for comparison runs
    from .workbook import WorkbookSlabRow

    polygons = extract_slab_polygons(doc, viewport.bounds, candidate_layers=candidate_layers)
    all_tags = extract_tags_in_viewport_by_names(doc, viewport.bounds, set(workbook_tags))
    by_name: dict[str, list[SlabTag]] = {}
    for t in all_tags:
        by_name.setdefault(t.tag, []).append(t)
        canon = _canonical_tag(t.tag)
        if canon != t.tag:
            by_name.setdefault(canon, []).append(t)
    wb_by_tag: dict[str, WorkbookSlabRow] = workbook_lookup or {}
    used = used_handles if used_handles is not None else set()
    bindings: dict[str, TagBinding] = {}

    if anchor_xy is None and workbook_tags:
        pts = []
        for name in workbook_tags:
            for t in by_name.get(name, []):
                pts.append((t.x, t.y))
        if pts:
            anchor_xy = (
                sum(p[0] for p in pts) / len(pts),
                sum(p[1] for p in pts) / len(pts),
            )

    pool = [p for p in polygons if p.area_m2 >= MIN_MATCH_AREA_M2] or list(polygons)

    for name in workbook_tags:
        candidates = by_name.get(name, [])
        if not candidates:
            candidates = by_name.get(_canonical_tag(name), [])
        if not candidates:
            bindings[name] = TagBinding(name, (0.0, 0.0), None, "tag_missing", None)
            continue
        if anchor_xy is not None and len(candidates) > 1:
            candidates = sorted(
                candidates,
                key=lambda t: (t.x - anchor_xy[0]) ** 2 + (t.y - anchor_xy[1]) ** 2,
            )
        wb_row = wb_by_tag.get(name)
        best_binding: TagBinding | None = None
        best_score = float("inf")

        for cand in candidates:
            for candidate_poly in pool:
                if enforce_unique and candidate_poly.handle in used:
                    continue
                inside = point_in_polygon(cand.x, cand.y, candidate_poly.points)
                d_m = (
                    math.hypot(
                        candidate_poly.centroid[0] - cand.x,
                        candidate_poly.centroid[1] - cand.y,
                    )
                    / 1000.0
                )
                if not inside and d_m > MAX_CENTROID_DIST_M:
                    continue
                fit = 0.0
                if wb_row is not None:
                    if wb_row.formula_type == "AREA":
                        fit = abs(candidate_poly.area_m2 - wb_row.length_or_area)
                    elif wb_row.breadth_or_perimeter is not None:
                        fit = min(
                            abs(candidate_poly.length_m - wb_row.length_or_area)
                            + abs(
                                candidate_poly.breadth_m - wb_row.breadth_or_perimeter
                            ),
                            abs(candidate_poly.breadth_m - wb_row.length_or_area)
                            + abs(
                                candidate_poly.length_m - wb_row.breadth_or_perimeter
                            ),
                        )
                score = d_m * 0.25 + fit * 12.0
                if inside:
                    score -= 8.0
                if score < best_score:
                    best_score = score
                    best_binding = TagBinding(
                        name,
                        (cand.x, cand.y),
                        candidate_poly,
                        "dimension_match",
                        round(d_m, 3),
                    )

        if best_binding is None:
            poly, method, dist_m = _pick_polygon_for_tag(
                candidates[0], polygons, used if enforce_unique else set()
            )
            if poly is not None:
                best_binding = TagBinding(
                    name,
                    (candidates[0].x, candidates[0].y),
                    poly,
                    method,
                    dist_m,
                )
            else:
                best_binding = TagBinding(
                    name,
                    (candidates[0].x, candidates[0].y),
                    None,
                    "unbound",
                    None,
                )
        elif best_binding.polygon is not None and enforce_unique:
            used.add(best_binding.polygon.handle)
        bindings[name] = best_binding
    return bindings
