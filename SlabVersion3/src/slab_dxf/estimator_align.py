from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from openpyxl import load_workbook

from .binder import (
    TagBinding,
    _canonical_tag,
    _merge_polygons,
    bind_rows_cad_only,
    extract_plan_slab_polygons,
    extract_slab_polygons,
    extract_tags_in_viewport_by_names,
    tag_schedule_centroid,
)
from .cad_extras import build_tag_anchors, grid_match_schedule_to_plan
from .geometry import Bounds, is_viable_slab_polygon
from .dxf_notes import build_floor_thickness_map, resolve_row_thickness
from .floor_partition import build_floor_anchors
from .measure import measure_from_binding
from .viewport import FloorViewport
from .xlsx_clean import apply_row_updates_to_slabs, copy_workbook_preserve_template


@dataclass
class ExpectedTagRow:
    sheet_row: int
    tag: str
    nos: float
    thickness_m: float
    formula_type: str
    length_or_area: float
    breadth_or_perimeter: float | None
    concrete_qty: float
    shuttering_qty: float


@dataclass
class ExpectedSection:
    title_row: int
    title: str
    floor_bucket: str
    viewport_patterns: tuple[str, ...]
    viewport_exclude: tuple[str, ...]
    rows: list[ExpectedTagRow]


_TAG_RE = re.compile(r"^S\d{1,3}(?:-PL)?$", re.IGNORECASE)
_FRAME_SLAB_LAYERS = {"S_FRAMES", "S-FRAMES", "CHANGES", "AREAS", "S-FLOOR", "HATCH"}
_FALLBACK_SLAB_LAYERS = {"S-BEAM-IDEN", "S-COLS"}
_CANDIDATE_SLAB_LAYERS = _FRAME_SLAB_LAYERS | _FALLBACK_SLAB_LAYERS
_FLOOR_VIEWPORT_MARGIN_MM = 250_000.0
# Workbook-dimension hybrid disabled; plan-view mapping handles schedule tags.
_USE_FALLBACK_SLAB_LAYERS = False
_FLOOR_WIDE_MARGIN_MM = 1_500_000.0


def _tag_aliases(tag: str) -> set[str]:
    base = re.sub(r"-PL$", "", tag.strip().upper())
    return {base, f"{base}-PL"}


def _canonical_tag(tag: str) -> str:
    return re.sub(r"-PL$", "", tag.strip().upper())


def _wide_floor_viewport(vp: FloorViewport) -> FloorViewport:
    tx, ty = vp.title_xy
    wide_bounds = Bounds(
        tx - _FLOOR_WIDE_MARGIN_MM,
        ty - _FLOOR_WIDE_MARGIN_MM,
        tx + _FLOOR_WIDE_MARGIN_MM,
        ty + _FLOOR_WIDE_MARGIN_MM,
    )
    return FloorViewport(
        section_id=vp.section_id,
        title_text=vp.title_text,
        title_xy=vp.title_xy,
        bounds=wide_bounds,
        cell_key=(int(wide_bounds.xmin // 1_000_000), int(wide_bounds.ymin // 1_000_000)),
    )


def _to_float(v, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _section_spec(title: str) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    t = title.upper()
    if "GRADE SLAB" in t:
        return "GRADE SLAB", ("LOWER GROUND", "FRAMING"), ()
    if "GROUND FLOOR SLAB" in t:
        return "GF", ("GROUND FLOOR", "FRAMING"), ("LOWER",)
    if "FIRST FLOOR SLAB" in t:
        return "FF", ("FIRST FLOOR", "FRAMING"), ()
    if "TERRACE FLOOR" in t:
        return "TF", ("TERRACE FLOOR", "FRAMING"), ("HEADROOM", "OHT", "STAIRCASE")
    if "TERRACE COVER" in t:
        return "SHR & LMR LVL", ("STAIRCASE", "HEADROOM", "FRAMING"), ()
    return "TOTAL", ("FRAMING",), ()


def _parse_expected_sections(template_path: Path) -> list[ExpectedSection]:
    ws_formula = load_workbook(template_path, data_only=False)["Slabs"]
    ws_values = load_workbook(template_path, data_only=True)["Slabs"]
    max_row = ws_formula.max_row
    headers: list[tuple[int, str]] = []
    for r in range(1, max_row + 1):
        d = ws_formula.cell(r, 4).value
        if not isinstance(d, str):
            continue
        s = d.strip().upper()
        if "SLAB" in s and not _TAG_RE.fullmatch(s):
            headers.append((r, d.strip()))

    sections: list[ExpectedSection] = []
    for i, (start_row, title) in enumerate(headers):
        end_row = headers[i + 1][0] - 1 if i + 1 < len(headers) else max_row
        rows: list[ExpectedTagRow] = []
        for rr in range(start_row + 1, end_row + 1):
            d = ws_formula.cell(rr, 4).value
            if not isinstance(d, str):
                continue
            tag = d.strip().upper()
            if not _TAG_RE.fullmatch(tag):
                continue
            f9 = ws_formula.cell(rr, 9).value
            formula_type = "RECT" if isinstance(f9, str) and "*G" in f9.upper() else "AREA"
            rows.append(
                ExpectedTagRow(
                    sheet_row=rr,
                    tag=tag,
                    nos=_to_float(ws_values.cell(rr, 5).value, 1.0),
                    thickness_m=_to_float(ws_values.cell(rr, 8).value, 0.2),
                    formula_type=formula_type,
                    length_or_area=_to_float(ws_values.cell(rr, 6).value, 0.0),
                    breadth_or_perimeter=(
                        _to_float(ws_values.cell(rr, 7).value, 0.0)
                        if ws_values.cell(rr, 7).value is not None
                        else None
                    ),
                    concrete_qty=_to_float(ws_values.cell(rr, 9).value, 0.0),
                    shuttering_qty=_to_float(ws_values.cell(rr, 10).value, 0.0),
                )
            )

        if not rows:
            continue
        floor_bucket, patterns, exclude = _section_spec(title)
        sections.append(
            ExpectedSection(
                title_row=start_row,
                title=title,
                floor_bucket=floor_bucket,
                viewport_patterns=patterns,
                viewport_exclude=exclude,
                rows=rows,
            )
        )
    return sections


def _floor_col_map(template_path: Path) -> dict[str, int]:
    ws = load_workbook(template_path, data_only=True)["Slabs"]
    out: dict[str, int] = {}
    for c in range(6, 12):
        v = ws.cell(5, c).value
        if not isinstance(v, str):
            continue
        out[v.strip().upper()] = c
    return out


def _bind_section_rows(
    doc,
    anchor,
    sec: ExpectedSection,
    allowed_tags: set[str],
) -> tuple[dict[int, object], int, int, list, int, int]:
    """Bind rows: plan polylines + hatch + leaders + grid match."""
    floor_tags = extract_tags_in_viewport_by_names(
        doc, anchor.viewport.bounds, allowed_tags
    )
    tx, ty = anchor.title_xy
    union_bounds = Bounds(
        min(anchor.viewport.bounds.xmin, tx - 400_000),
        min(anchor.viewport.bounds.ymin, ty - 400_000),
        max(anchor.viewport.bounds.xmax, tx + 400_000),
        max(anchor.viewport.bounds.ymax, ty + 400_000),
    )
    plan_polys = extract_plan_slab_polygons(doc, anchor.title_xy)
    viewport_polys = extract_slab_polygons(doc, anchor.viewport.bounds)
    all_polys = _merge_polygons(viewport_polys, plan_polys)
    sched_ctr = tag_schedule_centroid(floor_tags, anchor.title_xy)

    tag_anchors = build_tag_anchors(
        doc,
        union_bounds,
        floor_tags,
        plan_center=anchor.title_xy,
        schedule_center=sched_ctr,
    )
    anchor_map = {
        (a.tag, int(round(a.tag_xy[0])), int(round(a.tag_xy[1]))): a.anchor_xy
        for a in tag_anchors.values()
        if a.source in ("leader", "line_leader")
    }

    bindings: dict[int, TagBinding] = {}
    used: set[str] = set()
    grid_bound = 0
    if sched_ctr is not None:
        grid_hits = grid_match_schedule_to_plan(
            sec.rows,
            floor_tags,
            plan_polys,
            title_xy=anchor.title_xy,
            schedule_center=sched_ctr,
            used_handles=used,
        )
        for row in sec.rows:
            poly = grid_hits.get(row.sheet_row)
            if poly is None:
                continue
            insts = [
                t
                for t in floor_tags
                if _canonical_tag(t.tag) == _canonical_tag(row.tag)
            ]
            insts.sort(key=lambda t: (t.y, t.x))
            tag_xy = (insts[0].x, insts[0].y) if insts else (0.0, 0.0)
            bindings[row.sheet_row] = TagBinding(
                tag=row.tag,
                tag_xy=tag_xy,
                polygon=poly,
                bind_method="grid_match",
                bind_distance_m=None,
            )
            used.add(poly.handle)
            grid_bound += 1

    unbound_rows = [r for r in sec.rows if r.sheet_row not in bindings]
    if unbound_rows:
        more = bind_rows_cad_only(
            unbound_rows,
            all_polys,
            floor_tags,
            anchor_xy=anchor.title_xy,
            used_handles=used,
            plan_polys=plan_polys,
            schedule_center=sched_ctr,
            tag_anchor_map=anchor_map,
        )
        for row in unbound_rows:
            b = more.get(row.sheet_row)
            if b and b.polygon:
                if not is_viable_slab_polygon(b.polygon) and b.bind_method == "nearest_small":
                    bindings[row.sheet_row] = TagBinding(
                        row.tag, b.tag_xy, None, "small_poly_rejected", None
                    )
                else:
                    bindings[row.sheet_row] = b
                    used.add(b.polygon.handle)
            elif b:
                bindings[row.sheet_row] = b

    for row in sec.rows:
        if row.sheet_row not in bindings:
            bindings[row.sheet_row] = TagBinding(
                row.tag, (0.0, 0.0), None, "unbound", None
            )

    plan_bound = sum(
        1
        for b in bindings.values()
        if b.polygon is not None
        and b.bind_method
        in ("plan_mapped", "leader_anchor", "grid_match")
    )
    return bindings, len(plan_polys), len(all_polys), floor_tags, plan_bound, grid_bound


def run_expected_template_pipeline(
    dxf_path: Path,
    template_path: Path,
    output_path: Path,
) -> dict:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    copy_workbook_preserve_template(template_path, output_path)
    doc = ezdxf.readfile(dxf_path)
    sections = _parse_expected_sections(template_path)
    floor_col_map = _floor_col_map(template_path)

    row_updates: list[tuple[int, dict[int, object]]] = []
    floor_concrete: dict[str, float] = {}
    floor_shuttering: dict[str, float] = {}
    section_summaries: list[dict] = []
    diagnostics: list[dict] = []

    anchors = build_floor_anchors(
        doc, sections, margin_mm=_FLOOR_VIEWPORT_MARGIN_MM
    )
    anchor_by_title = {a.section_id: a for a in anchors}
    floor_thickness = build_floor_thickness_map(doc, anchors)

    for sec in sections:
        anchor = anchor_by_title[sec.title]
        allowed_tags: set[str] = set()
        for r in sec.rows:
            allowed_tags.update(_tag_aliases(r.tag))
        tag_names = [r.tag for r in sec.rows]
        tag_names_canon = {_canonical_tag(t) for t in tag_names}
        bindings, plan_polys_n, merged_polys_n, floor_tags, plan_bound, grid_bound = (
            _bind_section_rows(doc, anchor, sec, allowed_tags)
        )
        dxf_floor_t = floor_thickness.get(sec.title)
        present_canon = {_canonical_tag(t.tag) for t in floor_tags}
        bound_rows = sum(1 for b in bindings.values() if b.polygon is not None)
        missing_rows = [
            r.tag for r in sec.rows if bindings.get(r.sheet_row) is None or bindings[r.sheet_row].polygon is None
        ]
        missing_in_cad = [t for t in missing_rows if _canonical_tag(t) not in present_canon]
        missing_unbound = [t for t in missing_rows if _canonical_tag(t) in present_canon]

        diagnostics.append(
            {
                "section": sec.title,
                "floor_bucket": sec.floor_bucket,
                "rows": len(tag_names),
                "rows_unique_canonical": len(tag_names_canon),
                "cad_tag_instances": len(floor_tags),
                "cad_tags_unique": len(present_canon),
                "polygons_plan_pool": plan_polys_n,
                "polygons_merged": merged_polys_n,
                "plan_mapped_rows": plan_bound,
                "grid_matched_rows": grid_bound,
                "leader_anchors": len(
                    [1 for b in bindings.values() if b.bind_method == "leader_anchor"]
                ),
                "dxf_floor_thickness_m": dxf_floor_t,
                "bound_rows": bound_rows,
                "missing_rows": len(missing_rows),
                "missing_rows_tag_not_found": len(missing_in_cad),
                "missing_rows_unbound_polygon": len(missing_unbound),
                "sample_missing_tags": missing_rows[:25],
            }
        )

        conc_sum = 0.0
        shut_sum = 0.0
        for row in sec.rows:
            thickness_m = resolve_row_thickness(row.thickness_m, dxf_floor_t)
            row_for_measure = ExpectedTagRow(
                sheet_row=row.sheet_row,
                tag=row.tag,
                nos=row.nos,
                thickness_m=thickness_m,
                formula_type=row.formula_type,
                length_or_area=row.length_or_area,
                breadth_or_perimeter=row.breadth_or_perimeter,
                concrete_qty=row.concrete_qty,
                shuttering_qty=row.shuttering_qty,
            )
            cad = measure_from_binding(
                bindings[row.sheet_row], row_for_measure, cad_only=True
            )
            conc_sum += cad.concrete_qty or 0.0
            shut_sum += cad.shuttering_qty or 0.0
            row_updates.append(
                (
                    row.sheet_row,
                    {
                        6: cad.length_or_area,
                        7: cad.breadth_or_perimeter,
                        8: thickness_m,
                        9: cad.concrete_qty,
                        10: cad.shuttering_qty,
                    },
                )
            )

        floor_concrete[sec.floor_bucket] = floor_concrete.get(sec.floor_bucket, 0.0) + conc_sum
        floor_shuttering[sec.floor_bucket] = floor_shuttering.get(sec.floor_bucket, 0.0) + shut_sum
        section_summaries.append(
            {
                "section_id": sec.title,
                "title": sec.title,
                "label": sec.title,
                "rows": len(sec.rows),
                "slab_count": len(sec.rows),
                "tags_bound": sum(1 for b in bindings.values() if b.polygon is not None),
                "rows_bound": bound_rows,
                "floor_bucket": sec.floor_bucket,
                "length_match_count": 0,
                "concrete_match_count": 0,
                "average_confidence_pct": 0.0,
            }
        )

    # Summary rows in expected layout.
    for bucket, val in floor_concrete.items():
        c = floor_col_map.get(bucket.upper())
        if c:
            row_updates.append((9, {c: round(val, 6)}))
    for bucket, val in floor_shuttering.items():
        c = floor_col_map.get(bucket.upper())
        if c:
            row_updates.append((13, {c: round(val, 6)}))

    if floor_col_map.get("TOTAL"):
        tc = floor_col_map["TOTAL"]
        row_updates.append((9, {tc: round(sum(floor_concrete.values()), 6)}))
        row_updates.append((13, {tc: round(sum(floor_shuttering.values()), 6)}))

    apply_row_updates_to_slabs(output_path, row_updates)
    diag_path = output_path.with_name(output_path.stem + "_bind_diagnostics.json")
    diag_path.write_text(json.dumps(diagnostics, indent=2), encoding="utf-8")
    return {
        "output_workbook": str(output_path),
        "diagnostics_json": str(diag_path),
        "sections": section_summaries,
        "total_sections": len(section_summaries),
    }
