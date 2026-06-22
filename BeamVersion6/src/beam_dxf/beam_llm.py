"""Optional DeepSeek assist for beam estimation (text / assumptions only)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ezdxf.document import Drawing

from . import deepseek_client as ds
from .beam_extract import IDEN_LAYER, SectionLabel, _SECTION_RE, _iter_entities
from .dxf_notes import thickness_near_title
from .viewport import _clean_text

_SECTION_PAIR_RE = re.compile(r"(\d{2,4})\s*[xX×]\s*(\d{2,4})")
_B_DASH_RE = re.compile(r"^B[-\s]?(\d{4})\s*$", re.I)
_BARE_B_RE = re.compile(r"^B\s*$", re.I)
_MM_RE = re.compile(r"(\d{2,3})\s*(?:mm)?", re.I)
_AUTO_APPLY_CONF = 0.65


@dataclass
class SlabThicknessInfo:
    value_m: float
    value_mm: int
    source: str  # dxf_note | llm | default
    rationale: str = ""
    from_drawing: bool = True


@dataclass
class BeamLlmLog:
    slab_thickness: SlabThicknessInfo | None = None
    section_labels: int = 0
    section_guidance: int = 0
    section_label_fixes: list[dict] = field(default_factory=list)
    section_estimates: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _parse_mm(text: str | None) -> int | None:
    if not text:
        return None
    m = _MM_RE.search(str(text))
    if not m:
        return None
    v = int(m.group(1))
    return v if 80 <= v <= 400 else None


def _decode_b_dash_code(n: int) -> tuple[int, int] | None:
    """B-2060 style labels encode 200×600 mm as 2060."""
    if n < 1000:
        return None
    b_mm = (n // 100) * 10
    d_mm = (n % 100) * 10
    if not (100 <= b_mm <= 800 and 200 <= d_mm <= 1500):
        return None
    return b_mm, d_mm


def _heuristic_section_from_raw(raw: str) -> tuple[float, float] | None:
    m = _B_DASH_RE.match(raw.strip())
    if not m:
        return None
    pair = _decode_b_dash_code(int(m.group(1)))
    if pair is None:
        return None
    return _pair_to_metres(pair[0], pair[1])


def parse_section_from_iden_text(
    raw: str,
    *,
    use_llm: bool,
    log: BeamLlmLog | None = None,
) -> tuple[float, float, str, str] | None:
    """Parse IDEN text → (b_m, d_m, source, rationale). source: regex|heuristic|llm_fix."""
    from .beam_extract import _SECTION_RE

    m = _SECTION_RE.search(raw)
    if m:
        pair = _pair_to_metres(int(m.group(1)), int(m.group(2)))
        if pair:
            return pair[0], pair[1], "regex", ""
    pair = _heuristic_section_from_raw(raw)
    if pair:
        if log is not None:
            fix = {
                "raw_label": raw,
                "breadth_m": pair[0],
                "depth_m": pair[1],
                "corrected": _format_section_mm(pair[0], pair[1]),
                "rationale": "Decoded B-#### shorthand (e.g. B-2060 → 200×600 mm)",
            }
            if not any(f.get("raw_label") == raw for f in log.section_label_fixes):
                log.section_label_fixes.append(fix)
                log.section_labels += 1
                log.notes.append(f"Section label corrected {raw!r} → {fix['corrected']}")
        return pair[0], pair[1], "heuristic", "Decoded B-#### shorthand (e.g. B-2060 → 200×600 mm)"
    if not use_llm or _BARE_B_RE.match(raw.strip()):
        return None
    parsed = _llm_parse_section_label(raw)
    if parsed is None:
        return None
    b_m, d_m, rationale = parsed
    if log is not None:
        fix = {
            "raw_label": raw,
            "breadth_m": b_m,
            "depth_m": d_m,
            "corrected": _format_section_mm(b_m, d_m),
            "rationale": rationale,
        }
        if not any(f.get("raw_label") == raw for f in log.section_label_fixes):
            log.section_label_fixes.append(fix)
            log.section_labels += 1
            log.notes.append(f"Section label parsed {raw!r} → {fix['corrected']}")
    return b_m, d_m, "llm_fix", rationale


def _pair_to_metres(breadth_mm: int, depth_mm: int) -> tuple[float, float] | None:
    if not (100 <= breadth_mm <= 800 and 200 <= depth_mm <= 1500):
        return None
    return round(breadth_mm / 1000.0, 3), round(depth_mm / 1000.0, 3)


def _format_section_mm(b_m: float, d_m: float) -> str:
    return f"B({int(round(b_m * 1000))}×{int(round(d_m * 1000))})"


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
        info = SlabThicknessInfo(
            value_m=note,
            value_mm=int(round(note * 1000)),
            source="dxf_note",
            from_drawing=True,
        )
        if log is not None:
            log.slab_thickness = info
        return note

    if not use_llm or not ds.is_configured():
        info = SlabThicknessInfo(
            value_m=default_m,
            value_mm=int(round(default_m * 1000)),
            source="default",
            rationale="No slab thickness note on drawing; using default.",
            from_drawing=False,
        )
        if log is not None:
            log.slab_thickness = info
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
        info = SlabThicknessInfo(
            value_m=default_m,
            value_mm=int(round(default_m * 1000)),
            source="default",
            rationale="LLM call failed; using default.",
            from_drawing=False,
        )
        if log is not None:
            log.slab_thickness = info
        return default_m
    if sugg.value:
        mm = _parse_mm(sugg.value)
        if mm is not None:
            value_m = round(mm / 1000.0, 3)
            rat = sugg.rationale or ""
            if sugg.needs_confirmation:
                rat = (rat + " (review suggested)").strip()
            info = SlabThicknessInfo(
                value_m=value_m,
                value_mm=mm,
                source="llm",
                rationale=rat,
                from_drawing=False,
            )
            if log is not None:
                log.slab_thickness = info
                log.notes.append(f"Slab thickness assumed {mm} mm for shuttering: {rat}")
            return value_m
    info = SlabThicknessInfo(
        value_m=default_m,
        value_mm=int(round(default_m * 1000)),
        source="default",
        rationale=sugg.rationale or "LLM could not assume thickness confidently.",
        from_drawing=False,
    )
    if log is not None:
        log.slab_thickness = info
    return default_m


def _llm_parse_section_label(raw: str) -> tuple[float, float, str] | None:
    """Parse a non-standard S-BEAM-IDEN label into B×D metres."""
    m = _SECTION_PAIR_RE.search(raw)
    if m:
        pair = _pair_to_metres(int(m.group(1)), int(m.group(2)))
        if pair:
            return pair[0], pair[1], "Parsed from embedded dimensions"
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
    pair = _pair_to_metres(b_mm, d_mm)
    if pair is None:
        return None
    return pair[0], pair[1], str(obj.get("rationale", ""))


def supplement_section_labels(
    doc: Drawing,
    labels: list[SectionLabel],
    *,
    log: BeamLlmLog | None = None,
) -> list[SectionLabel]:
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
        b_m, d_m, rationale = parsed
        ins = e.dxf.insert
        out.append(
            SectionLabel(
                ins.x,
                ins.y,
                b_m,
                d_m,
                raw_text=raw,
                source="llm_fix",
            )
        )
        if log is not None:
            log.section_labels += 1
            fix = {
                "raw_label": raw,
                "breadth_m": b_m,
                "depth_m": d_m,
                "corrected": _format_section_mm(b_m, d_m),
                "rationale": rationale,
            }
            log.section_label_fixes.append(fix)
            log.notes.append(
                f"Section label corrected {raw!r} → {_format_section_mm(b_m, d_m)}"
            )
    return out


def propose_beam_section(
    *,
    length_m: float,
    neighbour_sections: list[tuple[float, float]],
    default_breadth_m: float,
    default_depth_m: float,
    nearest_label: str | None = None,
) -> tuple[tuple[float, float] | None, str]:
    """Propose B×D when no valid IDEN label is bound."""
    if not ds.is_configured():
        return None, ""
    if neighbour_sections:
        ctx_lines = [f"- {b}×{d} m" for b, d in neighbour_sections[:8]]
        ctx = "Nearby beam sections on this plan:\n" + "\n".join(ctx_lines)
    else:
        ctx = "No section labels on plan; use typical Indian RCC practice."
    if nearest_label:
        ctx += f"\nNearest IDEN text (invalid/incomplete): {nearest_label!r}"
    ctx += f"\nBeam centreline length: {length_m} m."
    system = (
        "You assist a beam quantity estimator. A beam run has geometry but no "
        "valid section label. Propose ONE reasonable beam section for BOQ. Output JSON: "
        "breadth_mm (integer), depth_mm (integer), confidence (0..1), rationale "
        "(short)."
    )
    try:
        obj = ds.chat_json(system, ctx)
    except ds.DeepSeekError:
        return None, ""
    try:
        conf = float(obj.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    rationale = str(obj.get("rationale", ""))
    if conf < _AUTO_APPLY_CONF:
        return None, rationale
    try:
        b_mm = int(obj["breadth_mm"])
        d_mm = int(obj["depth_mm"])
    except (TypeError, ValueError, KeyError):
        return None, rationale
    pair = _pair_to_metres(b_mm, d_mm)
    if pair is None:
        return None, rationale
    return pair, rationale


def is_bare_b_label(raw: str) -> bool:
    return bool(_BARE_B_RE.match(raw.strip()))


def assume_section_for_bare_label(
    *,
    length_m: float,
    raw: str,
    neighbour_sections: list[tuple[float, float]],
    default_breadth_m: float,
    default_depth_m: float,
    use_llm: bool,
    log: BeamLlmLog | None = None,
) -> tuple[float, float, str]:
    """Case 3: bare 'B' label → default or LLM-proposed section."""
    rationale = f"Assumed default section for incomplete label {raw!r}"
    b_m, d_m = default_breadth_m, default_depth_m
    if use_llm and ds.is_configured():
        proposed, llm_rat = propose_beam_section(
            length_m=length_m,
            neighbour_sections=neighbour_sections,
            default_breadth_m=default_breadth_m,
            default_depth_m=default_depth_m,
            nearest_label=raw,
        )
        if proposed is not None:
            b_m, d_m = proposed
            rationale = llm_rat or rationale
    if log is not None:
        log.section_guidance += 1
        entry = {
            "length_m": length_m,
            "breadth_m": b_m,
            "depth_m": d_m,
            "nearest_label": raw,
            "rationale": rationale,
        }
        log.section_estimates.append(entry)
        log.notes.append(
            f"L={length_m} m: label {raw!r} → assumed "
            f"{int(b_m * 1000)}×{int(d_m * 1000)} mm"
        )
    return b_m, d_m, rationale
