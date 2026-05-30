from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import ezdxf

from .llm_mapper import detect_title_candidates
from .sections import ViewportSpec
from .workbook import load_all_sections


@dataclass
class SectionRule:
    section_id: str
    patterns: list[str]
    exclude: list[str]
    thickness_m: float | None
    layer_candidates: list[str]


@dataclass
class ProjectRules:
    dxf_path: str
    workbook_path: str
    section_ids: list[str]
    section_rules: dict[str, SectionRule]
    notes: list[str]

    def to_json(self) -> str:
        payload = {
            "dxf_path": self.dxf_path,
            "workbook_path": self.workbook_path,
            "section_ids": self.section_ids,
            "section_rules": {
                sid: {
                    "patterns": r.patterns,
                    "exclude": r.exclude,
                    "thickness_m": r.thickness_m,
                    "layer_candidates": r.layer_candidates,
                }
                for sid, r in self.section_rules.items()
            },
            "notes": self.notes,
        }
        return json.dumps(payload, indent=2)


def _extract_thickness_notes(dxf_path: Path) -> list[str]:
    doc = ezdxf.readfile(dxf_path)
    out: list[str] = []
    msp = doc.modelspace()
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = " ".join(str(txt).replace("\\P", " ").split())
        su = s.upper()
        if ("THK" in su or "THICK" in su) and re.search(r"\b\d{2,3}\b", su):
            if s not in out:
                out.append(s)
        if len(out) >= 80:
            break
    return out


def _infer_default_thickness(notes: list[str], fallback: float = 0.2) -> float:
    # pick the most frequent 2-3 digit thickness note in mm and convert to m
    c: dict[int, int] = {}
    for n in notes:
        for m in re.finditer(r"\b(\d{2,3})\b", n):
            v = int(m.group(1))
            if 80 <= v <= 400:
                c[v] = c.get(v, 0) + 1
    if not c:
        return fallback
    mm = max(c.items(), key=lambda kv: kv[1])[0]
    return round(mm / 1000.0, 3)


def bootstrap_project_rules(dxf_path: Path, workbook_path: Path) -> ProjectRules:
    sections = [s for s in load_all_sections(workbook_path) if s.rows]
    section_ids = [s.section_id for s in sections]
    titles = detect_title_candidates(dxf_path)
    titles_upper = [t.upper() for t in titles]
    notes = _extract_thickness_notes(dxf_path)
    default_t = _infer_default_thickness(notes, fallback=0.2)

    section_rules: dict[str, SectionRule] = {}
    for s in sections:
        sid = s.section_id
        su = f"{s.label} {s.floor_name}".upper()
        patterns: list[str] = []
        if "GROUND" in su and any("GROUND" in t for t in titles_upper):
            patterns = ["GROUND", "FRAMING"]
        elif "TYPICAL" in su and any("FIRST FLOOR" in t for t in titles_upper):
            patterns = ["FIRST FLOOR", "FRAMING"]
        elif "TERRACE" in su and any("TERRACE" in t for t in titles_upper):
            patterns = ["TERRACE", "FRAMING"]
        elif "STILT" in su and any("STILT" in t for t in titles_upper):
            patterns = ["STILT", "FRAMING"]
        elif "BASEMENT" in su and any("BASEMENT" in t for t in titles_upper):
            m = re.search(r"BASEMENT[\s\-]*(\d+)", su)
            if m:
                patterns = [f"BASEMENT {m.group(1).zfill(2)}", "FRAMING"]
            else:
                patterns = ["BASEMENT", "FRAMING"]
        else:
            continue

        section_rules[sid] = SectionRule(
            section_id=sid,
            patterns=patterns,
            exclude=[],
            thickness_m=default_t,
            layer_candidates=["S_FRAMES", "S-FRAMES", "CHANGES", "AREAS", "S-FLOOR", "HATCH"],
        )

    return ProjectRules(
        dxf_path=str(dxf_path),
        workbook_path=str(workbook_path),
        section_ids=[sid for sid in section_ids if sid in section_rules],
        section_rules=section_rules,
        notes=notes[:20],
    )


def load_project_rules(path: Path) -> ProjectRules:
    obj = json.loads(path.read_text(encoding="utf-8"))
    sr: dict[str, SectionRule] = {}
    for sid, r in (obj.get("section_rules") or {}).items():
        sr[sid] = SectionRule(
            section_id=sid,
            patterns=list(r.get("patterns") or []),
            exclude=list(r.get("exclude") or []),
            thickness_m=r.get("thickness_m"),
            layer_candidates=list(r.get("layer_candidates") or []),
        )
    return ProjectRules(
        dxf_path=str(obj.get("dxf_path") or ""),
        workbook_path=str(obj.get("workbook_path") or ""),
        section_ids=list(obj.get("section_ids") or []),
        section_rules=sr,
        notes=list(obj.get("notes") or []),
    )


def to_viewport_overrides(rules: ProjectRules) -> dict[str, ViewportSpec]:
    out: dict[str, ViewportSpec] = {}
    for sid, r in rules.section_rules.items():
        if r.patterns:
            out[sid] = ViewportSpec(patterns=tuple(p.upper() for p in r.patterns), exclude=tuple(e.upper() for e in r.exclude))
    return out
