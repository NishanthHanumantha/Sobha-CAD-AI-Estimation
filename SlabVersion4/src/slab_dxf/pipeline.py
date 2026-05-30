from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import ezdxf
from openpyxl import Workbook

from .binder import bind_workbook_tags
from .measure import measure_from_binding
from .reconcile import reconcile_row
from .xlsx_clean import apply_row_updates_to_slabs, copy_workbook_preserve_template
from .sections import (
    ENABLED_SECTIONS,
    LOW_CONFIDENCE_RETUNE_SECTIONS,
    VIEWPORT_BY_SECTION,
    ViewportSpec,
)
from .viewport import find_viewport
from .workbook import (
    SlabSectionBlock,
    load_all_sections,
    load_section,
    load_section_by_label,
)

AI_AGENT = "Cursor Coding Agent"
AI_MODEL = "Codex 5.3"


def _viewport_spec_for_section(section: SlabSectionBlock) -> ViewportSpec:
    spec = VIEWPORT_BY_SECTION.get(section.section_id)
    if spec:
        return spec

    sid = section.section_id.lower()
    label = section.label.upper()
    floor = section.floor_name.upper()
    text = f"{sid} {label} {floor}"
    if "BASEMENT 03" in text or "b3" in sid:
        return ViewportSpec(("BASEMENT 03", "FRAMING"))
    if "BASEMENT 02" in text or "b2" in sid:
        return ViewportSpec(("BASEMENT 02", "FRAMING"))
    if "BASEMENT 01" in text or "b1" in sid:
        return ViewportSpec(("BASEMENT 01", "FRAMING"))
    if "GROUND" in text:
        return ViewportSpec(("GROUND", "FRAMING"), ("STILT", "BASEMENT"))
    if "TERRACE" in text:
        return ViewportSpec(("TERRACE", "FRAMING"))
    if "TYPICAL" in text:
        return ViewportSpec(("TYPICAL", "FRAMING"))
    if "STILT" in text and "1" in text:
        return ViewportSpec(("STILT", "01", "FRAMING"), ("02", "03", "04"))
    if "STILT" in text and "2" in text:
        return ViewportSpec(("STILT", "02", "FRAMING"), ("01", "03", "04"))
    if "STILT" in text and "3" in text:
        return ViewportSpec(("STILT", "03", "FRAMING"), ("01", "02", "04"))
    if "STILT" in text and ("04" in text or "4" in text):
        return ViewportSpec(("STILT", "04", "FRAMING"), ("01", "02", "03"))
    if "STILT" in text:
        return ViewportSpec(("STILT", "FRAMING"))
    if "PODIUM FLOOR" in text or "podium_floor" in sid:
        return ViewportSpec(("PODIUM", "FRAMING"))
    return ViewportSpec(("FRAMING",))


def run_section_pipeline(
    doc,
    section: SlabSectionBlock,
    output_dir: Path,
    *,
    cad_only: bool = True,
    shared_used_handles: set[str] | None = None,
    anchor_xy: tuple[float, float] | None = None,
    viewport_overrides: dict[str, ViewportSpec] | None = None,
    confidence_mode: str = "workbook_match",
    section_rule_overrides: dict[str, dict] | None = None,
) -> dict:
    vp_spec = (viewport_overrides or {}).get(section.section_id) or _viewport_spec_for_section(section)
    tag_names = [r.tag for r in section.rows]

    viewport = find_viewport(
        doc,
        section_id=section.section_id,
        title_patterns=list(vp_spec.patterns),
        exclude_substrings=list(vp_spec.exclude),
        reference_xy=anchor_xy,
        allowed_tags={t.upper() for t in tag_names},
    )

    wb_lookup = {r.tag: r for r in section.rows}
    used = shared_used_handles if shared_used_handles is not None else set()
    sec_rule = (section_rule_overrides or {}).get(section.section_id, {})
    layer_candidates = set(sec_rule.get("layer_candidates") or [])
    thickness_override = sec_rule.get("thickness_m")

    bindings = bind_workbook_tags(
        doc,
        viewport,
        tag_names,
        wb_lookup,
        cad_only=cad_only,
        used_handles=used,
        anchor_xy=anchor_xy,
        candidate_layers=layer_candidates or None,
    )

    measurements = []
    reconciliations = []
    for row in section.rows:
        cad = measure_from_binding(bindings[row.tag], row, cad_only=cad_only)
        if thickness_override is not None:
            t = float(thickness_override)
            cad.thickness_m = t
            if cad.length_or_area is not None:
                if cad.formula_type == "AREA":
                    cad.concrete_qty = round(cad.length_or_area * t, 6)
                    cad.shuttering_qty = round(cad.length_or_area, 6)
                elif cad.breadth_or_perimeter is not None:
                    cad.concrete_qty = round(cad.length_or_area * cad.breadth_or_perimeter * t, 6)
                    cad.shuttering_qty = round(cad.length_or_area * cad.breadth_or_perimeter, 6)
        rec = reconcile_row(row, cad, confidence_mode=confidence_mode)
        measurements.append(cad)
        reconciliations.append(rec)

    safe_name = section.section_id.replace("/", "_")
    (output_dir / f"{safe_name}_viewport.json").write_text(
        json.dumps(
            {
                "section_id": section.section_id,
                "label": section.label,
                "title": viewport.title_text,
                "title_xy_mm": viewport.title_xy,
                "bounds_mm": asdict(viewport.bounds),
                "cad_only": cad_only,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    bound_count = sum(1 for b in bindings.values() if b.polygon is not None)
    length_ok = sum(1 for r in reconciliations if r.length_match)
    conc_ok = sum(1 for r in reconciliations if r.concrete_match)
    avg_conf = round(
        sum(r.confidence_pct for r in reconciliations) / max(len(reconciliations), 1),
        1,
    )

    summary = {
        "section_id": section.section_id,
        "label": section.label,
        "generated_on": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cad_only_binding": cad_only,
        "slab_count": len(section.rows),
        "tags_bound": bound_count,
        "length_match_count": length_ok,
        "concrete_match_count": conc_ok,
        "average_confidence_pct": avg_conf,
        "ai_agent": AI_AGENT,
        "ai_model": AI_MODEL,
    }

    (output_dir / f"{safe_name}_pipeline_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )

    _write_cad_estimation_xlsx(
        output_dir / f"{safe_name}_Estimation_From_CAD.xlsx",
        section,
        measurements,
        reconciliations,
        summary,
    )
    _write_reconciliation_xlsx(
        output_dir / f"{safe_name}_Reconciliation.xlsx",
        reconciliations,
        summary,
    )
    return summary


def _resolve_sections(workbook_path: Path, section_ids: list[str]) -> list[SlabSectionBlock]:
    """Map section id to workbook block (by id or label substring)."""
    all_sections = load_all_sections(workbook_path)
    by_id = {s.section_id: s for s in all_sections}
    label_map = {
        "b2_tower": "Basement 02 Tower",
        "b2_podium": "Basement 02 Podium",
        "b1_tower": "Basement 01Tower",
        "b1_podium": "Basement- 01Podium",
    }
    resolved: list[SlabSectionBlock] = []
    for sid in section_ids:
        if sid in by_id:
            resolved.append(by_id[sid])
            continue
        hint = label_map.get(sid)
        if hint:
            sec = load_section_by_label(workbook_path, hint)
            if sec:
                resolved.append(sec)
                continue
        resolved.append(
            SlabSectionBlock(sid, sid, "", "other", None, [])
        )
    return resolved


def run_sections_pipeline(
    dxf_path: Path,
    workbook_path: Path,
    output_dir: Path,
    section_ids: list[str],
    *,
    cad_only: bool = True,
    viewport_overrides: dict[str, ViewportSpec] | None = None,
    confidence_mode: str = "workbook_match",
    section_rule_overrides: dict[str, dict] | None = None,
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.readfile(dxf_path)
    sections = _resolve_sections(workbook_path, section_ids)

    summaries: list[dict] = []

    for section in sections:
        if not section.rows:
            summaries.append(
                {
                    "section_id": section.section_id,
                    "error": "section not found in workbook",
                }
            )
            continue
        summary = run_section_pipeline(
            doc,
            section,
            output_dir,
            cad_only=cad_only,
            shared_used_handles=set(),
            anchor_xy=None,
            viewport_overrides=viewport_overrides,
            confidence_mode=confidence_mode,
            section_rule_overrides=section_rule_overrides,
        )
        summaries.append(summary)

    combined = {
        "generated_on": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cad_only": cad_only,
        "sections": summaries,
    }
    (output_dir / "all_sections_pipeline_summary.json").write_text(
        json.dumps(combined, indent=2), encoding="utf-8"
    )
    return summaries


def run_sections_into_template(
    dxf_path: Path,
    workbook_path: Path,
    output_path: Path,
    section_ids: list[str],
    *,
    cad_only: bool = False,
    merge_existing: bool = False,
    viewport_overrides: dict[str, ViewportSpec] | None = None,
    confidence_mode: str = "workbook_match",
    section_rule_overrides: dict[str, dict] | None = None,
) -> list[dict]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not (merge_existing and output_path.exists()):
        copy_workbook_preserve_template(workbook_path, output_path)

    doc = ezdxf.readfile(dxf_path)
    sections = _resolve_sections(workbook_path, section_ids)
    summaries: list[dict] = []
    row_updates: list[tuple[int, dict[int, object]]] = []

    for section in sections:
        if not section.rows:
            summaries.append({"section_id": section.section_id, "error": "section not found in workbook"})
            continue

        vp_spec = (viewport_overrides or {}).get(section.section_id) or _viewport_spec_for_section(section)
        tag_names = [r.tag for r in section.rows]
        viewport = find_viewport(
            doc,
            section_id=section.section_id,
            title_patterns=list(vp_spec.patterns),
            exclude_substrings=list(vp_spec.exclude),
            allowed_tags={t.upper() for t in tag_names},
        )
        wb_lookup = {r.tag: r for r in section.rows}
        sec_rule = (section_rule_overrides or {}).get(section.section_id, {})
        layer_candidates = set(sec_rule.get("layer_candidates") or [])
        thickness_override = sec_rule.get("thickness_m")
        bindings = bind_workbook_tags(
            doc,
            viewport,
            tag_names,
            wb_lookup,
            cad_only=cad_only,
            used_handles=set(),
            anchor_xy=None,
            candidate_layers=layer_candidates or None,
        )

        reconciliations = []
        for row in section.rows:
            cad = measure_from_binding(bindings[row.tag], row, cad_only=cad_only)
            if thickness_override is not None:
                t = float(thickness_override)
                cad.thickness_m = t
                if cad.length_or_area is not None:
                    if cad.formula_type == "AREA":
                        cad.concrete_qty = round(cad.length_or_area * t, 6)
                        cad.shuttering_qty = round(cad.length_or_area, 6)
                    elif cad.breadth_or_perimeter is not None:
                        cad.concrete_qty = round(cad.length_or_area * cad.breadth_or_perimeter * t, 6)
                        cad.shuttering_qty = round(cad.length_or_area * cad.breadth_or_perimeter, 6)
            rec = reconcile_row(row, cad, confidence_mode=confidence_mode)
            reconciliations.append(rec)
            rr = row.sheet_row
            row_updates.append(
                (
                    rr,
                    {
                        6: cad.length_or_area,
                        7: cad.breadth_or_perimeter,
                        8: cad.thickness_m,
                        9: cad.concrete_qty,
                        10: cad.shuttering_qty,
                    },
                )
            )

        summary = {
            "section_id": section.section_id,
            "label": section.label,
            "generated_on": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cad_only_binding": cad_only,
            "slab_count": len(section.rows),
            "tags_bound": sum(1 for b in bindings.values() if b.polygon is not None),
            "length_match_count": sum(1 for r in reconciliations if r.length_match),
            "concrete_match_count": sum(1 for r in reconciliations if r.concrete_match),
            "average_confidence_pct": round(
                sum(r.confidence_pct for r in reconciliations) / max(len(reconciliations), 1), 1
            ),
            "ai_agent": AI_AGENT,
            "ai_model": AI_MODEL,
        }
        summaries.append(summary)

    apply_row_updates_to_slabs(output_path, row_updates)

    combined = {
        "generated_on": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cad_only": cad_only,
        "output_workbook": str(output_path),
        "sections": summaries,
    }
    output_path.with_name("template_fill_summary.json").write_text(
        json.dumps(combined, indent=2),
        encoding="utf-8",
    )
    return summaries


def run_b2_pipeline(
    dxf_path: Path,
    workbook_path: Path,
    output_dir: Path,
    *,
    cad_only: bool = True,
) -> dict:
    summaries = run_sections_pipeline(
        dxf_path,
        workbook_path,
        output_dir,
        ["b2_tower", "b2_podium"],
        cad_only=cad_only,
    )
    for s in summaries:
        if s.get("section_id") == "b2_tower":
            return s
    return summaries[0] if summaries else {}


def _write_cad_estimation_xlsx(path, section, measurements, reconciliations, summary) -> None:
    out = Workbook()
    sheet_title = section.label[:31] if section.label else section.section_id
    ws = out.active
    ws.title = sheet_title
    headers = [
        "Floor",
        "Block",
        "S.No",
        "Description",
        "Nos",
        "Length/Area (CAD)",
        "Breadth/Perimeter (CAD)",
        "Thickness (m)",
        "Concrete Qty (CAD)",
        "Shuttering Qty (CAD)",
        "Formula Type (CAD)",
        "Bind Method",
        "Match Workbook",
        "Confidence (%)",
        "AI Agent",
        "AI Model",
    ]
    for i, h in enumerate(headers, 1):
        ws.cell(1, i, h)

    rec_by_tag = {r.tag: r for r in reconciliations}
    for idx, (row, cad) in enumerate(zip(section.rows, measurements), start=2):
        rec = rec_by_tag[row.tag]
        match = rec.length_match and (rec.breadth_match in (True, None)) and rec.concrete_match
        ws.cell(idx, 1, section.floor_name or "")
        ws.cell(idx, 2, section.block_code or section.block_type)
        ws.cell(idx, 3, row.sno)
        ws.cell(idx, 4, row.tag)
        ws.cell(idx, 5, row.nos)
        ws.cell(idx, 6, cad.length_or_area)
        ws.cell(idx, 7, cad.breadth_or_perimeter)
        ws.cell(idx, 8, cad.thickness_m)
        ws.cell(idx, 9, cad.concrete_qty)
        ws.cell(idx, 10, cad.shuttering_qty)
        ws.cell(idx, 11, cad.formula_type)
        ws.cell(idx, 12, cad.bind_method)
        ws.cell(idx, 13, "YES" if match else "NO")
        ws.cell(idx, 14, rec.confidence_pct)
        ws.cell(idx, 15, AI_AGENT)
        ws.cell(idx, 16, AI_MODEL)

    tr = len(section.rows) + 2
    ws.cell(tr, 8, "TOTAL")
    ws.cell(tr, 9, f"=SUM(I2:I{tr-1})")
    ws.cell(tr, 10, f"=SUM(J2:J{tr-1})")
    ws.cell(tr + 1, 1, "Summary")
    ws.cell(tr + 1, 2, json.dumps(summary))
    out.save(path)


def _write_reconciliation_xlsx(path, reconciliations, summary: dict) -> None:
    out = Workbook()
    ws = out.active
    ws.title = "Reconciliation"
    headers = [
        "Tag",
        "Formula",
        "WB Length/Area",
        "CAD Length/Area",
        "Delta L %",
        "WB Breadth",
        "CAD Breadth",
        "WB Concrete",
        "CAD Concrete",
        "Delta Conc %",
        "Length OK",
        "Breadth OK",
        "Concrete OK",
        "Bind Method",
        "Confidence %",
    ]
    for i, h in enumerate(headers, 1):
        ws.cell(1, i, h)

    for idx, r in enumerate(reconciliations, start=2):
        ws.cell(idx, 1, r.tag)
        ws.cell(idx, 2, r.formula_type)
        ws.cell(idx, 3, r.wb_length_or_area)
        ws.cell(idx, 4, r.cad_length_or_area)
        ws.cell(idx, 5, r.delta_length_pct)
        ws.cell(idx, 6, r.wb_breadth)
        ws.cell(idx, 7, r.cad_breadth)
        ws.cell(idx, 8, r.wb_concrete)
        ws.cell(idx, 9, r.cad_concrete)
        ws.cell(idx, 10, r.delta_concrete_pct)
        ws.cell(idx, 11, r.length_match)
        ws.cell(idx, 12, r.breadth_match)
        ws.cell(idx, 13, r.concrete_match)
        ws.cell(idx, 14, r.bind_method)
        ws.cell(idx, 15, r.confidence_pct)

    ws.cell(len(reconciliations) + 3, 1, "Pipeline Summary")
    ws.cell(len(reconciliations) + 3, 2, json.dumps(summary))
    out.save(path)
