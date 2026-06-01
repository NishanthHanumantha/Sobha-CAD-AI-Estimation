"""Generate stakeholder code explanation Word doc for SlabVersion5."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Phase1 Presentation" / "02_SlabVersion5_Code_Explanation.docx"

# (step, title, file, key_code, explanation)
SECTIONS = [
    (
        "1",
        "Start the tool (entry points)",
        "src/run_slab_estimation.py  |  webapp/app.py",
        "main()  ·  api_analyze()  ·  api_finalize()",
        "Two ways to run the same engine: Command Line (PowerShell) or the local web "
        "page. Both pass a DXF file path and options into the estimation pipeline.",
    ),
    (
        "2",
        "Web two-step flow",
        "src/slab_dxf/web_pipeline.py",
        "analyze()  ·  finalize()  ·  RunOptions.from_form()",
        "The browser cannot pause for keyboard input mid-run. Analyze produces a "
        "preview and lists LLM proposals; finalize applies user confirmations and "
        "writes the final Excel file.",
    ),
    (
        "3",
        "User confirmation layer",
        "src/slab_dxf/responders.py",
        "ConsoleResponder  ·  AutoResponder  ·  DictResponder",
        "Abstracts “ask the user” decisions: slab thickness, tag corrections, manual "
        "areas. CLI uses interactive prompts; web analyze uses AutoResponder; web "
        "finalize uses DictResponder with form data.",
    ),
    (
        "4",
        "Core orchestrator",
        "src/slab_dxf/dxf_only.py",
        "run_dxf_only_report()",
        "Main pipeline: read DXF → split by floor → extract tags/outlines → bind → "
        "measure → write Excel and diagnostics JSON. Every entry point ends here.",
    ),
    (
        "5",
        "Read the drawing",
        "src/slab_dxf/dxf_only.py  (via ezdxf library)",
        "ezdxf.readfile()",
        "Opens the uploaded DXF and exposes modelspace entities (lines, polylines, "
        "text, tags). No quantities are computed until later deterministic steps.",
    ),
    (
        "6",
        "Find floor plans on the sheet",
        "src/slab_dxf/dxf_only.py",
        "discover_floor_titles()  ·  _assign_by_region()",
        "Scans TEXT/MTEXT for titles like “GROUND FLOOR FRAMING PLAN”. Assigns each "
        "slab tag and outline to the nearest floor region so multi-floor sheets "
        "produce separate tables.",
    ),
    (
        "7",
        "Extract slab tags and outlines",
        "src/slab_dxf/binder.py  ·  src/slab_dxf/cad_extras.py",
        "extract_tags_in_viewport_by_names()  ·  extract_slab_polygons()",
        "Finds S-tags (S1, S2, …) and closed polylines on slab layers (e.g. Wall, "
        "HATCH). Filters out beams, columns, and label boxes that are not full slabs.",
    ),
    (
        "8",
        "Optional LLM assist (text only)",
        "src/slab_dxf/deepseek_client.py  ·  dxf_only._llm_normalize_tags()",
        "propose_assumption()  ·  suggest_tag_correction()",
        "DeepSeek may suggest mistyped tag fixes or a thickness when the drawing "
        "note is missing. Guardrail: LLM never changes geometry or computes "
        "quantities — only naming and assumptions, with confidence scores.",
    ),
    (
        "9",
        "Resolve slab thickness",
        "src/slab_dxf/dxf_notes.py  ·  dxf_only._resolve_thickness()",
        "thickness_near_title()",
        "Reads notes such as “ALL SLABS ARE 150mm THK” near the floor title. Falls "
        "back to default thickness or LLM/user-confirmed value when no note exists.",
    ),
    (
        "10",
        "Match tags to slab shapes",
        "src/slab_dxf/binder.py  ·  dxf_only._bind_floor_tags()",
        "bind_tags_cad_only()  ·  grid_match / point_inside / nearest",
        "Links each S-tag to one closed outline: prefer tag inside polygon, else "
        "nearest viable slab. Unbound tags are flagged in diagnostics.",
    ),
    (
        "11",
        "Measure slab geometry",
        "src/slab_dxf/geometry.py  ·  src/slab_dxf/measure.py",
        "effective_slab_dims()  ·  measure_from_binding()  ·  infer_formula_type()",
        "Computes length, breadth, and area from the bound polygon. Rectangular "
        "slabs use L×B; irregular shapes use true polygon area (shoelace). A 5% "
        "safety cap prevents bounding-box over-measurement.",
    ),
    (
        "12",
        "Calculate quantities",
        "src/slab_dxf/measure.py",
        "CadMeasurement  (concrete_qty, shuttering_qty)",
        "Concrete (m³) = plan area × thickness. Shuttering (m²) = plan area (bottom "
        "soffit). Values rounded to 2 decimals in Excel; full precision kept in JSON.",
    ),
    (
        "13",
        "Write outputs",
        "src/slab_dxf/dxf_only.py",
        "_write_report_xlsx()",
        "Produces per-floor Excel sheets (Slabs + summary) and a diagnostics JSON "
        "with bound/unbound counts, thickness, and LLM audit fields.",
    ),
    (
        "14",
        "Supporting utilities (Phase 2)",
        "src/slab_dxf/panelize.py  ·  scripts/split_dxf_by_floor.py",
        "reconstruct_panels()  ·  split_dxf_by_floor()",
        "Deferred for Phase 1 UI: rebuild slabs from open framing lines, and split "
        "multi-floor DXFs into separate files. Code exists but is not enabled in "
        "the current web tool.",
    ),
]


def _add_code_line(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.name = "Consolas"
    run.font.size = Pt(9)


def build() -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    title = doc.add_heading("SlabVersion5 — Code Explanation (Stakeholders)", level=0)
    title.alignment = WD_PARAGRAPH_ALIGNMENT.CENTER

    doc.add_paragraph(
        "This document explains the important modules in SlabVersion5 in the order "
        "a drawing is processed: from upload/CLI through floor detection, binding, "
        "measurement, and Excel output."
    )
    doc.add_paragraph(
        "Phase 1 focus: closed slab outlines with S-tags, optional DeepSeek for "
        "assumptions only, CLI or web interface."
    )

    doc.add_heading("Processing order (chronological)", level=1)

    for step, heading, file_path, key_code, explanation in SECTIONS:
        doc.add_heading(f"Step {step}: {heading}", level=2)
        p = doc.add_paragraph()
        p.add_run("File: ").bold = True
        p.add_run(file_path)
        p = doc.add_paragraph()
        p.add_run("Key code: ").bold = True
        _add_code_line(doc, key_code)
        doc.add_paragraph(explanation)

    doc.add_heading("Outputs produced", level=1)
    doc.add_paragraph("<drawing_name>_estimate.xlsx — quantity take-off for estimators")
    doc.add_paragraph(
        "<drawing_name>_estimate_diagnostics.json — audit trail (bound tags, "
        "thickness, LLM actions, full-precision totals)"
    )

    doc.add_heading("What the LLM does NOT do", level=1)
    for item in [
        "Does not read or alter DXF geometry",
        "Does not compute areas, concrete, or shuttering",
        "Does not replace the binding or measurement engine",
        "Only proposes tag spelling fixes and thickness when notes are missing",
    ]:
        doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("How to run (reference)", level=1)
    doc.add_paragraph("CLI:")
    _add_code_line(
        doc,
        'python src/run_slab_estimation.py --use-llm --dxf "drawing.dxf" --output "Output/estimate.xlsx"',
    )
    doc.add_paragraph("Web:")
    _add_code_line(doc, "python webapp/app.py   →   open http://127.0.0.1:5000")

    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print(path)
