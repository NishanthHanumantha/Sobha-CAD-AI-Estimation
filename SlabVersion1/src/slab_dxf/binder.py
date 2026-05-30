from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

import ezdxf
from ezdxf.document import Drawing

from .geometry import Bounds, SlabPolygon, point_in_polygon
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
# Tags on this project DXF are often offset from slab polylines (schedule vs plan).
MAX_CENTROID_DIST_M = 450.0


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

    for e in msp:
        if e.dxftype() != "LWPOLYLINE":
            continue
        if e.dxf.layer not in layers:
            continue
        if not e.closed:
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

    if hit:
        return set(hit.keys())
    # Generic fallback: top closed-poly layers in viewport.
    return {k for k, _ in fallback.most_common(4)} if fallback else set(DEFAULT_SLAB_POLY_LAYERS)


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
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt).strip()
        su = s.upper()
        if allowed:
            if su not in allowed:
                continue
        elif not re.fullmatch(r"S\d{1,3}", su):
            continue
        ins = e.dxf.insert
        if not bounds.contains(ins.x, ins.y, margin=50_000):
            continue
        tags.append(SlabTag(tag=su, x=ins.x, y=ins.y, layer=e.dxf.layer))
    return tags


def _score_tag_poly(tag: SlabTag, poly: SlabPolygon, inside: bool, dist_m: float) -> float:
    if poly.area_m2 < MIN_SLAB_AREA_M2:
        return 1e6
    # Prefer larger slabs; inside beats outside; distance breaks ties.
    area_bonus = -math.log(poly.area_m2 + 1.0) * 4.0
    if inside:
        return dist_m * 0.25 + area_bonus
    return dist_m + 12.0 + area_bonus


def _pick_polygon_for_tag(
    cand: SlabTag,
    polygons: list[SlabPolygon],
    used: set[str],
) -> tuple[SlabPolygon | None, str, float | None]:
    """Choose slab polygon: largest containing poly, else nearest large poly."""
    containing = [
        p
        for p in polygons
        if p.handle not in used
        and p.area_m2 >= MIN_SLAB_AREA_M2
        and point_in_polygon(cand.x, cand.y, p.points)
    ]
    if containing:
        poly = max(containing, key=lambda p: p.area_m2)
        dist_m = (
            math.hypot(poly.centroid[0] - cand.x, poly.centroid[1] - cand.y) / 1000.0
        )
        return poly, "point_inside", round(dist_m, 3)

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
        dist_m = math.hypot(poly.centroid[0] - cand.x, poly.centroid[1] - cand.y) / 1000.0
        if dist_m > MAX_CENTROID_DIST_M:
            continue
        score = _score_tag_poly(cand, poly, inside=False, dist_m=dist_m)
        if score < best_score:
            best_score = score
            best = poly
            best_dist = round(dist_m, 3)
    if best is not None:
        return best, "nearest_large", best_dist
    return None, "unbound", None


def bind_tags_cad_only(
    doc: Drawing,
    viewport: FloorViewport,
    tag_names: list[str],
    anchor_xy: tuple[float, float] | None = None,
    used_handles: set[str] | None = None,
    candidate_layers: set[str] | None = None,
) -> dict[str, TagBinding]:
    """Bind slab tags to polygons using geometry only (no workbook dimensions)."""
    polygons = extract_slab_polygons(doc, viewport.bounds, candidate_layers=candidate_layers)
    all_tags = extract_tags_in_viewport_by_names(doc, viewport.bounds, set(tag_names))
    used = used_handles if used_handles is not None else set()

    by_name: dict[str, list[SlabTag]] = {}
    for t in all_tags:
        by_name.setdefault(t.tag, []).append(t)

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
        elif best_binding.polygon is not None:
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
) -> dict[str, TagBinding]:
    if cad_only:
        return bind_tags_cad_only(
            doc,
            viewport,
            workbook_tags,
            anchor_xy=anchor_xy,
            used_handles=used_handles,
            candidate_layers=candidate_layers,
        )

    # Legacy hybrid binding (workbook dimension hints) — kept for comparison runs
    from .workbook import WorkbookSlabRow

    polygons = extract_slab_polygons(doc, viewport.bounds, candidate_layers=candidate_layers)
    all_tags = extract_tags_in_viewport_by_names(doc, viewport.bounds, set(workbook_tags))
    by_name: dict[str, list[SlabTag]] = {}
    for t in all_tags:
        by_name.setdefault(t.tag, []).append(t)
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
                if candidate_poly.handle in used:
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
                candidates[0], polygons, used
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
        elif best_binding.polygon is not None:
            used.add(best_binding.polygon.handle)
        bindings[name] = best_binding
    return bindings
