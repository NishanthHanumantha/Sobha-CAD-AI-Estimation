from __future__ import annotations

import math
import re
from dataclasses import dataclass

import ezdxf
from ezdxf.document import Drawing
from ezdxf.tools.text import plain_mtext

from .geometry import Bounds

_ACAD_FMT_RE = re.compile(r"%%[uodcpUODCP]", re.IGNORECASE)


@dataclass
class FloorViewport:
    section_id: str
    title_text: str
    title_xy: tuple[float, float]
    bounds: Bounds
    cell_key: tuple[int, int]


# Backward compatibility
Basement02Viewport = FloorViewport


def _clean_text(raw: str) -> str:
    return " ".join(str(raw).replace("\\P", " ").split())


def clean_plan_title(raw: str) -> str:
    """Strip MTEXT inline codes (\\f, \\H, \\pxt, etc.) for display."""
    try:
        plain = plain_mtext(str(raw))
    except Exception:
        plain = str(raw)
    return _ACAD_FMT_RE.sub("", _clean_text(plain)).strip(" .")


def _count_slab_tags_near(
    doc: Drawing,
    tx: float,
    ty: float,
    radius_mm: float,
    allowed_tags: set[str] | None = None,
) -> int:
    msp = doc.modelspace()
    count = 0
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt).strip().upper()
        if allowed_tags is not None:
            if s not in allowed_tags:
                continue
        elif not re.fullmatch(r"S\d{1,3}", s):
            continue
        ins = e.dxf.insert
        if abs(ins.x - tx) <= radius_mm and abs(ins.y - ty) <= radius_mm:
            count += 1
    return count


def _find_titles(doc: Drawing, patterns: list[str]) -> list[tuple[float, float, str]]:
    need = [p.upper() for p in patterns]
    titles: list[tuple[float, float, str]] = []
    msp = doc.modelspace()
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt)
        su = s.upper()
        if all(token in su for token in need):
            ins = e.dxf.insert
            titles.append((ins.x, ins.y, s))
    return titles


def find_viewport(
    doc: Drawing,
    section_id: str,
    title_patterns: list[str],
    margin_mm: float = 250_000.0,
    prefer_sewri: bool = True,
    reference_xy: tuple[float, float] | None = None,
    exclude_substrings: list[str] | None = None,
    allowed_tags: set[str] | None = None,
) -> FloorViewport:
    titles = _find_titles(doc, title_patterns)
    if not titles:
        raise RuntimeError(
            f"No DXF title found for section {section_id} with patterns {title_patterns}"
        )

    if exclude_substrings:
        ex = [x.upper() for x in exclude_substrings]
        filtered = [
            t for t in titles if not any(sub in t[2].upper() for sub in ex)
        ]
        if filtered:
            titles = filtered

    tag_radius = margin_mm * 2.2
    candidates = titles
    if prefer_sewri:
        sewri = [t for t in titles if "SEWRI" in t[2].upper()]
        if sewri:
            candidates = sewri

    def _title_score(t: tuple[float, float, str]) -> tuple[float, float, float]:
        tx, ty, _ = t
        tag_count = float(_count_slab_tags_near(doc, tx, ty, tag_radius, allowed_tags=allowed_tags))
        ref_dist = 0.0
        if reference_xy is not None:
            ref_dist = math.hypot(tx - reference_xy[0], ty - reference_xy[1]) / 1_000_000.0
        sewri_bonus = 0.0 if "SEWRI" in t[2].upper() else -50.0
        return (tag_count + sewri_bonus - ref_dist, tag_count, -ref_dist)

    tx, ty, title_text = max(candidates, key=_title_score)

    tag_xs: list[float] = []
    tag_ys: list[float] = []
    msp = doc.modelspace()
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt).strip().upper()
        if allowed_tags is not None:
            if s not in allowed_tags:
                continue
        elif not re.fullmatch(r"S\d{1,3}", s):
            continue
        ins = e.dxf.insert
        if abs(ins.x - tx) > margin_mm * 2.2 or abs(ins.y - ty) > margin_mm * 2.2:
            continue
        tag_xs.append(ins.x)
        tag_ys.append(ins.y)

    if not tag_xs:
        bounds = Bounds(tx - margin_mm, ty - margin_mm, tx + margin_mm, ty + margin_mm)
    else:
        bounds = Bounds(min(tag_xs), min(tag_ys), max(tag_xs), max(tag_ys)).expand(margin_mm)

    cell_key = (int(bounds.xmin // 1_000_000), int(bounds.ymin // 1_000_000))
    return FloorViewport(
        section_id=section_id,
        title_text=title_text,
        title_xy=(tx, ty),
        bounds=bounds,
        cell_key=cell_key,
    )


def find_basement02_viewport(doc: Drawing, margin_mm: float = 250_000.0) -> FloorViewport:
    return find_viewport(
        doc,
        section_id="b2_tower",
        title_patterns=["BASEMENT 02", "FRAMING"],
        margin_mm=margin_mm,
    )
