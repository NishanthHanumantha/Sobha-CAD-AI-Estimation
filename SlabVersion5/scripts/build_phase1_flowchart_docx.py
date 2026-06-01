"""Build a full SlabVersion5 Phase-1 flowchart PNG + Word document."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from docx import Document
from docx.shared import Inches
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "Phase1 Presentation"
PNG = OUT_DIR / "01_SlabVersion5_Flowchart.png"
DOCX = OUT_DIR / "01_SlabVersion5_Flowchart_Diagram.docx"
DOCX_ALT = OUT_DIR / "01_SlabVersion5_Flowchart_Diagram_v2.docx"

C_START = "#d4edda"
C_PROCESS = "#eaf2ff"
C_DECISION = "#fff3cd"
C_LLM = "#f3e8ff"
C_OUTPUT = "#e8f5e9"
C_END = "#d4edda"
C_BORDER = "#2f5ea8"
C_ARROW = "#333333"

CX = 50
BW = 62


def _box(ax, cx, cy, w, h, text, fc=C_PROCESS, fs=10):
    x, y = cx - w / 2, cy - h / 2
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.015,rounding_size=0.8",
            linewidth=1.6,
            edgecolor=C_BORDER,
            facecolor=fc,
        )
    )
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fs)


def _diamond(ax, cx, cy, w, h, text, fs=9):
    pts = [(cx, cy + h / 2), (cx + w / 2, cy), (cx, cy - h / 2), (cx - w / 2, cy)]
    ax.add_patch(
        Polygon(pts, closed=True, linewidth=1.6, edgecolor="#b8860b", facecolor=C_DECISION)
    )
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fs)


def _arrow(ax, x1, y1, x2, y2):
    ax.add_patch(
        FancyArrowPatch(
            (x1, y1),
            (x2, y2),
            arrowstyle="-|>",
            mutation_scale=14,
            linewidth=1.5,
            color=C_ARROW,
            shrinkA=1,
            shrinkB=1,
        )
    )


def _label(ax, x, y, text):
    ax.text(x, y, text, fontsize=8, color="#444", ha="center", va="center")


def build_png() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(11, 24))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.set_title(
        "SlabVersion5 — Phase 1 Pipeline\n(DXF-only slab concrete & shuttering estimation)",
        fontsize=15,
        fontweight="bold",
        pad=14,
    )

    BH = 4.0

    nodes: list[tuple] = [
        (95.0, 58, 3.8, "START\nWeb upload (.dxf)  OR  CLI (run_slab_estimation.py)", C_START, 9),
        (89.0, BW, BH, "1. Read DXF drawing (ezdxf)", C_PROCESS, 10),
        (83.0, BW, BH, "2. Discover floor plan titles\n(GROUND / FIRST / TERRACE / …)", C_PROCESS, 10),
        (77.0, BW, BH, "3. Assign tags & outlines to each floor region", C_PROCESS, 10),
        (71.0, BW, BH, "4. Extract slab tags (S1, S2, …) and closed outline polygons", C_PROCESS, 10),
    ]
    for cy, w, h, txt, col, fs in nodes:
        _box(ax, CX, cy, w, h, txt, col, fs=fs)

    dec_y = 64.0
    _diamond(ax, CX, dec_y, 40, 6.0, "5. DeepSeek LLM\nenabled?", fs=9)

    det_y = 55.5
    _box(
        ax,
        CX,
        det_y,
        BW,
        BH,
        "6. Deterministic core\n(binding + measurement — geometry unchanged)",
        C_PROCESS,
    )

    llm_x = 79.0
    _box(
        ax,
        llm_x,
        dec_y,
        36,
        5.5,
        "LLM assist\n• Tag correction\n• Thickness if missing",
        C_LLM,
        fs=8,
    )
    _box(ax, llm_x, det_y, 36, 4.8, "User review & confirm\n(Web Step 2 / CLI)", C_LLM, fs=8)

    tail = [
        (49.0, "7. Bind tags → slab polygons", C_PROCESS),
        (43.0, "8. Measure L × B / area per slab", C_PROCESS),
        (37.0, "9. Resolve thickness (note / default / confirmed)", C_PROCESS),
        (31.0, "10. Compute concrete m³ and shuttering m²", C_PROCESS),
        (24.5, "11. Generate outputs\nExcel (.xlsx) + diagnostics (.json)", C_OUTPUT),
        (17.5, "END — Review & download take-off", C_END),
    ]
    for cy, txt, col in tail:
        h = 5.5 if "11." in txt else (4.0 if "END" in txt else BH)
        fs = 9 if h > BH else 10
        _box(ax, CX, cy, BW, h, txt, col, fs=fs)

    tops = [
        (95.0, 3.8),
        (89.0, BH),
        (83.0, BH),
        (77.0, BH),
        (71.0, BH),
    ]
    for i in range(len(tops) - 1):
        y1, h1 = tops[i]
        y2, h2 = tops[i + 1]
        _arrow(ax, CX, y1 - h1 / 2, CX, y2 + h2 / 2)
    _arrow(ax, CX, 71.0 - BH / 2, CX, dec_y + 3.0)

    _arrow(ax, CX, dec_y - 3.0, CX, det_y + BH / 2)
    _label(ax, CX - 14, 59.5, "No")

    _arrow(ax, CX + 20, dec_y, llm_x - 18, dec_y)
    _label(ax, 68, 65.5, "Yes")
    _arrow(ax, llm_x, dec_y - 2.75, llm_x, det_y + 2.4)
    _arrow(ax, llm_x - 18, det_y, CX + BW / 2 - 0.5, det_y)

    tail_ys = [49.0, 43.0, 37.0, 31.0, 24.5, 17.5]
    tail_hs = [BH, BH, BH, BH, 5.5, 4.0]
    _arrow(ax, CX, det_y - BH / 2, CX, tail_ys[0] + tail_hs[0] / 2)
    for i in range(len(tail_ys) - 1):
        y1, h1 = tail_ys[i], tail_hs[i]
        y2, h2 = tail_ys[i + 1], tail_hs[i + 1]
        _arrow(ax, CX, y1 - h1 / 2, CX, y2 + h2 / 2)

    ax.text(
        50,
        9,
        "Phase 1: closed slab outlines + tagged panels  |  Deferred: panel reconstruction from framing lines",
        ha="center",
        fontsize=8.5,
        color="#666",
        style="italic",
    )

    fig.savefig(PNG, dpi=240, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return PNG


def build_docx(png: Path) -> Path:
    doc = Document()
    doc.add_heading("SlabVersion5 — Phase 1 Flowchart", level=0)
    doc.add_paragraph(
        "End-to-end process for DXF-only slab concrete and shuttering estimation "
        "(CLI or local web tool)."
    )
    doc.add_picture(str(png), width=Inches(7.2))
    doc.add_paragraph("")
    doc.add_heading("Outputs", level=2)
    doc.add_paragraph("<drawing_name>_estimate.xlsx — Excel take-off (2 decimal places)")
    doc.add_paragraph("<drawing_name>_estimate_diagnostics.json — full-precision audit trail")

    target = DOCX
    try:
        doc.save(target)
    except PermissionError:
        target = DOCX_ALT
        doc.save(target)
    return target


if __name__ == "__main__":
    p = build_png()
    d = build_docx(p)
    print(f"PNG:  {p}")
    print(f"DOCX: {d}")
