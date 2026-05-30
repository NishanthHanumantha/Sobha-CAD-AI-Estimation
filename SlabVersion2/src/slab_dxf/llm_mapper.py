from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import ezdxf

from .sections import ViewportSpec
from .viewport import _clean_text
from .workbook import load_all_sections


@dataclass
class LlmMapResult:
    section_ids: list[str]
    overrides: dict[str, ViewportSpec]
    raw_response: str


def detect_title_candidates(dxf_path: Path, *, head_limit: int = 120) -> list[str]:
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    titles: list[str] = []
    for e in msp:
        if e.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.text
        s = _clean_text(txt)
        su = s.upper()
        # Keep only likely sheet titles/notes; skip very short labels.
        if len(s) < 12:
            continue
        if not any(k in su for k in ("FLOOR", "FRAMING", "SLAB", "BASEMENT", "GROUND", "STILT", "TERRACE", "TYPICAL", "PODIUM")):
            continue
        if s not in titles:
            titles.append(s)
        if len(titles) >= head_limit:
            break
    return titles


def _extract_json_object(text: str) -> dict:
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise RuntimeError("LLM response did not contain JSON object")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as ex:
        raise RuntimeError(f"Invalid JSON from LLM: {ex}") from ex


def _section_family(section_id: str) -> str:
    sid = section_id.lower()
    if sid.startswith("b1") or sid.startswith("b2") or sid.startswith("b3"):
        return "basement"
    if sid.startswith("ground"):
        return "ground"
    if sid.startswith("terrace"):
        return "terrace"
    if sid.startswith("stilt"):
        return "stilt"
    if sid.startswith("typical"):
        return "typical"
    if "podium" in sid:
        return "podium"
    return "other"


def _family_ok_for_patterns(family: str, patterns: tuple[str, ...]) -> bool:
    pu = " ".join(patterns).upper()
    if family == "basement":
        return "BASEMENT" in pu
    if family == "ground":
        return "GROUND" in pu
    if family == "terrace":
        return "TERRACE" in pu
    if family == "stilt":
        return "STILT" in pu
    if family == "typical":
        return "TYPICAL" in pu
    if family == "podium":
        return "PODIUM" in pu
    return True


def _patterns_exist_in_titles(patterns: tuple[str, ...], titles_upper: list[str]) -> bool:
    if not patterns:
        return False
    return any(all(tok in t for tok in patterns) for t in titles_upper)


def _call_gemini(
    prompt: str,
    *,
    model: str,
    api_key: str,
    timeout_s: int = 60,
    max_retries: int = 3,
) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    payload = {
        "contents": [
            {"parts": [{"text": prompt}]}
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    last_err: RuntimeError | None = None
    for attempt in range(1, max_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = resp.read().decode("utf-8")
            data = json.loads(body)
            cands = data.get("candidates") or []
            if not cands:
                raise RuntimeError("Gemini returned no candidates")
            parts = (((cands[0] or {}).get("content") or {}).get("parts")) or []
            text = "".join((p or {}).get("text", "") for p in parts).strip()
            if not text:
                raise RuntimeError("Gemini returned empty text")
            return text
        except urllib.error.HTTPError as ex:
            detail = ex.read().decode("utf-8", errors="ignore")
            last_err = RuntimeError(f"Gemini HTTP {ex.code}: {detail}")
            if ex.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(1.5 * attempt)
                continue
            raise last_err from ex
        except Exception as ex:
            last_err = RuntimeError(f"Gemini call failed: {ex}")
            if attempt < max_retries:
                time.sleep(1.0 * attempt)
                continue
            raise last_err from ex
    raise last_err or RuntimeError("Gemini call failed")


def map_sections_with_gemini(
    dxf_path: Path,
    workbook_path: Path,
    *,
    model: str = "gemini-2.5-flash",
    api_key_env: str = "GEMINI_API_KEY",
) -> LlmMapResult:
    api_key = os.getenv(api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"{api_key_env} is not set")

    sections = load_all_sections(workbook_path)
    section_ids = [s.section_id for s in sections if s.rows]
    section_labels = {s.section_id: s.label for s in sections if s.rows}
    title_candidates = detect_title_candidates(dxf_path)
    if not title_candidates:
        raise RuntimeError("No title candidates detected in DXF for LLM mapping")

    prompt = (
        "You map slab workbook sections to DXF title tokens.\n"
        "Return ONLY JSON object with exact shape:\n"
        "{\n"
        '  "section_ids": ["id1","id2"],\n'
        '  "overrides": {\n'
        '    "id1": {"patterns": ["TOKEN1","TOKEN2"], "exclude": ["BAD1"]}\n'
        "  }\n"
        "}\n\n"
        "Rules:\n"
        "1) section_ids must be subset of provided ids.\n"
        "2) patterns are uppercase title tokens to locate that section in DXF.\n"
        "3) include exclude tokens only when needed to avoid wrong floor titles.\n"
        "4) If unsure, omit the section from section_ids.\n\n"
        f"Sections:\n{json.dumps(section_labels, indent=2)}\n\n"
        f"DXF title candidates:\n{json.dumps(title_candidates, indent=2)}"
    )

    raw = _call_gemini(prompt, model=model, api_key=api_key)
    obj = _extract_json_object(raw)

    titles_upper = [t.upper() for t in title_candidates]
    chosen = [sid for sid in (obj.get("section_ids") or []) if sid in section_labels]
    if not chosen:
        raise RuntimeError("LLM did not map any valid sections")

    overrides: dict[str, ViewportSpec] = {}
    obj_overrides = obj.get("overrides") or {}
    for sid in chosen:
        ov = obj_overrides.get(sid) or {}
        pats = tuple(str(x).strip().upper() for x in (ov.get("patterns") or []) if str(x).strip())
        exc = tuple(str(x).strip().upper() for x in (ov.get("exclude") or []) if str(x).strip())
        if not pats:
            continue
        family = _section_family(sid)
        if not _family_ok_for_patterns(family, pats):
            # Prevent semantic mis-map, e.g., b2_* -> LOWER GROUND FLOOR.
            continue
        if not _patterns_exist_in_titles(pats, titles_upper):
            continue
        overrides[sid] = ViewportSpec(patterns=pats, exclude=exc)

    chosen = [sid for sid in chosen if sid in overrides]
    if not chosen:
        raise RuntimeError("LLM mapping produced no validated section-pattern matches")

    return LlmMapResult(section_ids=chosen, overrides=overrides, raw_response=raw)


def map_sections_without_llm(
    dxf_path: Path,
    workbook_path: Path,
) -> LlmMapResult:
    """Deterministic fallback mapping for environments without LLM/API."""
    sections = load_all_sections(workbook_path)
    section_labels = {s.section_id: s.label for s in sections if s.rows}
    title_candidates = detect_title_candidates(dxf_path)
    titles_upper = [t.upper() for t in title_candidates]

    overrides: dict[str, ViewportSpec] = {}
    chosen: list[str] = []

    for sid, label in section_labels.items():
        lu = label.upper()
        family = _section_family(sid)
        pats: tuple[str, ...] = ()
        if family == "ground":
            pats = ("GROUND", "FRAMING")
        elif family == "terrace":
            pats = ("TERRACE", "FRAMING")
        elif family == "stilt":
            pats = ("STILT", "FRAMING")
        elif family == "typical":
            if any("FIRST FLOOR" in t for t in titles_upper):
                pats = ("FIRST FLOOR", "FRAMING")
            else:
                pats = ("TYPICAL", "FRAMING")
        elif family == "podium":
            pats = ("PODIUM", "FRAMING")
        elif family == "basement":
            m = re.search(r"BASEMENT[\s\-]*(\d+)", lu)
            if m:
                num = m.group(1).zfill(2)
                pats = (f"BASEMENT {num}", "FRAMING")
            else:
                pats = ("BASEMENT", "FRAMING")
        else:
            # generic fallback token from label words
            toks = [w for w in re.split(r"[^A-Z0-9]+", lu) if len(w) >= 5]
            if toks:
                pats = (toks[0],)

        if not pats:
            continue
        if _patterns_exist_in_titles(pats, titles_upper):
            overrides[sid] = ViewportSpec(patterns=pats, exclude=())
            chosen.append(sid)

    if not chosen:
        raise RuntimeError("Deterministic section mapping found no matching titles")
    return LlmMapResult(section_ids=chosen, overrides=overrides, raw_response="deterministic-fallback")
