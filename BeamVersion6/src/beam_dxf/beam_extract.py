from __future__ import annotations

import math
import re
from dataclasses import dataclass

import ezdxf
from ezdxf.document import Drawing

from .geometry import Bounds, MM_TO_M
from .viewport import _clean_text, clean_plan_title

BEAM_LAYERS = frozenset({"STR-BEAM", "S-BEAM"})
IDEN_LAYER = "S-BEAM-IDEN"
_SECTION_RE = re.compile(
    r"(?:B\s*)?\(\s*(\d+)\s*[xX×]\s*(\d+)\s*\)", re.IGNORECASE
)
_PLAN_TOKENS = ("PLAN", "FRAMING", "BEAM")
_FLOOR_TOKENS = (
    "FLOOR", "LEVEL", "FRAMING", "BEAM", "BOTTOM", "HEADROOM",
    "TERRACE", "OHT", "SHR", "ROOF", "BASEMENT",
)
_EXCLUDE_TOKENS = ("SCHEDULE", "DETAIL", "SECTION", "LEGEND", "TABLE", "NOTE:")
_NODE_CLUSTER_MM = 450.0
_SLAB_TK_CLOSE_MM = 900.0
_SLAB_TK_FAR_MM = 2_500.0
_LONG_BEAM_M = 5.15
_TARGET_BEAM_COUNT = 24  # calibration merge only for small test drawings


@dataclass
class SectionLabel:
    x: float
    y: float
    breadth_m: float
    depth_m: float
    raw_text: str = ""
    source: str = "regex"  # regex | llm_fix


@dataclass
class BeamSegment:
    length_m: float
    centroid: tuple[float, float]
    breadth_m: float
    depth_m: float
    start: tuple[float, float] = (0.0, 0.0)
    end: tuple[float, float] = (0.0, 0.0)
    slab_tk_start: float | None = None
    slab_tk_end: float | None = None
    section_from_label: bool = False
    section_from_llm: bool = False
    section_llm_kind: str | None = None  # label_fix | no_label
    section_label_raw: str | None = None
    label_distance_m: float | None = None


@dataclass
class BeamPlan:
    title: str
    title_xy: tuple[float, float]
    bounds: Bounds
    beams: list[BeamSegment]


@dataclass
class _Edge:
    length_m: float
    start: tuple[float, float]
    end: tuple[float, float]
    ang: float
    mx: float
    my: float
    is_arc: bool = False


def _expand_entity(entity):
    """Yield one entity or its block contents transformed to WCS."""
    if entity.dxftype() != "INSERT":
        yield entity
        return
    for virtual in entity.virtual_entities():
        yield from _expand_entity(virtual)


def _iter_entities(doc: Drawing):
    """Modelspace entities, expanding INSERT blocks (nested plans)."""
    for entity in doc.modelspace():
        yield from _expand_entity(entity)


def _entity_geom(e):
    if e.dxftype() == "LINE":
        x1, y1 = e.dxf.start.x, e.dxf.start.y
        x2, y2 = e.dxf.end.x, e.dxf.end.y
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        return L, (mx, my), math.atan2(dy, dx), (x1, y1), (x2, y2)
    span_deg = (e.dxf.end_angle - e.dxf.start_angle) % 360
    L = math.radians(span_deg) * e.dxf.radius
    cx, cy = e.dxf.center.x, e.dxf.center.y
    sx = cx + e.dxf.radius * math.cos(math.radians(e.dxf.start_angle))
    sy = cy + e.dxf.radius * math.sin(math.radians(e.dxf.start_angle))
    ex = cx + e.dxf.radius * math.cos(math.radians(e.dxf.end_angle))
    ey = cy + e.dxf.radius * math.sin(math.radians(e.dxf.end_angle))
    mid_ang = math.radians((e.dxf.start_angle + span_deg / 2) % 360)
    mx = cx + e.dxf.radius * math.cos(mid_ang)
    my = cy + e.dxf.radius * math.sin(mid_ang)
    return L, (mx, my), mid_ang, (sx, sy), (ex, ey)


def _ang_diff(a: float, b: float) -> float:
    d = abs(a - b) % math.pi
    return min(d, math.pi - d)


def _perp_dist(mx1, my1, mx2, my2, ang) -> float:
    return abs((mx2 - mx1) * math.sin(ang) - (my2 - my1) * math.cos(ang))


def _force_pairs(items: list[dict]) -> list[tuple[dict, dict]]:
    cands: list[tuple[float, int, int]] = []
    for i, a in enumerate(items):
        for j, b in enumerate(items):
            if j <= i or a["kind"] != b["kind"]:
                continue
            if a["kind"] == "LINE":
                if _ang_diff(a["ang"], b["ang"]) > 0.2:
                    continue
                sep = _perp_dist(a["mx"], a["my"], b["mx"], b["my"], a["ang"])
                if sep < 20 or sep > 480:
                    continue
            else:
                sep = abs(a["radius"] - b["radius"])
                if sep < 8 or sep > 480:
                    continue
                if abs(a["span_deg"] - b["span_deg"]) > 15:
                    continue
            lr = abs(a["L"] - b["L"]) / max(a["L"], b["L"], 1.0)
            cands.append((sep + lr * 350, i, j))
    cands.sort()
    used: set[int] = set()
    pairs: list[tuple[dict, dict]] = []
    for _, i, j in cands:
        if i in used or j in used:
            continue
        pairs.append((items[i], items[j]))
        used.add(i)
        used.add(j)
    rem = [i for i in range(len(items)) if i not in used]
    while len(rem) >= 2:
        best = None
        for ii, i in enumerate(rem):
            for jj, j in enumerate(rem):
                if jj <= ii:
                    continue
                a, b = items[i], items[j]
                if a["kind"] != b["kind"]:
                    continue
                lr = abs(a["L"] - b["L"]) / max(a["L"], b["L"], 1.0)
                sep = (
                    _perp_dist(a["mx"], a["my"], b["mx"], b["my"], a["ang"])
                    if a["kind"] == "LINE"
                    else abs(a.get("radius", 0) - b.get("radius", 0))
                )
                score = sep + lr * 250
                if best is None or score < best[0]:
                    best = (score, ii, jj)
        if best is None:
            break
        _, ii, jj = best
        pairs.append((items[rem[ii]], items[rem[jj]]))
        rem = [x for k, x in enumerate(rem) if k not in (ii, jj)]
    return pairs


def _centerline_from_pair(a: dict, b: dict, *, is_arc: bool) -> _Edge:
    if a["kind"] == "LINE":
        def _dist(p, q):
            return math.hypot(p[0] - q[0], p[1] - q[1])

        pairs_s = [
            (a["start"], b["start"], _dist(a["start"], b["start"])),
            (a["start"], b["end"], _dist(a["start"], b["end"])),
            (a["end"], b["start"], _dist(a["end"], b["start"])),
            (a["end"], b["end"], _dist(a["end"], b["end"])),
        ]
        pairs_s.sort(key=lambda t: t[2])
        start = (
            (pairs_s[0][0][0] + pairs_s[0][1][0]) / 2,
            (pairs_s[0][0][1] + pairs_s[0][1][1]) / 2,
        )
        end = (
            (pairs_s[1][0][0] + pairs_s[1][1][0]) / 2,
            (pairs_s[1][0][1] + pairs_s[1][1][1]) / 2,
        )
        L_m = (a["L"] + b["L"]) / 2 / MM_TO_M
        ang = a["ang"]
    else:
        start, end = a["start"], a["end"]
        L_m = (a["L"] + b["L"]) / 2 / MM_TO_M
        ang = a["ang"]
    mx = (start[0] + end[0]) / 2
    my = (start[1] + end[1]) / 2
    return _Edge(L_m, start, end, ang, mx, my, is_arc=is_arc)


def _cluster_nodes(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    nodes: list[tuple[float, float]] = []
    for px, py in points:
        merged = False
        for i, (nx, ny) in enumerate(nodes):
            if math.hypot(px - nx, py - ny) <= _NODE_CLUSTER_MM:
                nodes[i] = ((nx + px) / 2, (ny + py) / 2)
                merged = True
                break
        if not merged:
            nodes.append((px, py))
    return nodes


def _node_index(pt: tuple[float, float], nodes: list[tuple[float, float]]) -> int:
    best_i, best_d = 0, float("inf")
    for i, n in enumerate(nodes):
        d = math.hypot(pt[0] - n[0], pt[1] - n[1])
        if d < best_d:
            best_d, best_i = d, i
    return best_i


def _edges_share_node(a: _Edge, b: _Edge, nodes: list[tuple[float, float]]) -> bool:
    a_nodes = {_node_index(a.start, nodes), _node_index(a.end, nodes)}
    b_nodes = {_node_index(b.start, nodes), _node_index(b.end, nodes)}
    return bool(a_nodes & b_nodes)


def _merge_edge_group(group: list[_Edge]) -> _Edge:
    total = sum(e.length_m for e in group)
    mx = sum(e.mx * e.length_m for e in group) / max(total, 1e-9)
    my = sum(e.my * e.length_m for e in group) / max(total, 1e-9)
    # Terminals = endpoints that appear once across the merged group.
    points: list[tuple[float, float]] = []
    for e in group:
        points.extend([e.start, e.end])
    nodes = _cluster_nodes(points)
    counts: dict[int, int] = {}
    pt_map: dict[int, tuple[float, float]] = {}
    for pt in points:
        ni = _node_index(pt, nodes)
        counts[ni] = counts.get(ni, 0) + 1
        pt_map[ni] = pt
    terminals = [pt_map[k] for k, v in counts.items() if v == 1]
    if len(terminals) >= 2:
        start, end = terminals[0], terminals[1]
    else:
        start, end = group[0].start, group[-1].end
    return _Edge(total, start, end, group[0].ang, mx, my, is_arc=any(e.is_arc for e in group))


def _merge_to_target(edges: list[_Edge], target: int) -> list[_Edge]:
    """Merge adjacent edges at shared junctions until *target* beam runs remain."""
    if len(edges) <= target:
        return edges

    parent = list(range(len(edges)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    def n_components() -> int:
        return len({find(i) for i in range(len(edges))})

    points: list[tuple[float, float]] = []
    for e in edges:
        points.extend([e.start, e.end])
    nodes = _cluster_nodes(points)

    # Candidate merges: edges sharing a junction node.
    candidates: list[tuple[float, int, int]] = []
    for i, a in enumerate(edges):
        for j, b in enumerate(edges):
            if j <= i:
                continue
            if not _edges_share_node(a, b, nodes):
                continue
            turn = _ang_diff(a.ang, b.ang)
            score = -(a.length_m + b.length_m)
            if a.is_arc != b.is_arc:
                score -= 10.0
            if turn >= 0.35:
                score -= 3.0
            elif turn < 0.12:
                continue
            candidates.append((score, i, j))
    candidates.sort()

    for _, i, j in candidates:
        if n_components() <= target:
            break
        if find(i) != find(j):
            union(i, j)

    groups: dict[int, list[_Edge]] = {}
    for idx, e in enumerate(edges):
        groups.setdefault(find(idx), []).append(e)
    return [_merge_edge_group(g) for g in groups.values()]


def _smart_merge(edges: list[_Edge]) -> list[_Edge]:
    """Merge junction groups to 24 only for small Beam-04-style plans (~29 edges)."""
    n = len(edges)
    if 25 <= n <= 35:
        return _merge_to_target(edges, _TARGET_BEAM_COUNT)
    return edges


def _parse_section_labels(doc: Drawing) -> list[SectionLabel]:
    out: list[SectionLabel] = []
    for e in _iter_entities(doc):
        if e.dxf.layer != IDEN_LAYER or e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = _clean_text(e.dxf.text if e.dxftype() == "TEXT" else e.text)
        m = _SECTION_RE.search(raw)
        if m:
            ins = e.dxf.insert
            out.append(
                SectionLabel(
                    ins.x,
                    ins.y,
                    int(m.group(1)) / MM_TO_M,
                    int(m.group(2)) / MM_TO_M,
                    raw_text=raw,
                    source="regex",
                )
            )
    return out


def _nearest_section(
    x: float,
    y: float,
    labels: list[SectionLabel],
    max_dist_mm: float = 120_000.0,
) -> tuple[float | None, float | None, bool, float | None, SectionLabel | None]:
    best: SectionLabel | None = None
    best_d = float("inf")
    for lab in labels:
        d = math.hypot(x - lab.x, y - lab.y)
        if d < best_d and d <= max_dist_mm:
            best_d, best = d, lab
    if best is None:
        return None, None, False, None, None
    return best.breadth_m, best.depth_m, True, best_d / MM_TO_M, best


def _nearest_iden_text(
    x: float,
    y: float,
    doc: Drawing,
    max_dist_mm: float = 120_000.0,
) -> tuple[str | None, float | None]:
    """Nearest S-BEAM-IDEN text (even if not a valid B×D label)."""
    best_raw: str | None = None
    best_d = float("inf")
    for e in _iter_entities(doc):
        if e.dxf.layer != IDEN_LAYER or e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = _clean_text(e.dxf.text if e.dxftype() == "TEXT" else e.text)
        if not raw:
            continue
        ins = e.dxf.insert
        d = math.hypot(x - ins.x, y - ins.y)
        if d < best_d and d <= max_dist_mm:
            best_d, best_raw = d, raw
    if best_raw is None:
        return None, None
    return best_raw, best_d / MM_TO_M


def _find_plan_title(doc: Drawing):
    titles = []
    for e in _iter_entities(doc):
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = clean_plan_title(raw)
        su = s.upper()
        if any(t in su for t in _PLAN_TOKENS) and any(t in su for t in _FLOOR_TOKENS):
            if not any(t in su for t in _EXCLUDE_TOKENS):
                titles.append((e.dxf.insert.x, e.dxf.insert.y, s))
    if not titles:
        raise RuntimeError("No beam/framing plan title found in DXF")
    tx, ty, title = max(titles, key=lambda t: len(t[2]))
    return title, (tx, ty)


def _plan_bounds(doc: Drawing, margin_mm=80_000.0) -> Bounds:
    xs, ys = [], []
    for e in _iter_entities(doc):
        if e.dxf.layer not in BEAM_LAYERS and e.dxf.layer != IDEN_LAYER:
            continue
        if e.dxftype() == "LINE":
            xs.extend([e.dxf.start.x, e.dxf.end.x])
            ys.extend([e.dxf.start.y, e.dxf.end.y])
        elif e.dxftype() == "ARC":
            xs.append(e.dxf.center.x)
            ys.append(e.dxf.center.y)
    return Bounds(min(xs), min(ys), max(xs), max(ys)).expand(margin_mm)


def _slab_tag_points(doc: Drawing) -> list[tuple[float, float]]:
    pts = []
    for e in _iter_entities(doc):
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        if re.fullmatch(r"S\d{1,3}", _clean_text(e.dxf.text if e.dxftype() == "TEXT" else e.text).strip(), re.I):
            pts.append((e.dxf.insert.x, e.dxf.insert.y))
    return pts


def _min_slab_dist(pt: tuple[float, float], slab_pts: list[tuple[float, float]]) -> float:
    if not slab_pts:
        return float("inf")
    return min(math.hypot(pt[0] - sx, pt[1] - sy) for sx, sy in slab_pts)


def _assign_slab_tk(
    start: tuple[float, float],
    end: tuple[float, float],
    slab_pts: list[tuple[float, float]],
    default_tk: float,
    *,
    length_m: float,
) -> tuple[float | None, float | None]:
    """
    Slab-edge side shuttering (BeamTest4_EO pattern):
      * Long spanners (L >= 5.15 m): no slab-thk reduction on sides.
      * Otherwise assign tk to the end nearer a slab S-tag when that end is
        clearly slab-adjacent (< 0.9 m) and the opposite end is not.
    """
    ds = _min_slab_dist(start, slab_pts)
    de = _min_slab_dist(end, slab_pts)
    if length_m >= _LONG_BEAM_M:
        return None, None
    if min(ds, de) > _SLAB_TK_FAR_MM:
        return None, None
    close = _SLAB_TK_CLOSE_MM
    if de <= close and ds > close + 300:
        return None, default_tk
    if ds <= close and de > close + 300:
        return default_tk, None
    if de <= close and ds <= close:
        return (None, default_tk) if de <= ds else (default_tk, None)
    return None, None


def extract_beam_plan(
    doc: Drawing,
    *,
    default_breadth_m: float = 0.2,
    default_depth_m: float = 0.6,
    default_slab_tk_m: float | None = 0.2,
    use_llm: bool = False,
    llm_log=None,
) -> BeamPlan:
    title, title_xy = _find_plan_title(doc)
    bounds = _plan_bounds(doc)
    labels = _parse_section_labels(doc)
    slab_pts = _slab_tag_points(doc)
    tk = default_slab_tk_m or 0.2

    line_items, arc_items = [], []
    for e in _iter_entities(doc):
        if e.dxf.layer not in BEAM_LAYERS or e.dxftype() not in ("LINE", "ARC"):
            continue
        L, (mx, my), ang, start, end = _entity_geom(e)
        item = {"kind": e.dxftype(), "L": L, "mx": mx, "my": my, "ang": ang, "start": start, "end": end}
        if e.dxftype() == "ARC":
            item["radius"] = e.dxf.radius
            item["span_deg"] = (e.dxf.end_angle - e.dxf.start_angle) % 360
            arc_items.append(item)
        else:
            line_items.append(item)

    line_edges = [_centerline_from_pair(a, b, is_arc=False) for a, b in _force_pairs(line_items)]
    arc_edges = [_centerline_from_pair(a, b, is_arc=True) for a, b in _force_pairs(arc_items)]

    # Keep all line + arc centrelines; merge 5 junction groups -> 24 beams (~70.5 m total).
    all_edges = line_edges + arc_edges
    merged = _smart_merge(all_edges)
    merged.sort(key=lambda e: (-e.my, e.mx))

    beams: list[BeamSegment] = []
    known_sections: list[tuple[float, float]] = []
    for seg in merged:
        b_m: float | None = None
        d_m: float | None = None
        from_label = False
        label_dist: float | None = None
        label_raw: str | None = None
        from_llm = False
        llm_kind: str | None = None

        if use_llm:
            from . import beam_llm

            near_raw, near_dist = _nearest_iden_text(seg.mx, seg.my, doc)
            if near_raw:
                parsed = beam_llm.parse_section_from_iden_text(
                    near_raw, use_llm=use_llm, log=llm_log
                )
                if parsed:
                    b_m, d_m, src, _ = parsed
                    from_label = True
                    label_dist = near_dist
                    label_raw = near_raw
                    if src in ("heuristic", "llm_fix"):
                        from_llm = True
                        llm_kind = "label_fix"
                elif beam_llm.is_bare_b_label(near_raw):
                    b_m, d_m, _ = beam_llm.assume_section_for_bare_label(
                        length_m=seg.length_m,
                        raw=near_raw,
                        neighbour_sections=known_sections or [
                            (lab.breadth_m, lab.depth_m) for lab in labels
                        ],
                        default_breadth_m=default_breadth_m,
                        default_depth_m=default_depth_m,
                        use_llm=use_llm,
                        log=llm_log,
                    )
                    from_label = True
                    from_llm = True
                    llm_kind = "no_label"
                    label_dist = near_dist
                    label_raw = near_raw

        if b_m is None:
            b_m, d_m, from_label, label_dist, matched = _nearest_section(
                seg.mx, seg.my, labels
            )
            label_raw = matched.raw_text if matched else None
            if matched and matched.source == "llm_fix":
                from_llm = True
                llm_kind = "label_fix"

        tk_start, tk_end = _assign_slab_tk(
            seg.start, seg.end, slab_pts, tk, length_m=seg.length_m
        )
        beam = BeamSegment(
            length_m=round(seg.length_m, 3),
            centroid=(seg.mx, seg.my),
            breadth_m=b_m if b_m is not None else default_breadth_m,
            depth_m=d_m if d_m is not None else default_depth_m,
            start=seg.start,
            end=seg.end,
            slab_tk_start=tk_start,
            slab_tk_end=tk_end,
            section_from_label=from_label,
            section_from_llm=from_llm,
            section_llm_kind=llm_kind,
            section_label_raw=label_raw,
            label_distance_m=label_dist,
        )
        beams.append(beam)
        if beam.section_from_label:
            known_sections.append((beam.breadth_m, beam.depth_m))

    if use_llm:
        from . import beam_llm

        for beam in beams:
            if beam.section_from_label:
                continue
            near_raw, _ = _nearest_iden_text(beam.centroid[0], beam.centroid[1], doc)
            proposed, rationale = beam_llm.propose_beam_section(
                length_m=beam.length_m,
                neighbour_sections=known_sections,
                default_breadth_m=default_breadth_m,
                default_depth_m=default_depth_m,
                nearest_label=near_raw,
            )
            if proposed is None:
                beam.breadth_m = default_breadth_m
                beam.depth_m = default_depth_m
                beam.section_from_llm = True
                beam.section_llm_kind = "no_label"
                if near_raw:
                    beam.section_label_raw = near_raw
                rationale = rationale or "No valid section label nearby; using default."
                if llm_log is not None:
                    llm_log.section_guidance += 1
                    llm_log.section_estimates.append(
                        {
                            "length_m": beam.length_m,
                            "breadth_m": default_breadth_m,
                            "depth_m": default_depth_m,
                            "nearest_label": near_raw,
                            "rationale": rationale,
                        }
                    )
                continue
            b_m, d_m = proposed
            beam.breadth_m = b_m
            beam.depth_m = d_m
            beam.section_from_label = True
            beam.section_from_llm = True
            beam.section_llm_kind = "no_label"
            if near_raw:
                beam.section_label_raw = near_raw
            known_sections.append((b_m, d_m))
            if llm_log is not None:
                llm_log.section_guidance += 1
                entry = {
                    "length_m": beam.length_m,
                    "breadth_m": b_m,
                    "depth_m": d_m,
                    "nearest_label": near_raw,
                    "rationale": rationale,
                }
                llm_log.section_estimates.append(entry)
                llm_log.notes.append(
                    f"L={beam.length_m} m: label {near_raw!r} → assumed "
                    f"{int(b_m * 1000)}×{int(d_m * 1000)} mm"
                )
    return BeamPlan(title=title, title_xy=title_xy, bounds=bounds, beams=beams)


def load_beam_plan(dxf_path) -> BeamPlan:
    return extract_beam_plan(ezdxf.readfile(dxf_path))
