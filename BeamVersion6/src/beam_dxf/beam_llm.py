"""Optional DeepSeek assist for beam estimation (text / assumptions only)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ezdxf.document import Drawing

from . import deepseek_client as ds
from .beam_extract import IDEN_LAYER, _SECTION_RE, _iter_entities
from .dxf_notes import thickness_near_title
from .viewport import _clean_text

_SECTION_PAIR_RE = re.compile(r"(\d{2,4})\s*[xX×]\s*(\d{2,4})")
_MM_RE = re.compile(r"(\d{2,3})\s*(?:mm)?", re.I)
_AUTO_APPLY_CONF = 0.65


@dataclass
class BeamLlmLog:
    slab_thickness: bool = False
    section_labels: int = 0
    section_guidance: int = 0
    notes: list[str] = field(default_factory=list)


def _parse_mm(text: str | None) -> int | None:
    if not text:
        return None
    m = _MM_RE.search(str(text))
    if not m:
        return None
    v = int(m.group(1))
    return v if 80 <= v <= 400 else None


def _pair_to_metres(breadth_mm: int, depth_mm: int) -> tuple[float, float] | None:
    if not (100 <= breadth_mm <= 800 and 200 <= depth_mm <= 1500):
        return None
    return round(breadth_mm / 1000.0, 3), round(depth_mm / 1000.0, 3)


def resolve_slab_thickness_m(
    doc: Drawing,
    title_xy: tuple[float, float],
    *,
    use_llm: bool,
    default_m: float = 0.2,
    log: BeamLlmLog | None = None,
) -> float:
    """Slab tk from DXF note, else LLM assumption when enabled."""
    note = thickness_near_title(doc, title_xy)
    if note is not None:
        return note
    if not use_llm or not ds.is_configured():
        return default_m

    snippets: list[str] = []
    tx, ty = title_xy
    for e in doc.modelspace():
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(raw)
        if not s or len(s) < 8:
            continue
        su = s.upper()
        if "SLAB" in su or "THK" in su or "THICK" in su:
            ins = e.dxf.insert
            dist_m = math.hypot(ins.x - tx, ins.y - ty) / 1000.0
            snippets.append(f"- ({dist_m:.0f} m from title) {s[:200]}")
    context = "\n".join(snippets[:12]) or "No slab thickness notes found near plan title."
    try:
        sugg = ds.propose_assumption(
            "What slab thickness (mm) should be used for beam side shuttering "
            "deduction at this floor?",
            context,
            confidence_threshold=_AUTO_APPLY_CONF,
        )
    except ds.DeepSeekError:
        return default_m
    if sugg.needs_confirmation or not sugg.value:
        return default_m
    mm = _parse_mm(sugg.value)
    if mm is None:
        return default_m
    if log is not None:
        log.slab_thickness = True
        log.notes.append(f"Slab thickness assumed {mm} mm: {sugg.rationale}")
    return round(mm / 1000.0, 3)


def _llm_parse_section_label(raw: str) -> tuple[float, float] | None:
    """Parse a non-standard S-BEAM-IDEN label into B×D metres."""
    m = _SECTION_PAIR_RE.search(raw)
    if m:
        pair = _pair_to_metres(int(m.group(1)), int(m.group(2)))
        if pair:
            return pair
    if not ds.is_configured():
        return None
    system = (
        "You parse RCC beam section sizes from structural drawing labels. "
        "Output JSON keys: breadth_mm (integer or null), depth_mm (integer or "
        "null), confidence (0..1), rationale (short). Typical beams are "
        "150–300 mm wide and 300–900 mm deep."
    )
    try:
        obj = ds.chat_json(system, f"Label text: {raw}")
    except ds.DeepSeekError:
        return None
    try:
        conf = float(obj.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    if conf < _AUTO_APPLY_CONF:
        return None
    try:
        b_mm = int(obj["breadth_mm"]) if obj.get("breadth_mm") is not None else None
        d_mm = int(obj["depth_mm"]) if obj.get("depth_mm") is not None else None
    except (TypeError, ValueError):
        return None
    if b_mm is None or d_mm is None:
        return None
    return _pair_to_metres(b_mm, d_mm)


def supplement_section_labels(
    doc: Drawing,
    labels: list[tuple[float, float, float, float]],
    *,
    log: BeamLlmLog | None = None,
) -> list[tuple[float, float, float, float]]:
    """Tag fix: add section labels the regex missed (LLM parse of IDEN text)."""
    if not ds.is_configured():
        return labels
    out = list(labels)
    for e in _iter_entities(doc):
        if e.dxf.layer != IDEN_LAYER or e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        raw = _clean_text(e.dxf.text if e.dxftype() == "TEXT" else e.text)
        if not raw or _SECTION_RE.search(raw):
            continue
        parsed = _llm_parse_section_label(raw)
        if not parsed:
            continue
        b_m, d_m = parsed
        ins = e.dxf.insert
        out.append((ins.x, ins.y, b_m, d_m))
        if log is not None:
            log.section_labels += 1
            log.notes.append(f"Section label parsed from {raw!r}: {b_m}×{d_m} m")
    return out


def propose_beam_section(
    *,
    length_m: float,
    neighbour_sections: list[tuple[float, float]],
    default_breadth_m: float,
    default_depth_m: float,
) -> tuple[float, float] | None:
    """Manual-area-style guidance: propose B×D when no IDEN label is bound."""
    if not ds.is_configured():
        return None
    if neighbour_sections:
        ctx_lines = [f"- {b}×{d} m" for b, d in neighbour_sections[:8]]
        ctx = "Nearby beam sections on this plan:\n" + "\n".join(ctx_lines)
    else:
        ctx = "No section labels on plan; use typical Indian RCC practice."
    ctx += f"\nBeam centreline length: {length_m} m."
    system = (
        "You assist a beam quantity estimator. A beam run has geometry but no "
        "section label. Propose ONE reasonable beam section for BOQ. Output JSON: "
        "breadth_mm (integer), depth_mm (integer), confidence (0..1), rationale "
        "(short)."
    )
    try:
        obj = ds.chat_json(system, ctx)
    except ds.DeepSeekError:
        return None
    try:
        conf = float(obj.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    if conf < _AUTO_APPLY_CONF:
        return None
    try:
        b_mm = int(obj["breadth_mm"])
        d_mm = int(obj["depth_mm"])
    except (TypeError, ValueError, KeyError):
        return None
    pair = _pair_to_metres(b_mm, d_mm)
    if pair is None:
        return default_breadth_m, default_depth_m
    return pair
