from __future__ import annotations

from pathlib import Path

import ezdxf

from .beam_extract import extract_beam_plan
from .dxf_notes import thickness_near_title
from .measure import measure_beam
from .report import write_beam_report


def run_beam_report(
    dxf_path: Path,
    output_xlsx: Path,
    *,
    default_breadth_m: float = 0.2,
    default_depth_m: float = 0.6,
) -> dict:
    doc = ezdxf.readfile(dxf_path)
    slab_tk = thickness_near_title(doc, (0.0, 0.0)) or 0.2
    plan = extract_beam_plan(
        doc,
        default_breadth_m=default_breadth_m,
        default_depth_m=default_depth_m,
        default_slab_tk_m=slab_tk,
    )
    quantities = []
    for i, seg in enumerate(plan.beams, start=1):
        tag = f"B{i}"
        quantities.append(measure_beam(tag, seg))
    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    return write_beam_report(output_xlsx, plan, quantities)
