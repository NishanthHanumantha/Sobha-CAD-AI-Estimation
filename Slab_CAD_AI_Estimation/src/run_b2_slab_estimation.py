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

from slab_dxf.pipeline import run_b2_pipeline, run_sections_into_template, run_sections_pipeline
from slab_dxf.xlsx_clean import copy_workbook_preserve_template, strip_external_links
from slab_dxf.sections import ENABLED_SECTIONS, LOW_CONFIDENCE_RETUNE_SECTIONS
from slab_dxf.workbook import load_all_sections

ROOT = Path(__file__).resolve().parents[1]
DXF = ROOT / "data reference" / "Slab" / (
    "INIZIO ALL LVLS TYPICAL FLOOR FRAMING PLAN 10-04-2026 - Working for Slab.dxf"
)
WORKBOOK = ROOT / "data reference" / "Slab" / "Slab - Working Sheet.xlsx"
OUTPUT_DIR = ROOT / "output"
DEFAULT_TEMPLATE_OUT = OUTPUT_DIR / "SLAB_WS_Output_1.xlsx"


def main() -> None:
    parser = argparse.ArgumentParser(description="Slab CAD estimation pipeline")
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
        help="Write output/sections_index.json from workbook section metadata",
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
        default=DEFAULT_TEMPLATE_OUT,
        help="Output workbook path when using --write-into-template",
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
    args = parser.parse_args()

    if args.sanitize_xlsx:
        target = args.sanitize_xlsx if args.sanitize_xlsx.is_absolute() else ROOT / args.sanitize_xlsx
        tmp = target.with_name(target.stem + "_sanitized" + target.suffix)
        out = copy_workbook_preserve_template(target, tmp)
        print(f"Sanitized workbook: {out}")
        return

    if args.list_sections:
        sections = load_all_sections(WORKBOOK)
        for sec in sections:
            mapped = "yes" if sec.section_id in ENABLED_SECTIONS else "no"
            print(
                f"{sec.section_id:24} | {len(sec.rows):3} slabs | enabled={mapped} | {sec.label[:50]}"
            )
        if args.dump_sections_index:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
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
            (OUTPUT_DIR / "sections_index.json").write_text(
                json.dumps(index_data, indent=2),
                encoding="utf-8",
            )
            print(f"  Sections index: {OUTPUT_DIR / 'sections_index.json'}")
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
    output_path = args.output if args.output.is_absolute() else ROOT / args.output

    if args.write_into_template:
        summaries = run_sections_into_template(
            DXF,
            WORKBOOK,
            output_path,
            section_ids,
            cad_only=cad_only,
            merge_existing=args.retune_lowest5,
        )
    elif section_ids == ["b2_tower"] and not args.all_enabled and not args.all_sections:
        summary = run_b2_pipeline(DXF, WORKBOOK, OUTPUT_DIR, cad_only=cad_only)
        summaries = [summary]
    else:
        summaries = run_sections_pipeline(
            DXF, WORKBOOK, OUTPUT_DIR, section_ids, cad_only=cad_only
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


if __name__ == "__main__":
    main()
