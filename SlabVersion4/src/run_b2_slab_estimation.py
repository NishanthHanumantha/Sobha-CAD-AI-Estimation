"""
Run slab CAD estimation: viewport segmentation, CAD-only tag binding, measurement,
and workbook reconciliation.

Examples:
  python src/run_b2_slab_estimation.py
  python src/run_b2_slab_estimation.py --sections b2_tower b2_podium b1_tower
  python src/run_b2_slab_estimation.py --all-enabled
  python src/run_b2_slab_estimation.py --hybrid   # legacy workbook-assisted binding
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from compare_slab_outputs import compare_workbooks
from slab_dxf.pipeline import run_b2_pipeline, run_sections_into_template, run_sections_pipeline
from slab_dxf.llm_mapper import map_sections_with_gemini, map_sections_without_llm
from slab_dxf.estimator_align import run_expected_template_pipeline
from slab_dxf.dxf_only import run_dxf_only_report
from slab_dxf.project_rules import bootstrap_project_rules, load_project_rules, to_viewport_overrides
from slab_dxf.xlsx_clean import copy_workbook_preserve_template, strip_external_links
from slab_dxf.sections import ENABLED_SECTIONS, LOW_CONFIDENCE_RETUNE_SECTIONS
from slab_dxf.workbook import load_all_sections

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DXF = ROOT / "data reference" / "Slab" / (
    "Slab-02.dxf"
)
DEFAULT_WORKBOOK = ROOT / "data reference" / "Slab" / "Slab - Working Sheet.xlsx"
OUTPUT_DIR_V1 = ROOT / "Output1"
OUTPUT_DIR_V2 = ROOT / "Output2"
OUTPUT_DIR = OUTPUT_DIR_V2  # JSON audits / section pipeline (current default)
DEFAULT_TEMPLATE_OUT = OUTPUT_DIR_V1 / "SLAB_WS_Output_2.xlsx"
DEFAULT_EXPECTED_OUT = OUTPUT_DIR_V2 / "SLAB2_expected_aligned.xlsx"


def main() -> None:
    parser = argparse.ArgumentParser(description="Slab CAD estimation pipeline")
    parser.add_argument(
        "--dxf",
        type=Path,
        default=DEFAULT_DXF,
        help="Input slab DXF drawing (default: data reference/Slab/Slab-02.dxf)",
    )
    parser.add_argument(
        "--workbook",
        type=Path,
        default=DEFAULT_WORKBOOK,
        help="Working-sheet workbook for section discovery (section pipeline modes)",
    )
    parser.add_argument(
        "--dxf-only",
        action="store_true",
        help="Auto-discover and measure all slabs straight from --dxf (no workbook)",
    )
    parser.add_argument(
        "--default-thickness",
        type=float,
        default=0.2,
        help="Fallback slab thickness in metres when DXF has no thickness note (--dxf-only)",
    )
    parser.add_argument(
        "--only-title",
        type=str,
        default=None,
        help="With --dxf-only: process only the drawing block headed by a title "
        "containing this text (e.g. 'SLAB WORKING DWG'); ignore all other plans",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="With --dxf-only: use DeepSeek (needs DEEPSEEK_API_KEY) to fix "
        "mistyped slab tags (e.g. B1 -> S1) before binding. Geometry stays "
        "deterministic; each fix passes a confidence + confirmation gate",
    )
    parser.add_argument(
        "--reconstruct-panels",
        action="store_true",
        help="With --dxf-only: rebuild slab panels by polygonising the open "
        "framing-line web (layer S_FRAMES etc.) via shapely. Use for drawings "
        "whose slabs are not drawn as closed panels (e.g. Slab-01/02/07)",
    )
    parser.add_argument(
        "--frame-layers",
        default=None,
        help="With --reconstruct-panels: comma-separated layer names that form "
        "the slab-boundary web, overriding auto-detection (e.g. "
        "\"so-str-beam,S-DETL-THIN,STR-COL,S-FLOOR\" for Slab-05)",
    )
    parser.add_argument(
        "--snap-tol-mm",
        type=float,
        default=50.0,
        help="With --reconstruct-panels: weld framing-line endpoints within this "
        "many mm before polygonising, to close drafting gaps (default 50)",
    )
    parser.add_argument(
        "--sections",
        nargs="*",
        default=["b2_tower", "b2_podium"],
        help="Section ids to process (see --list-sections)",
    )
    parser.add_argument(
        "--all-enabled",
        action="store_true",
        help=f"Run all enabled sections: {', '.join(ENABLED_SECTIONS)}",
    )
    parser.add_argument(
        "--all-sections",
        action="store_true",
        help="Run all sections discovered in workbook (best-effort viewport matching)",
    )
    parser.add_argument(
        "--list-sections",
        action="store_true",
        help="List section ids discovered in the workbook",
    )
    parser.add_argument(
        "--dump-sections-index",
        action="store_true",
        help="Write Output1/sections_index.json from workbook section metadata",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Use workbook-assisted binding (not pure CAD-only)",
    )
    parser.add_argument(
        "--write-into-template",
        action="store_true",
        help="Write CAD quantities into a copied workbook template",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output workbook path (default: Output1 for template fill, Output2 for expected-template fill)",
    )
    parser.add_argument(
        "--write-into-expected-template",
        action="store_true",
        help="Fill estimator-style expected workbook layout directly from DXF",
    )
    parser.add_argument(
        "--expected-template",
        type=Path,
        default=ROOT / "Expected Output for Comparision" / "Slab-02.xlsx",
        help="Estimator workbook layout to fill when using --write-into-expected-template",
    )
    parser.add_argument(
        "--retune-lowest5",
        action="store_true",
        help="Re-run only the 5 lowest-confidence sections into existing --output workbook",
    )
    parser.add_argument(
        "--sanitize-xlsx",
        type=Path,
        default=None,
        help="Remove broken external workbook links from an existing xlsx (no CAD run)",
    )
    parser.add_argument(
        "--auto-map-llm",
        action="store_true",
        help="Use Gemini to map workbook sections to DXF title tokens automatically",
    )
    parser.add_argument(
        "--auto-map-fallback",
        choices=["off", "deterministic"],
        default="deterministic",
        help="Fallback behavior if --auto-map-llm fails",
    )
    parser.add_argument(
        "--gemini-model",
        default="gemini-2.5-flash",
        help="Gemini model name for --auto-map-llm",
    )
    parser.add_argument(
        "--llm-audit-json",
        type=Path,
        default=OUTPUT_DIR_V2 / "llm_mapping_audit.json",
        help="Where to write LLM mapping audit JSON",
    )
    parser.add_argument(
        "--confidence-mode",
        choices=["workbook_match", "new_drawing"],
        default="workbook_match",
        help="Confidence scoring mode",
    )
    parser.add_argument(
        "--calibrate-against",
        type=Path,
        default=None,
        help="Expected workbook path to compare against output after run",
    )
    parser.add_argument(
        "--calibration-report",
        type=Path,
        default=OUTPUT_DIR_V2 / "slab_comparison_report.json",
        help="Where to write calibration comparison report JSON",
    )
    parser.add_argument(
        "--bootstrap-project-config",
        type=Path,
        default=None,
        help="Create generic project bootstrap config JSON and exit",
    )
    parser.add_argument(
        "--project-config",
        type=Path,
        default=None,
        help="Use project config JSON for section mapping, layers, thickness",
    )
    args = parser.parse_args()

    DXF = args.dxf if args.dxf.is_absolute() else ROOT / args.dxf
    WORKBOOK = args.workbook if args.workbook.is_absolute() else ROOT / args.workbook
    if not DXF.exists():
        raise FileNotFoundError(f"Input DXF not found: {DXF}")
    print(f"Input DXF: {DXF}")

    if args.dxf_only:
        out = (
            args.output
            if args.output is not None
            else OUTPUT_DIR_V2 / (DXF.stem + "_dxf_only.xlsx")
        )
        out = out if out.is_absolute() else ROOT / out
        summary = run_dxf_only_report(
            DXF,
            out,
            default_thickness_m=args.default_thickness,
            margin_mm=250_000.0,
            title_filter=args.only_title,
            use_llm=args.use_llm,
            reconstruct_panels=args.reconstruct_panels,
            frame_layers=(
                {s.strip() for s in args.frame_layers.split(",") if s.strip()}
                if args.frame_layers
                else None
            ),
            snap_tol_mm=args.snap_tol_mm,
        )
        print("DXF-only slab extraction complete.")
        print(f"  Report: {out}")
        print(f"  Floors detected: {summary['floors_detected']}")
        print(f"  Slabs total: {summary['slabs_total']} (bound: {summary['slabs_bound']})")
        print(f"  Total concrete: {summary['total_concrete_m3']} m3")
        print(f"  Total shuttering: {summary['total_shuttering_m2']} m2")
        corrections = summary.get("llm_tag_corrections") or []
        if corrections:
            print(f"  LLM tag corrections ({len(corrections)}):")
            for c in corrections:
                flag = "auto" if c.get("auto_applied") else "confirmed"
                print(f"    {c['from']} -> {c['to']} ({c['confidence']:.0%}, {flag})")
        elif args.use_llm:
            print("  LLM tag corrections: none (no suspect tags / key not set)")
        assumptions = summary.get("llm_assumptions") or []
        if assumptions:
            print(f"  LLM assumptions ({len(assumptions)}):")
            for a in assumptions:
                print(
                    f"    [{a.get('floor', '?')}] thickness = {a.get('final_mm')} mm "
                    f"({a.get('decision')}; suggested {a.get('suggested_mm')} mm "
                    f"@ {a.get('confidence', 0):.0%})"
                )
        manual = summary.get("manual_entries") or []
        if manual:
            print(f"  Manual slab entries ({len(manual)}):")
            for mn in manual:
                print(
                    f"    [{mn['floor']}] {mn['panels']} panel(s), "
                    f"{mn['area_m2']} m2 @ {mn['thickness_m'] * 1000:.0f} mm"
                )
        binds = summary.get("llm_bindings") or []
        if binds:
            applied = [b for b in binds if b.get("accepted")]
            print(f"  LLM fallback bindings ({len(applied)}/{len(binds)} applied):")
            for b in binds:
                status = (
                    f"-> {b['accepted']} @ {b.get('bind_distance_m')} m"
                    if b.get("accepted")
                    else "declined"
                )
                print(
                    f"    {b['tag']} ({b['candidates']} candidates, "
                    f"{b.get('confidence', 0):.0%}) {status}"
                )
        for f in summary["floors"]:
            print(
                f"    [{f['floor'][:45]}] tags={f['tag_instances']} "
                f"bound={f['bound']} inside={f['bound_inside']} "
                f"polys={f['polygons_viable']}/{f['polygons_total']} thk={f['thickness_m']}"
            )
        return

    if args.sanitize_xlsx:
        target = args.sanitize_xlsx if args.sanitize_xlsx.is_absolute() else ROOT / args.sanitize_xlsx
        tmp = target.with_name(target.stem + "_sanitized" + target.suffix)
        out = copy_workbook_preserve_template(target, tmp)
        print(f"Sanitized workbook: {out}")
        return

    if args.bootstrap_project_config:
        cfg_path = args.bootstrap_project_config if args.bootstrap_project_config.is_absolute() else ROOT / args.bootstrap_project_config
        cfg = bootstrap_project_rules(DXF, WORKBOOK)
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(cfg.to_json(), encoding="utf-8")
        print(f"Project bootstrap config: {cfg_path}")
        print(f"Sections in config: {len(cfg.section_ids)}")
        return

    if args.list_sections:
        sections = load_all_sections(WORKBOOK)
        for sec in sections:
            mapped = "yes" if sec.section_id in ENABLED_SECTIONS else "no"
            print(
                f"{sec.section_id:24} | {len(sec.rows):3} slabs | enabled={mapped} | {sec.label[:50]}"
            )
        if args.dump_sections_index:
            OUTPUT_DIR_V1.mkdir(parents=True, exist_ok=True)
            index_data = [
                {
                    "section_id": sec.section_id,
                    "label": sec.label,
                    "floor_name": sec.floor_name,
                    "block_type": sec.block_type,
                    "block_code": sec.block_code,
                    "slab_count": len(sec.rows),
                    "start_row": min(r.sheet_row for r in sec.rows),
                    "end_row": max(r.sheet_row for r in sec.rows),
                }
                for sec in sections
                if sec.rows
            ]
            (OUTPUT_DIR_V1 / "sections_index.json").write_text(
                json.dumps(index_data, indent=2),
                encoding="utf-8",
            )
            print(f"  Sections index: {OUTPUT_DIR_V1 / 'sections_index.json'}")
        return

    if args.retune_lowest5:
        section_ids = list(LOW_CONFIDENCE_RETUNE_SECTIONS)
    elif args.all_sections:
        section_ids = [s.section_id for s in load_all_sections(WORKBOOK)]
    elif args.all_enabled:
        section_ids = list(ENABLED_SECTIONS)
    else:
        section_ids = args.sections
    cad_only = not args.hybrid
    if args.output is None:
        output_path = (
            DEFAULT_EXPECTED_OUT
            if args.write_into_expected_template
            else DEFAULT_TEMPLATE_OUT
        )
    else:
        output_path = args.output if args.output.is_absolute() else ROOT / args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    viewport_overrides = None
    section_rule_overrides = None

    if args.project_config:
        cfg_path = args.project_config if args.project_config.is_absolute() else ROOT / args.project_config
        cfg = load_project_rules(cfg_path)
        viewport_overrides = to_viewport_overrides(cfg)
        section_rule_overrides = {
            sid: {
                "thickness_m": cfg.section_rules[sid].thickness_m,
                "layer_candidates": cfg.section_rules[sid].layer_candidates,
            }
            for sid in cfg.section_ids
            if sid in cfg.section_rules
        }
        if cfg.section_ids:
            section_ids = list(cfg.section_ids)
        print(f"Loaded project config: {cfg_path}")
        if args.confidence_mode == "workbook_match":
            args.confidence_mode = "new_drawing"
            print("Confidence mode auto-set to: new_drawing")

    if args.auto_map_llm:
        try:
            llm_res = map_sections_with_gemini(
                DXF,
                WORKBOOK,
                model=args.gemini_model,
            )
        except Exception as ex:
            if args.auto_map_fallback == "deterministic":
                print(f"LLM auto-mapping failed: {ex}")
                print("Falling back to deterministic section mapping...")
                llm_res = map_sections_without_llm(DXF, WORKBOOK)
            else:
                raise RuntimeError(
                    f"LLM auto-mapping failed: {ex}. "
                    "Set GEMINI_API_KEY and/or run with manual --sections."
                ) from ex
        section_ids = list(llm_res.section_ids)
        viewport_overrides = dict(llm_res.overrides)
        if args.auto_map_fallback == "deterministic":
            # Stabilize mapping across runs by unioning with deterministic result.
            det_res = map_sections_without_llm(DXF, WORKBOOK)
            for sid in det_res.section_ids:
                if sid not in section_ids:
                    section_ids.append(sid)
                if sid not in viewport_overrides and sid in det_res.overrides:
                    viewport_overrides[sid] = det_res.overrides[sid]
        audit_path = args.llm_audit_json if args.llm_audit_json.is_absolute() else ROOT / args.llm_audit_json
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(
            json.dumps(
                {
                    "dxf": str(DXF),
                    "workbook": str(WORKBOOK),
                    "section_ids": section_ids,
                    "overrides": {
                        k: {"patterns": list(v.patterns), "exclude": list(v.exclude)}
                        for k, v in (viewport_overrides or {}).items()
                    },
                    "raw_response": llm_res.raw_response,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"LLM mapped sections: {', '.join(section_ids)}")
        print(f"LLM mapping audit: {audit_path}")
        if args.confidence_mode == "workbook_match":
            # For new drawings, workbook comparison inflates mismatch penalty.
            args.confidence_mode = "new_drawing"
            print("Confidence mode auto-set to: new_drawing")

    if args.write_into_template:
        summaries = run_sections_into_template(
            DXF,
            WORKBOOK,
            output_path,
            section_ids,
            cad_only=cad_only,
            merge_existing=args.retune_lowest5,
            viewport_overrides=viewport_overrides,
            confidence_mode=args.confidence_mode,
            section_rule_overrides=section_rule_overrides,
        )
    elif args.write_into_expected_template:
        expected_template = args.expected_template if args.expected_template.is_absolute() else ROOT / args.expected_template
        summary = run_expected_template_pipeline(
            DXF,
            expected_template,
            output_path,
        )
        summaries = summary.get("sections", [])
    elif section_ids == ["b2_tower"] and not args.all_enabled and not args.all_sections:
        summary = run_b2_pipeline(DXF, WORKBOOK, OUTPUT_DIR, cad_only=cad_only)
        summaries = [summary]
    else:
        summaries = run_sections_pipeline(
            DXF,
            WORKBOOK,
            OUTPUT_DIR,
            section_ids,
            cad_only=cad_only,
            viewport_overrides=viewport_overrides,
            confidence_mode=args.confidence_mode,
            section_rule_overrides=section_rule_overrides,
        )

    print("Slab CAD pipeline complete.")
    print(f"  Mode: {'CAD-only' if cad_only else 'hybrid (workbook-assisted)'}")
    if args.write_into_template:
        print(f"  Template output: {output_path}")
    for s in summaries:
        if "error" in s:
            print(f"  [{s.get('section_id')}] ERROR: {s['error']}")
            continue
        print(
            f"  [{s.get('section_id')}] slabs={s.get('slab_count')} "
            f"bound={s.get('tags_bound')} "
            f"L-match={s.get('length_match_count')} "
            f"conc-match={s.get('concrete_match_count')} "
            f"conf={s.get('average_confidence_pct')}%"
        )

    if args.calibrate_against:
        expected_path = (
            args.calibrate_against
            if args.calibrate_against.is_absolute()
            else ROOT / args.calibrate_against
        )
        report_path = (
            args.calibration_report
            if args.calibration_report.is_absolute()
            else ROOT / args.calibration_report
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report = compare_workbooks(output_path, expected_path)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Calibration report: {report_path}")
        for col in ("F", "G", "H", "I", "J"):
            m = report["metrics"][col]
            print(f"  [{col}] n={m['n']} mae={m['mae']} mape={m['mape_pct']}")


if __name__ == "__main__":
    main()
