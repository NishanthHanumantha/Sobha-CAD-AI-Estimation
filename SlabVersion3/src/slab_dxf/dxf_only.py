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
from dataclasses import asdict, dataclass
from pathlib import Path

import ezdxf
from ezdxf.document import Drawing
from ezdxf.tools.text import plain_mtext
from openpyxl import Workbook
from openpyxl.styles import Font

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
_EXCLUDE_TOKENS = ("SCHEDULE", "DETAIL", "SECTION", "LEGEND", "NOTES", "TABLE")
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
    thickness = thickness_near_title(doc, anchor) or default_thickness_m

    if ftags:
        frecords, conc, shut, bound, inside = _measure_tagged_floor(
            name, ftags, fpolys, thickness
        )
        untagged = False
    else:
        viable = [p for p in fpolys if is_viable_slab_polygon(p)]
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
        "floors": diagnostics,
    }
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def run_dxf_only_report(
    dxf_path: Path,
    output_xlsx: Path,
    *,
    default_thickness_m: float = DEFAULT_THICKNESS_M,
    margin_mm: float = DEFAULT_MARGIN_MM,
    title_filter: str | None = None,
) -> dict:
    """Extract and measure every slab from a DXF with no workbook input.

    Splits the drawing into per-floor regions (e.g. Ground / First / Terrace /
    Bottom) by assigning every slab tag and outline to its nearest floor title,
    then produces one estimation table per floor.

    When ``title_filter`` is given, only the drawing block headed by a title
    containing that text is processed (e.g. "SLAB WORKING DWG"); all other plans
    in the sheet are ignored. The result is a single estimation table.
    """
    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.readfile(dxf_path)

    full = _drawing_bounds(doc)
    all_tags = extract_tags_in_viewport_by_names(doc, full, None)
    layers = _detect_poly_layers(doc, full)
    all_polys = extract_slab_polygons(doc, full, candidate_layers=layers)
    all_polys = [
        p
        for p in all_polys
        if not _is_non_slab_layer(p.layer) and p.area_m2 <= MAX_SLAB_AREA_M2
    ]

    if title_filter:
        return _run_single_block_report(
            doc, dxf_path, output_xlsx, all_tags, all_polys,
            title_filter=title_filter, default_thickness_m=default_thickness_m,
        )

    titles = discover_floor_titles(doc)

    if not titles:
        # No floor titles: treat the whole drawing as one region.
        if all_tags:
            cx = sum(t.x for t in all_tags) / len(all_tags)
            cy = sum(t.y for t in all_tags) / len(all_tags)
        else:
            cx, cy = (full.xmin + full.xmax) / 2, (full.ymin + full.ymax) / 2
        titles = [(cx, cy, "ALL SLABS")]

    # Assign each tag and each outline to its nearest floor title.
    tags_by_floor: dict[int, list[SlabTag]] = {i: [] for i in range(len(titles))}
    polys_by_floor: dict[int, list[SlabPolygon]] = {i: [] for i in range(len(titles))}
    for t in all_tags:
        tags_by_floor[_nearest_title_index(t.x, t.y, titles)].append(t)
    for p in all_polys:
        polys_by_floor[_nearest_title_index(p.centroid[0], p.centroid[1], titles)].append(p)

    records: list[SlabRecord] = []
    diagnostics: list[dict] = []

    for fi, (tx, ty, name) in enumerate(titles):
        thickness = thickness_near_title(doc, (tx, ty)) or default_thickness_m
        ftags = tags_by_floor[fi]
        fpolys = polys_by_floor[fi]
        viable = [p for p in fpolys if is_viable_slab_polygon(p)]

        if ftags:
            frecords, conc, shut, bound, inside = _measure_tagged_floor(
                name, ftags, fpolys, thickness
            )
            untagged = False
        else:
            # No slab tags on this floor (e.g. a beam-only Ground plan): estimate
            # every viable slab outline, auto-numbered, clearly flagged.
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
                "concrete_m3": round(conc, 3),
                "shuttering_m2": round(shut, 3),
            }
        )

    _write_report_xlsx(output_xlsx, records, diagnostics)
    diag_path = output_xlsx.with_name(output_xlsx.stem + "_diagnostics.json")
    total_conc = sum(r.concrete_m3 or 0.0 for r in records)
    total_shut = sum(r.shuttering_m2 or 0.0 for r in records)
    summary = {
        "dxf": str(dxf_path),
        "output_xlsx": str(output_xlsx),
        "floors_detected": len(titles),
        "slabs_total": len(records),
        "slabs_bound": sum(1 for r in records if r.length_or_area_m is not None),
        "total_concrete_m3": round(total_conc, 3),
        "total_shuttering_m2": round(total_shut, 3),
        "floors": diagnostics,
    }
    diag_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def _slab_sort_key(tag: str) -> tuple[int, str]:
    m = re.search(r"(\d+)", tag)
    return (int(m.group(1)) if m else 10**9, tag)


def _measure_tagged_floor(
    floor: str,
    tags: list[SlabTag],
    polys: list[SlabPolygon],
    thickness: float,
) -> tuple[list[SlabRecord], float, float, int, int]:
    bindings = _bind_floor_tags(tags, polys)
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
            )
        )
    out.sort(key=lambda r: _slab_sort_key(r.tag))
    return out, conc, shut, bound, inside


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
            )
        )
    return out, conc, shut, len(out), 0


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
]
_INVALID_SHEET_CHARS = re.compile(r"[\\/?*\[\]:]")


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


def _write_report_xlsx(
    output_xlsx: Path,
    records: list[SlabRecord],
    diagnostics: list[dict],
) -> None:
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"

    grand_conc = round(sum(r.concrete_m3 or 0.0 for r in records), 3)
    grand_shut = round(sum(r.shuttering_m2 or 0.0 for r in records), 3)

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
                d["thickness_m"],
                d.get("slabs_in_table", d.get("tag_instances")),
                d["tag_instances"],
                d["bound_inside"],
                "untagged outlines" if d.get("untagged_estimation") else "by tag",
                d.get("concrete_m3"),
                d.get("shuttering_m2"),
            ]
        )
    summary.append([])
    summary.append(
        ["TOTAL", None, len(records), None, None, None, grand_conc, grand_shut]
    )
    for c in range(1, 9):
        summary.cell(row=summary.max_row, column=c).font = Font(bold=True)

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
                    r.length_or_area_m,
                    r.breadth_m,
                    r.thickness_m,
                    r.concrete_m3,
                    r.shuttering_m2,
                    r.poly_layer,
                    r.poly_area_m2,
                    r.tag_x,
                    r.tag_y,
                ]
            )
        f_conc = round(sum(r.concrete_m3 or 0.0 for r in frecords), 3)
        f_shut = round(sum(r.shuttering_m2 or 0.0 for r in frecords), 3)
        ws.append([])
        ws.append(
            ["TOTAL", f"{len(frecords)} slabs", None, None, None, None, f_conc, f_shut]
        )
        for c in range(1, len(_SLAB_HEADERS) + 1):
            ws.cell(row=ws.max_row, column=c).font = Font(bold=True)

    wb.save(output_xlsx)
