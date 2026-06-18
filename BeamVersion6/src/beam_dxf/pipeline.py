from __future__ import annotations

from pathlib import Path

import ezdxf

from .beam_extract import extract_beam_plan, _find_plan_title
from .beam_llm import BeamLlmLog, resolve_slab_thickness_m
from .measure import measure_beam
from .report import write_beam_report
from .review import with_beam_review


def run_beam_report(
    dxf_path: Path,
    output_xlsx: Path,
    *,
    default_breadth_m: float = 0.2,
    default_depth_m: float = 0.6,
    use_llm: bool = False,
) -> dict:
    doc = ezdxf.readfile(dxf_path)
    title, title_xy = _find_plan_title(doc)
    llm_log = BeamLlmLog()
    slab_tk = resolve_slab_thickness_m(
        doc,
        title_xy,
        use_llm=use_llm,
        default_m=0.2,
        log=llm_log if use_llm else None,
    )
    plan = extract_beam_plan(
        doc,
        default_breadth_m=default_breadth_m,
        default_depth_m=default_depth_m,
        default_slab_tk_m=slab_tk,
        use_llm=use_llm,
        llm_log=llm_log,
    )
    quantities = []
    for i, seg in enumerate(plan.beams, start=1):
        tag = f"B{i}"
        q = measure_beam(tag, seg)
        quantities.append(
            with_beam_review(
                q,
                seg,
                default_breadth_m=default_breadth_m,
                default_depth_m=default_depth_m,
            )
        )
    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    summary = write_beam_report(output_xlsx, plan, quantities)
    summary["use_llm"] = use_llm
    summary["llm"] = {
        "slab_thickness": llm_log.slab_thickness,
        "section_labels": llm_log.section_labels,
        "section_guidance": llm_log.section_guidance,
        "notes": llm_log.notes,
    }
    return summary
