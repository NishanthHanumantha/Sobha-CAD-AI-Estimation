from __future__ import annotations

import math
import re
from dataclasses import dataclass

from ezdxf.document import Drawing

from .binder import DEFAULT_SLAB_POLY_LAYERS, extract_slab_polygons, extract_tags_in_viewport_by_names
from .geometry import Bounds, SlabPolygon
from .viewport import FloorViewport, find_viewport


def _canonical_tag(tag: str) -> str:
    return re.sub(r"-PL$", "", tag.strip().upper())


def _tag_aliases(tag: str) -> set[str]:
    base = _canonical_tag(tag)
    return {base, f"{base}-PL"}


@dataclass
class FloorAnchor:
    section_id: str
    title_xy: tuple[float, float]
    viewport: FloorViewport


def build_floor_anchors(
    doc: Drawing,
    sections: list,
    *,
    margin_mm: float = 250_000.0,
) -> list[FloorAnchor]:
    anchors: list[FloorAnchor] = []
    for sec in sections:
        allowed: set[str] = set()
        for row in sec.rows:
            allowed.update(_tag_aliases(row.tag))
        vp = find_viewport(
            doc,
            section_id=sec.title,
            title_patterns=list(sec.viewport_patterns),
            exclude_substrings=list(sec.viewport_exclude),
            allowed_tags=allowed,
            margin_mm=margin_mm,
        )
        anchors.append(FloorAnchor(section_id=sec.title, title_xy=vp.title_xy, viewport=vp))
    return anchors


def _dist_mm(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def partition_polygons_by_floor(
    anchors: list[FloorAnchor],
    polygons: list[SlabPolygon],
) -> dict[str, list[SlabPolygon]]:
    by_floor: dict[str, list[SlabPolygon]] = {a.section_id: [] for a in anchors}
    if not anchors:
        return by_floor

    for poly in polygons:
        cx, cy = poly.centroid
        best = min(anchors, key=lambda a: _dist_mm((cx, cy), a.title_xy))
        by_floor[best.section_id].append(poly)
    return by_floor


def union_bounds(anchors: list[FloorAnchor], margin_mm: float = 200_000.0) -> Bounds:
    xs: list[float] = []
    ys: list[float] = []
    for a in anchors:
        xs.extend([a.title_xy[0] - margin_mm, a.title_xy[0] + margin_mm])
        ys.extend([a.title_xy[1] - margin_mm, a.title_xy[1] + margin_mm])
    return Bounds(min(xs), min(ys), max(xs), max(ys))


def extract_floor_partition_polys(
    doc: Drawing,
    anchors: list[FloorAnchor],
    candidate_layers: set[str] | None = None,
) -> dict[str, list[SlabPolygon]]:
    layers = candidate_layers or set(DEFAULT_SLAB_POLY_LAYERS)
    bounds = union_bounds(anchors)
    all_polys = extract_slab_polygons(doc, bounds, candidate_layers=layers)
    return partition_polygons_by_floor(anchors, all_polys)


def _floor_allows_tag(floor_allowed: set[str], tag: str) -> bool:
    canon = _canonical_tag(tag)
    return any(_canonical_tag(x) == canon for x in floor_allowed)


def partition_tags_by_floor(
    doc: Drawing,
    anchors: list[FloorAnchor],
    allowed_by_floor: dict[str, set[str]],
) -> dict[str, list]:
    """Assign CAD tag entities to the nearest floor anchor."""
    from .binder import SlabTag

    bounds = union_bounds(anchors)
    all_allowed: set[str] = set()
    for tags in allowed_by_floor.values():
        all_allowed.update(tags)
    all_tags = extract_tags_in_viewport_by_names(doc, bounds, all_allowed)
    by_floor: dict[str, list] = {a.section_id: [] for a in anchors}

    for t in all_tags:
        canon = _canonical_tag(t.tag)
        ranked = sorted(anchors, key=lambda a: _dist_mm((t.x, t.y), a.title_xy))
        for anchor in ranked:
            floor_allowed = allowed_by_floor.get(anchor.section_id, set())
            if _floor_allows_tag(floor_allowed, t.tag):
                by_floor[anchor.section_id].append(
                    SlabTag(tag=canon, x=t.x, y=t.y, layer=t.layer)
                )
                break
    return by_floor
