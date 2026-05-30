"""Build a downloadable Word document of the slab-estimation flowcharts.

Renders three Mermaid diagrams to PNG via mermaid.ink, then assembles them
into a .docx with python-docx. Run:  python scripts/build_flowchart_doc.py
"""

from __future__ import annotations

import base64
import urllib.request
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = ROOT / "docs" / "_flow_img"
OUT_DOCX = ROOT / "docs" / "Slab_Estimation_Flowchart.docx"

DIAGRAMS = {
    "1_end_to_end": (
        "End-to-end estimation engine",
        """flowchart TD
  A([DXF drawing]) --> B[Parse with ezdxf]
  B --> C{use_llm?}
  C -- yes --> D[Use Case 3: fix mistyped tags B1 to S1<br/>guardrails: layer / series / distance]
  C -- no --> E[Collect slab geometry]
  D --> E
  E --> F{reconstruct_panels?}
  F -- no --> G[Read closed polygons directly]
  F -- yes --> H[Polygonize open framing web<br/>shapely + endpoint snap]
  G --> I[Discover floor titles<br/>filter out NOTES blocks]
  H --> I
  I --> J{Assign panels to floors}
  J --> K[Region clustering<br/>Union-Find + bbox gap]
  J --> L[Nearest-title fallback]
  K --> M[For each floor]
  L --> M
  M --> N[Resolve thickness<br/>note then LLM assume then default]
  N --> O{Floor has slab tags?}
  O -- yes --> P[Bind tags 1:1 to panels<br/>+ Use Case 2 LLM fallback]
  O -- no --> Q[Use Case 1: manual area entry]
  P --> R[Compute concrete + shuttering]
  Q --> R
  R --> S([Excel workbook + diagnostics])
""",
    ),
    "2_geometry": (
        "Geometry decision (where the recent fixes live)",
        """flowchart TD
  A[Slab layer entities] --> B{Closed polygons available?}
  B -- enough --> C[Use them directly as panels]
  B -- few or none --> D[Detect framing layers<br/>BEAM / FLOOR / FRAME<br/>exclude DIM / TEXT / HATCH]
  D --> E[Collect line segments]
  E --> F[unary_union nodes the network]
  F --> G[snap endpoints<br/>snap_tol_mm = 50]
  G --> H[shapely.ops.polygonize]
  H --> I[Filter viable panels<br/>by area + layer]
  C --> J[Per-floor thickness<br/>from nearest THK note]
  I --> J
  J --> K[Region clustering<br/>group connected panels]
  K --> L[Assign each region to a floor title]
""",
    ),
    "3_web": (
        "Web tool: analyze then confirm then finalize",
        """flowchart TD
  A([User uploads DXF in browser]) --> B[POST /api/analyze]
  B --> C[AutoResponder runs the engine<br/>non-blocking]
  C --> D[Preliminary estimate +<br/>proposals JSON]
  D --> E[UI shows assumptions<br/>thickness / tag fixes / manual areas]
  E --> F[User confirms or edits values]
  F --> G[POST /api/finalize]
  G --> H[DictResponder applies<br/>the user confirmations]
  H --> I[Same engine recomputes deterministically]
  I --> J([Download Excel workbook])
""",
    ),
}


def render(slug: str, code: str, dest: Path) -> None:
    payload = base64.urlsafe_b64encode(code.encode("utf-8")).decode("ascii")
    url = f"https://mermaid.ink/img/{payload}?type=png&bgColor=FFFFFF&width=1600"
    req = urllib.request.Request(url, headers={"User-Agent": "slab-doc/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    dest.write_bytes(data)
    print(f"  rendered {slug}: {len(data)} bytes")


def main() -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)

    print("Rendering diagrams via mermaid.ink ...")
    images: dict[str, Path] = {}
    for slug, (_title, code) in DIAGRAMS.items():
        png = IMG_DIR / f"{slug}.png"
        render(slug, code, png)
        images[slug] = png

    doc = Document()

    # --- Cover / title ---
    title = doc.add_heading("Sobha Slab Concrete Estimation", level=0)
    sub = doc.add_paragraph("DXF-only estimation engine with DeepSeek LLM assist - System Flowcharts")
    sub.runs[0].italic = True
    doc.add_paragraph()

    intro = doc.add_paragraph()
    intro.add_run(
        "This document explains how the slab estimation tool turns a structural DXF "
        "drawing into a concrete + shuttering estimate. Geometry and quantities are "
        "always computed deterministically; the LLM only proposes text/naming and "
        "assumptions (thickness, mistyped tags, unbound items), and every proposal is "
        "confidence-gated and confirmed by a human."
    )
    doc.add_paragraph()

    sections = [
        (
            "1. End-to-end estimation engine",
            "1_end_to_end",
            "The full pipeline from DXF input to the Excel workbook. The three LLM "
            "use-cases sit alongside the deterministic geometry path: Use Case 3 (tag "
            "correction) early, Use Case 1 (thickness assumption / manual area) and Use "
            "Case 2 (binding fallback) per floor.",
        ),
        (
            "2. Geometry decision (where the recent fixes live)",
            "2_geometry",
            "How panels are obtained. When a drawing has few/no closed polygons (open "
            "framing-line conventions, e.g. Slab-01/02/07), the framing-line polygonizer "
            "reconstructs closed panels from the line network (union + endpoint snap + "
            "shapely.ops.polygonize), then per-floor thickness and region clustering "
            "assign panels to the correct floor.",
        ),
        (
            "3. Web tool: analyze, confirm, finalize",
            "3_web",
            "The browser cannot block on input() prompts, so the same engine runs in two "
            "non-blocking passes via the Responder abstraction: an AutoResponder produces "
            "a preliminary estimate plus a list of proposals, the user confirms/edits, then "
            "a DictResponder re-runs the engine to write the final workbook.",
        ),
    ]

    for i, (heading, slug, desc) in enumerate(sections):
        doc.add_heading(heading, level=1)
        doc.add_paragraph(desc)
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(str(images[slug]), width=Inches(6.3))
        if i < len(sections) - 1:
            doc.add_page_break()

    # --- Responder table appendix ---
    doc.add_page_break()
    doc.add_heading("Appendix: the Responder abstraction", level=1)
    doc.add_paragraph(
        "One estimation engine, three interaction backends. This is what lets the same "
        "code serve both the CLI and the web tool."
    )
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    hdr[0].text = "Responder"
    hdr[1].text = "Used by"
    hdr[2].text = "Behaviour"
    rows = [
        ("ConsoleResponder", "CLI (interactive)", "Original input() prompts for thickness, tag fixes, manual areas."),
        ("AutoResponder", "Web 'analyze' pass", "Never blocks; records every proposal and auto-applies only high-confidence items for a realistic preview."),
        ("DictResponder", "Web 'finalize' pass", "Applies the user's confirmed thicknesses, accepted tag fixes and typed areas, then writes Excel."),
    ]
    for name, used, beh in rows:
        c = table.add_row().cells
        c[0].text = name
        c[1].text = used
        c[2].text = beh

    doc.add_paragraph()
    doc.add_heading("Guardrails (always on)", level=2)
    for g in [
        "LLM never touches geometry or computed quantities - only text, naming and assumptions.",
        "Tag corrections are filtered by layer, by coherent-series check and by distance before auto-apply.",
        "Thickness assumptions fall back to the per-floor note, then LLM suggestion, then a safe default.",
        "Every proposal is confidence-gated and surfaced for human confirmation.",
    ]:
        doc.add_paragraph(g, style="List Bullet")

    doc.save(str(OUT_DOCX))
    print(f"\nSaved: {OUT_DOCX}")


if __name__ == "__main__":
    main()
