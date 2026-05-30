"""
Extra CAD geometry: HATCH boundaries, leader/line anchors, grid-based tag-to-slab association.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import ezdxf
from ezdxf.document import Drawing

from .geometry import Bounds, SlabPolygon, is_relaxed_slab_polygon, is_viable_slab_polygon
from .viewport import _clean_text

TAG_RE = re.compile(r"^S\d{1,3}(?:-PL)?$", re.IGNORECASE)
SCHEDULE_TAG_OFFSET_MM = 180_000.0
LEADER_TAG_ATTACH_MM = 80_000.0
LEADER_MIN_LENGTH_MM = 15_000.0
LEADER_MAX_LENGTH_MM = 600_000.0
LINE_LEADER_TAG_ATTACH_MM = 40_000.0
LINE_LEADER_MIN_LENGTH_MM = 20_000.0
HATCH_MIN_AREA_M2 = 3.0
GRID_MAX_DIST_M = 80.0
SCHEDULE_MAPPED_PROBE_MAX_MM = 150_000.0


def schedule_table_sort_key(xy: tuple[float, float]) -> tuple[float, float]:
    """Stable row order for schedule-table tag grids (top-to-bottom, left-to-right)."""
    return (round(xy[1] / 5000.0), round(xy[0] / 5000.0))


@dataclass
class TagAnchor:
    tag: str
    tag_xy: tuple[float, float]
    anchor_xy: tuple[float, float]
    source: str  # leader | line_leader | schedule_mapped | tag


def _poly_area_m2(pts: list[tuple[float, float]]) -> float:
    if len(pts) < 3:
        return 0.0
    return (
        abs(
            sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1]
                - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
        )
        / 2.0
        / 1_000_000.0
    )


def _path_to_points(path) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    try:
        if hasattr(path, "vertices"):
            for v in path.vertices:
                if hasattr(v, "__iter__") and len(v) >= 2:
                    pts.append((float(v[0]), float(v[1])))
                else:
                    pts.append((float(v.x), float(v.y)))
        elif hasattr(path, "get_points"):
            pts = [(float(p[0]), float(p[1])) for p in path.get_points()]
    except Exception:
        pass
    return pts


def extract_hatch_polygons(
    doc: Drawing,
    bounds: Bounds,
    *,
    min_area_m2: float = HATCH_MIN_AREA_M2,
) -> list[SlabPolygon]:
    """Closed boundaries from HATCH entities (when slabs are hatched)."""
    msp = doc.modelspace()
    polys: list[SlabPolygon] = []
    seen: set[str] = set()
    for e in msp.query("HATCH"):
        try:
            for path in e.paths:
                pts = _path_to_points(path)
                if len(pts) < 3:
                    continue
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                if max(xs) < bounds.xmin or min(xs) > bounds.xmax:
                    continue
                if max(ys) < bounds.ymin or min(ys) > bounds.ymax:
                    continue
                area = _poly_area_m2(pts)
                if area < min_area_m2 or area > 5000:
                    continue
                handle = f"HATCH-{e.dxf.handle}-{len(polys)}"
                if handle in seen:
                    continue
                seen.add(handle)
                polys.append(
                    SlabPolygon.from_points(handle, str(e.dxf.layer), pts)
                )
        except Exception:
            continue
    return polys


def _leader_segments(doc: Drawing, bounds: Bounds) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    msp = doc.modelspace()
    for e in msp.query("LEADER"):
        try:
            verts = [(float(v[0]), float(v[1])) for v in e.vertices]
            if len(verts) < 2:
                continue
            a, b = verts[0], verts[-1]
            if bounds.contains(a[0], a[1], margin=100_000) or bounds.contains(
                b[0], b[1], margin=100_000
            ):
                segs.append((a, b))
        except Exception:
            continue
    return segs


def _line_leader_segments(
    doc: Drawing,
    bounds: Bounds,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Thin LINE entities often act as leaders between tag and slab."""
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    msp = doc.modelspace()
    for e in msp.query("LINE"):
        try:
            a = (float(e.dxf.start.x), float(e.dxf.start.y))
            b = (float(e.dxf.end.x), float(e.dxf.end.y))
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length < LINE_LEADER_MIN_LENGTH_MM or length > LEADER_MAX_LENGTH_MM:
                continue
            if not (
                bounds.contains(a[0], a[1], margin=100_000)
                or bounds.contains(b[0], b[1], margin=100_000)
            ):
                continue
            segs.append((a, b))
        except Exception:
            continue
    return segs


def _is_schedule_xy(xy: tuple[float, float], title_xy: tuple[float, float]) -> bool:
    return math.hypot(xy[0] - title_xy[0], xy[1] - title_xy[1]) > SCHEDULE_TAG_OFFSET_MM


def _map_schedule_to_plan(
    tag_xy: tuple[float, float],
    schedule_center: tuple[float, float],
    plan_center: tuple[float, float],
) -> tuple[float, float]:
    return (
        plan_center[0] + tag_xy[0] - schedule_center[0],
        plan_center[1] + tag_xy[1] - schedule_center[1],
    )


def _nearest_segment_endpoint(
    tag_xy: tuple[float, float],
    segments: list[tuple[tuple[float, float], tuple[float, float]]],
    attach_mm: float,
    *,
    prefer_far_from: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    tx, ty = tag_xy
    best_tip: tuple[float, float] | None = None
    best_score = float("inf")
    for a, b in segments:
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < LEADER_MIN_LENGTH_MM:
            continue
        for tip, root in ((b, a), (a, b)):
            d_root = math.hypot(root[0] - tx, root[1] - ty)
            if d_root > attach_mm:
                continue
            score = d_root - length * 0.0001
            if prefer_far_from is not None:
                d_tip_sched = math.hypot(
                    tip[0] - prefer_far_from[0], tip[1] - prefer_far_from[1]
                )
                d_root_sched = math.hypot(
                    root[0] - prefer_far_from[0], root[1] - prefer_far_from[1]
                )
                if d_tip_sched < d_root_sched:
                    continue
            if score < best_score:
                best_score = score
                best_tip = tip
    return best_tip


def build_tag_anchors(
    doc: Drawing,
    bounds: Bounds,
    tag_instances: list,
    *,
    plan_center: tuple[float, float] | None = None,
    schedule_center: tuple[float, float] | None = None,
) -> dict[tuple[str, int, int], TagAnchor]:
    """
    Map each tag instance (tag, rounded x,y) to a plan anchor point.
    Keys match (tag, int(round(x)), int(round(y))).
    """
    leader_segs = _leader_segments(doc, bounds)
    line_segs = _line_leader_segments(doc, bounds)
    all_segs = leader_segs + line_segs
    anchors: dict[tuple[str, int, int], TagAnchor] = {}

    sched_ctr = schedule_center
    for t in tag_instances:
        key = (t.tag, int(round(t.x)), int(round(t.y)))
        if key in anchors:
            continue
        tag_xy = (t.x, t.y)
        mapped_xy: tuple[float, float] | None = None
        if plan_center is not None and sched_ctr is not None and _is_schedule_xy(
            tag_xy, plan_center
        ):
            mapped_xy = _map_schedule_to_plan(tag_xy, sched_ctr, plan_center)

        tip = _nearest_segment_endpoint(
            tag_xy, all_segs, LEADER_TAG_ATTACH_MM, prefer_far_from=sched_ctr
        )
        if tip is None:
            tip = _nearest_segment_endpoint(
                tag_xy, line_segs, LINE_LEADER_TAG_ATTACH_MM, prefer_far_from=sched_ctr
            )
            source = "line_leader" if tip else "tag"
        else:
            source = "leader"

        anchor_xy = tip if tip is not None else tag_xy
        if mapped_xy is not None:
            if tip is None:
                anchor_xy = mapped_xy
                source = "schedule_mapped"
            elif (
                math.hypot(tip[0] - mapped_xy[0], tip[1] - mapped_xy[1])
                > SCHEDULE_MAPPED_PROBE_MAX_MM
            ):
                anchor_xy = mapped_xy
                source = "schedule_mapped"
        anchors[key] = TagAnchor(
            tag=t.tag,
            tag_xy=tag_xy,
            anchor_xy=anchor_xy,
            source=source,
        )
    return anchors


def grid_match_schedule_to_plan(
    tag_rows: list,
    tag_instances: list,
    plan_polys: list[SlabPolygon],
    *,
    title_xy: tuple[float, float],
    schedule_center: tuple[float, float] | None,
    used_handles: set[str] | None = None,
) -> dict[int, SlabPolygon]:
    """
    Match schedule-table tag instances to plan polygons by sorted grid position.
    Returns sheet_row -> polygon for unambiguous association.
    """
    if not schedule_center:
        return {}

    viable = [p for p in plan_polys if is_relaxed_slab_polygon(p)]
    if not viable:
        return {}

    def _canon(tag: str) -> str:
        return re.sub(r"-PL$", "", tag.strip().upper())

    def _is_sched(t, title_xy: tuple[float, float]) -> bool:
        return math.hypot(t.x - title_xy[0], t.y - title_xy[1]) > 180_000.0

    plan_sorted = sorted(viable, key=lambda p: schedule_table_sort_key(p.centroid))

    rows_by_tag: dict[str, list] = {}
    for row in sorted(tag_rows, key=lambda r: r.sheet_row):
        canon = _canon(row.tag)
        rows_by_tag.setdefault(canon, []).append(row)

    inst_by_tag: dict[str, list] = {}
    for t in tag_instances:
        if not _is_sched(t, title_xy):
            continue
        canon = _canon(t.tag)
        inst_by_tag.setdefault(canon, []).append(t)
    for insts in inst_by_tag.values():
        insts.sort(key=lambda t: schedule_table_sort_key((t.x, t.y)))

    used_handles = set(used_handles or ())
    out: dict[int, SlabPolygon] = {}

    scx, scy = schedule_center
    pcx, pcy = title_xy

    for canon, tag_rows_list in rows_by_tag.items():
        insts = inst_by_tag.get(canon, [])
        if not insts:
            continue
        mapped_targets: list[tuple[float, float]] = []
        for t in insts:
            mapped_targets.append(
                (pcx + t.x - scx, pcy + t.y - scy)
            )
        mapped_targets.sort(key=schedule_table_sort_key)
        for row, target in zip(tag_rows_list, mapped_targets):
            if row.sheet_row in out:
                continue
            ranked = sorted(
                [p for p in plan_sorted if p.handle not in used_handles],
                key=lambda p: math.hypot(
                    p.centroid[0] - target[0], p.centroid[1] - target[1]
                ),
            )
            if not ranked:
                continue
            best = ranked[0]
            dist_m = (
                math.hypot(
                    best.centroid[0] - target[0], best.centroid[1] - target[1]
                )
                / 1000.0
            )
            if dist_m > GRID_MAX_DIST_M:
                continue
            out[row.sheet_row] = best
            used_handles.add(best.handle)
    return out
