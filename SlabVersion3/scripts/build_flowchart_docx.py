"""
Render the current working-model pipeline as a color-coded flowchart image
and embed it in a downloadable Word file.

Run:  python scripts/build_flowchart_docx.py
Output: docs/Pipeline_Flowchart.docx  (+ docs/pipeline_main.png, docs/pipeline_llm.png)
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(parents=True, exist_ok=True)

# palette: (fill, edge)
PY = ("#dbeafe", "#1d4ed8")
LLM = ("#fef3c7", "#b45309")
IO = ("#d1fae5", "#047857")
DEC = ("#ede9fe", "#6d28d9")


def _box(ax, x, y, w, h, text, kind, fontsize=10.5):
    fill, edge = kind
    shape = "round4,pad=0.02,rounding_size=0.06"
    if kind is DEC:
        shape = "round,pad=0.02"
    p = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle=shape, linewidth=2, facecolor=fill, edgecolor=edge,
    )
    ax.add_patch(p)
    ax.text(
        x, y, text, ha="center", va="center", fontsize=fontsize,
        color="#0f172a", wrap=True, zorder=5,
    )
    return (x, y, w, h)


def _arrow(ax, p_from, p_to, label="", side="bottom"):
    x0, y0, w0, h0 = p_from
    x1, y1, w1, h1 = p_to
    # default: from bottom of source to top of dest
    sx, sy = x0, y0 - h0 / 2
    tx, ty = x1, y1 + h1 / 2
    if side == "right":
        sx, sy = x0 + w0 / 2, y0
        tx, ty = x1 - w1 / 2, y1
    elif side == "left":
        sx, sy = x0 - w0 / 2, y0
        tx, ty = x1 + w1 / 2, y1
    a = FancyArrowPatch(
        (sx, sy), (tx, ty), arrowstyle="-|>", mutation_scale=16,
        linewidth=1.6, color="#475569", shrinkA=0, shrinkB=0,
        connectionstyle="arc3,rad=0",
    )
    ax.add_patch(a)
    if label:
        ax.text(
            (sx + tx) / 2 + 0.12, (sy + ty) / 2, label, fontsize=9,
            color="#6d28d9", fontweight="bold", ha="left", va="center",
        )


def render_main(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8.6, 13.2))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 20)
    ax.axis("off")
    W, H = 6.4, 1.05
    cx = 5
    n = []
    n.append(_box(ax, cx, 19.2, 5.6, 1.0, "INPUT:  DXF drawing only\n(no estimator workbook)", IO))
    n.append(_box(ax, cx, 17.7, W, H, "Parse DXF entities  —  ezdxf\nTEXT / MTEXT / LWPOLYLINE / POLYLINE", PY))
    n.append(_box(ax, cx, 16.2, W, H, "Discover & de-duplicate floor titles\ndiscover_floor_titles()", PY))
    n.append(_box(ax, cx, 14.7, W, H, "Extract slab tags (S1, S2, …)\nregex match on text", PY))
    n.append(_box(ax, cx, 13.2, W, H, "Extract slab outlines\ndetect candidate layers + closed polylines", PY))
    n.append(_box(ax, cx, 11.7, W, H, "Filter outlines\ndrop Wall / Cutout / Opening · drop area > 300 m²", PY))
    n.append(_box(ax, cx, 10.2, W, H, "Assign each tag & outline to its\nnearest floor title  —  _nearest_title_index()", PY))
    dec = _box(ax, cx, 8.6, 3.6, 1.1, "Floor has\nS# tags?", DEC)
    left = _box(ax, 2.5, 6.7, 3.9, 1.25,
                "TAGGED floor\nbind tag ↔ outline\n(SciPy min-cost 1:1, cap 8 m)", PY, 9.5)
    right = _box(ax, 7.5, 6.7, 3.9, 1.25,
                 "UNTAGGED floor (Ground)\nauto-number viable\noutlines U1, U2, …", PY, 9.5)
    meas = _box(ax, cx, 4.7, W, 1.2,
                "Measure each slab\narea · perimeter · concrete = area × thickness\nshuttering = soffit + edges", PY, 9.8)
    excel = _box(ax, cx, 2.9, W, 1.15,
                 "Write Excel  —  openpyxl\nSummary sheet + one sheet per floor\n+ total concrete & shuttering rows", PY, 9.8)
    out = _box(ax, cx, 1.3, 5.6, 1.0, "OUTPUT:  multi-floor estimation .xlsx\n+ diagnostics .json", IO)

    for a, b in zip(n, n[1:]):
        _arrow(ax, a, b)
    _arrow(ax, n[-1], dec)
    _arrow(ax, dec, left, label="yes")
    _arrow(ax, dec, right, label="no")
    _arrow(ax, left, meas)
    _arrow(ax, right, meas)
    _arrow(ax, meas, excel)
    _arrow(ax, excel, out)

    ax.set_title("Main pipeline — DXF-only mode  (100% Python, no LLM)",
                 fontsize=13, fontweight="bold", color="#0f172a", pad=14)
    fig.tight_layout()
    fig.savefig(path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def render_llm(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8.6, 9.0))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 13)
    ax.axis("off")
    W, H = 6.6, 1.05
    cx = 5
    inp = _box(ax, cx, 12.2, 6.0, 1.0, "INPUT:  DXF drawing + existing\nestimator workbook (.xlsx)", IO)
    load = _box(ax, cx, 10.7, W, H, "Load workbook sections +\ndetect DXF title candidates", PY)
    dec = _box(ax, cx, 9.1, 4.4, 1.15, "--auto-map-llm  enabled\n& API key set?", DEC)
    llm = _box(ax, 2.4, 7.0, 4.0, 1.4,
               "LLM (Gemini)\nmap_sections_with_gemini()\nmatch section ↔ floor-title\n(text/naming only)", LLM, 9.2)
    fb = _box(ax, 7.6, 7.0, 4.0, 1.4,
              "Deterministic fallback\nmap_sections_without_llm()\nrule-based token match", PY, 9.2)
    val = _box(ax, cx, 5.0, W, 1.2,
               "VALIDATE mapping in Python\nfamily check · pattern-exists check\n(LLM output never trusted blindly)", PY, 9.6)
    meas = _box(ax, cx, 3.2, W, H,
                "Per section: viewport extract →\nbind tags ↔ outlines → measure  (Python)", PY, 9.6)
    out = _box(ax, cx, 1.5, 5.6, 1.0, "OUTPUT:  completed estimator workbook", IO)

    _arrow(ax, inp, load)
    _arrow(ax, load, dec)
    _arrow(ax, dec, llm, label="yes")
    _arrow(ax, dec, fb, label="no")
    _arrow(ax, llm, val)
    _arrow(ax, fb, val)
    _arrow(ax, val, meas)
    _arrow(ax, meas, out)

    ax.set_title("Alternate pipeline — workbook-aligned mode  (only place LLM is used)",
                 fontsize=12.5, fontweight="bold", color="#0f172a", pad=14)
    fig.tight_layout()
    fig.savefig(path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _heading(doc, text, size=15, color=(0x1E, 0x3A, 0x8A)):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.bold = True
    r.font.size = Pt(size)
    r.font.color.rgb = RGBColor(*color)
    return p


def build_doc(main_png: Path, llm_png: Path, out: Path) -> None:
    doc = Document()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title.add_run("Sobha Slab Concrete Estimation")
    r.font.bold = True
    r.font.size = Pt(20)
    r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rs = sub.add_run("Working-Model Pipeline Flowchart  —  where Python and where LLM are used")
    rs.font.size = Pt(11)
    rs.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # Legend
    _heading(doc, "Legend", 13)
    legend = [
        ("Input / Output (files)", (0x04, 0x78, 0x57)),
        ("Python  —  deterministic geometry & math", (0x1D, 0x4E, 0xD8)),
        ("Decision / branch", (0x6D, 0x28, 0xD9)),
        ("LLM (Gemini)  —  optional, text mapping only", (0xB4, 0x53, 0x09)),
    ]
    for text, color in legend:
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run(text)
        run.font.size = Pt(10.5)
        run.font.color.rgb = RGBColor(*color)
        run.font.bold = True

    # Main pipeline
    _heading(doc, "A.  Main pipeline — DXF-only mode  (what we built & tested)", 14)
    p = doc.add_paragraph()
    p.add_run(
        "Used for Slab-03 / Slab-04. Input is just a DXF (no workbook). "
        "Every step runs in Python — no LLM is involved anywhere in this flow."
    ).font.size = Pt(10.5)
    doc.add_picture(str(main_png), width=Inches(6.3))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_page_break()

    # LLM pipeline
    _heading(doc, "B.  Alternate pipeline — workbook-aligned mode  (only place LLM is used)", 14)
    p = doc.add_paragraph()
    p.add_run(
        "Used only when an existing estimator workbook is supplied. The LLM does exactly one "
        "narrow, optional job — mapping fuzzy workbook section names to DXF floor-title tokens — "
        "is gated behind --auto-map-llm, has a pure-Python fallback, and its output is re-validated "
        "by Python before use. All measurement stays in Python."
    ).font.size = Pt(10.5)
    doc.add_picture(str(llm_png), width=Inches(6.3))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Table
    _heading(doc, "C.  Python vs LLM — who does what", 14)
    rows = [
        ("Read DXF; find titles, tags, outlines", "Python (ezdxf)",
         "Exact, repeatable geometry parsing — must never hallucinate coordinates."),
        ("Filter non-slab geometry / oversized regions", "Python",
         "Deterministic layer + area rules."),
        ("Bind a tag to its slab outline", "Python (SciPy)",
         "Optimization problem; needs verifiable math, not guessing."),
        ("Measure area / concrete / shuttering", "Python",
         "Quantities must be auditable and reproducible."),
        ("Write the Excel report", "Python (openpyxl)",
         "Structured output with per-floor totals."),
        ("Map fuzzy section names -> drawing floor titles", "LLM (Gemini), optional",
         "Naming wording varies; LLM handles language, then Python validates before use."),
    ]
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    for i, h in enumerate(("Concern", "Engine", "Why")):
        hdr[i].text = h
        for par in hdr[i].paragraphs:
            for rr in par.runs:
                rr.font.bold = True
                rr.font.size = Pt(10)
    for concern, engine, why in rows:
        cells = table.add_row().cells
        cells[0].text = concern
        cells[1].text = engine
        cells[2].text = why
        for c in cells:
            for par in c.paragraphs:
                for rr in par.runs:
                    rr.font.size = Pt(9.5)

    p = doc.add_paragraph()
    p.add_run("Principle:  ").bold = True
    p.add_run(
        "the LLM only ever touches text/naming and is always validated by Python. "
        "Every number — geometry, areas, volumes, tag-to-slab binding — is computed deterministically by Python."
    ).font.size = Pt(10.5)

    doc.save(str(out))


def main() -> None:
    main_png = DOCS / "pipeline_main.png"
    llm_png = DOCS / "pipeline_llm.png"
    render_main(main_png)
    render_llm(llm_png)
    out = DOCS / "Pipeline_Flowchart.docx"
    build_doc(main_png, llm_png, out)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
