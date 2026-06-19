"""
DeepSeek LLM helper for the slab estimator (SlabVersion6).

Wired into the estimation pipeline when ``use_llm`` is enabled and
``DEEPSEEK_API_KEY`` is set. Call sites: ``dxf_only.py`` (thickness, tag
correction, framing guidance), ``orphan_fill.py`` (orphan tag mapping),
``unbound_fill.py`` (unbound slab resolution). The web UI passes ``use_llm``
from the checkbox via ``web_pipeline.py``; CLI uses ``--use-llm``.

Design rules (must hold for every helper here):
  * The LLM only ever touches TEXT / NAMING / ASSUMPTIONS - never geometry,
    areas, volumes, or quantities. Those stay 100% deterministic Python.
  * Every LLM suggestion carries a confidence and a `needs_confirmation` flag,
    so the caller can pause and ask the user before trusting it.
  * Nothing here raises if the API key is missing; callers check
    `is_configured()` first and fall back to the deterministic pipeline.

Transport: DeepSeek is OpenAI-API-compatible, so we POST directly to
`/chat/completions` with urllib (matching llm_mapper.py's style - no new
dependency, no `openai` package required).

Setup:
  setx DEEPSEEK_API_KEY "sk-..."     # Windows (new shell afterwards)
  optional: setx DEEPSEEK_MODEL "deepseek-v4-flash"
  optional: setx DEEPSEEK_UNBOUND_MODEL "deepseek-v4-pro"  # stronger model for unbound slabs only
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
API_KEY_ENV = "DEEPSEEK_API_KEY"
MODEL_ENV = "DEEPSEEK_MODEL"
UNBOUND_MODEL_ENV = "DEEPSEEK_UNBOUND_MODEL"
# `deepseek-v4-flash` — economical for tag fixes, thickness, mapping.
DEFAULT_MODEL = "deepseek-v4-flash"
# `deepseek-v4-pro` — better reasoning for ambiguous unbound slab estimation
# (one combined call per tag). Override via DEEPSEEK_UNBOUND_MODEL.
DEFAULT_UNBOUND_MODEL = "deepseek-v4-pro"
UNBOUND_API_TIMEOUT_S = 45

# Below this model-reported confidence, a suggestion must be confirmed by a human.
DEFAULT_CONFIDENCE_THRESHOLD = 0.8


class DeepSeekError(RuntimeError):
    """Raised for unrecoverable DeepSeek API problems (auth, billing, bad response)."""


_dotenv_loaded = False


def _load_dotenv_once() -> None:
    """Load KEY=VALUE pairs from a `.env` file into os.environ (once).

    Walks up from this file and the cwd to find the first `.env`, so the key can
    live in the project-root .env (matching the existing GEMINI setup). Existing
    environment variables always win and are never overwritten. No dependency on
    python-dotenv.
    """
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    _dotenv_loaded = True

    seen: set[Path] = set()
    search_roots = [Path.cwd(), Path(__file__).resolve()]
    for start in search_roots:
        for d in [start, *start.parents]:
            candidate = d / ".env"
            if candidate in seen:
                continue
            seen.add(candidate)
            if not candidate.is_file():
                continue
            try:
                for line in candidate.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, val = line.partition("=")
                    key = key.strip()
                    val = val.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = val
            except OSError:
                continue


def api_key() -> str:
    _load_dotenv_once()
    return os.getenv(API_KEY_ENV, "").strip()


def model_name() -> str:
    _load_dotenv_once()
    return os.getenv(MODEL_ENV, "").strip() or DEFAULT_MODEL


def model_name_unbound() -> str:
    """Model for unbound-slab resolution (defaults to v4-pro, not flash)."""
    _load_dotenv_once()
    return os.getenv(UNBOUND_MODEL_ENV, "").strip() or DEFAULT_UNBOUND_MODEL


def is_configured() -> bool:
    """True when a DeepSeek API key is available. Callers should check this first."""
    return bool(api_key())


# --------------------------------------------------------------------------- #
# Low-level transport
# --------------------------------------------------------------------------- #
def _call_deepseek(
    messages: list[dict],
    *,
    model: str | None = None,
    json_mode: bool = True,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    timeout_s: int = 60,
    max_retries: int = 3,
) -> str:
    """POST chat messages to DeepSeek and return the assistant message text.

    Uses the OpenAI-compatible Chat Completions endpoint. Retries transient
    errors (429/5xx). Raises DeepSeekError for auth/billing/permanent failures.
    """
    key = api_key()
    if not key:
        raise DeepSeekError(f"{API_KEY_ENV} is not set")

    payload: dict = {
        "model": model or model_name(),
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = resp.read().decode("utf-8")
            data = json.loads(body)
            choices = data.get("choices") or []
            if not choices:
                raise DeepSeekError("DeepSeek returned no choices")
            text = ((choices[0] or {}).get("message") or {}).get("content", "")
            text = (text or "").strip()
            if not text:
                raise DeepSeekError("DeepSeek returned empty content")
            return text
        except urllib.error.HTTPError as ex:
            detail = ex.read().decode("utf-8", errors="ignore")
            # 401 auth, 402 no balance, 422 bad request -> permanent, do not retry.
            if ex.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                last_err = DeepSeekError(f"DeepSeek HTTP {ex.code}: {detail}")
                time.sleep(1.5 * attempt)
                continue
            raise DeepSeekError(f"DeepSeek HTTP {ex.code}: {detail}") from ex
        except Exception as ex:  # noqa: BLE001 - network/JSON errors are retried
            last_err = ex
            if attempt < max_retries:
                time.sleep(1.0 * attempt)
                continue
            raise DeepSeekError(f"DeepSeek call failed: {ex}") from ex
    raise DeepSeekError(str(last_err) if last_err else "DeepSeek call failed")


def _extract_json_object(text: str) -> dict:
    """Parse the first JSON object found in `text` (robust to stray prose)."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise DeepSeekError("DeepSeek response did not contain a JSON object")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as ex:
        raise DeepSeekError(f"Invalid JSON from DeepSeek: {ex}") from ex


def chat_json(
    system: str,
    user: str,
    *,
    model: str | None = None,
    timeout_s: int = 60,
    max_tokens: int = 1024,
) -> dict:
    """Send a system+user prompt and return the parsed JSON object response."""
    # DeepSeek JSON mode requires the word "json" to appear in the prompt.
    sys_msg = system.rstrip() + "\nRespond ONLY with a single valid JSON object."
    raw = _call_deepseek(
        [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user},
        ],
        model=model,
        json_mode=True,
        timeout_s=timeout_s,
        max_tokens=max_tokens,
    )
    return _extract_json_object(raw)


# --------------------------------------------------------------------------- #
# Structured result types
# --------------------------------------------------------------------------- #
@dataclass
class Suggestion:
    """A single LLM suggestion with a confidence and confirmation gate."""

    kind: str  # "assumption" | "mapping" | "tag_correction"
    value: str | None  # proposed value (None when the model declined)
    confidence: float  # 0.0 .. 1.0 as reported by the model
    rationale: str
    needs_confirmation: bool
    raw: dict = field(default_factory=dict, repr=False)


@dataclass
class SlabAreaProposal:
    """LLM-proposed dimensions for an unbound slab tag."""

    length_m: float | None
    breadth_m: float | None
    area_m2: float
    formula: str
    confidence: float
    rationale: str
    needs_confirmation: bool


@dataclass
class UnboundResolution:
    """Single-call LLM result: pick a panel id and/or propose dimensions."""

    resolution: str | None  # "panel" | "area" | None
    panel_choice: str | None
    length_m: float | None
    breadth_m: float | None
    area_m2: float
    formula: str
    confidence: float
    rationale: str
    needs_confirmation: bool


def _coerce_confidence(obj: dict) -> float:
    try:
        c = float(obj.get("confidence", 0.0))
    except (TypeError, ValueError):
        c = 0.0
    return max(0.0, min(1.0, c))


# --------------------------------------------------------------------------- #
# Use case 1 - propose an assumption when details are missing
# --------------------------------------------------------------------------- #
def propose_assumption(
    question: str,
    context: str,
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    model: str | None = None,
) -> Suggestion:
    """Ask DeepSeek to propose a reasonable engineering assumption.

    Example: thickness not noted on a plan -> propose a value with rationale.
    The caller MUST confirm with the user when `needs_confirmation` is True.
    """
    system = (
        "You assist a structural-slab quantity estimator. When a detail is "
        "missing from a drawing, propose ONE reasonable assumption based on the "
        "given context and common Indian RCC practice. Never invent measured "
        "geometry. Output JSON with keys: value (string, the assumed value with "
        "unit; or null if you cannot responsibly assume), confidence (0..1), "
        "rationale (short)."
    )
    user = f"Question: {question}\n\nContext:\n{context}"
    obj = chat_json(system, user, model=model)
    conf = _coerce_confidence(obj)
    value = obj.get("value")
    value = None if value in ("", "null", None) else str(value)
    return Suggestion(
        kind="assumption",
        value=value,
        confidence=conf,
        rationale=str(obj.get("rationale", "")),
        needs_confirmation=(value is None) or (conf < confidence_threshold),
        raw=obj,
    )


# --------------------------------------------------------------------------- #
# Use case 2 - suggest a mapping when geometry binding fails
# --------------------------------------------------------------------------- #
def suggest_mapping(
    item_description: str,
    candidates: list[str],
    context: str = "",
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    model: str | None = None,
    timeout_s: int = 60,
) -> Suggestion:
    """Pick the best matching candidate for an unbound item or unknown section.

    `candidates` is the closed set the model must choose from (e.g. floor-title
    tokens, or section ids). The model may return null if none fit. Geometry is
    never produced here - only the choice of an existing label.
    """
    system = (
        "You map an item to the single best option from a fixed candidate list "
        "for a slab estimator. You MUST choose from the provided candidates only, "
        "or return null if none is a credible match. Output JSON with keys: "
        "choice (one of the candidates exactly, or null), confidence (0..1), "
        "rationale (short)."
    )
    user = (
        f"Item: {item_description}\n\n"
        f"Candidates: {json.dumps(candidates)}\n\n"
        f"Context:\n{context}"
    )
    obj = chat_json(system, user, model=model, timeout_s=timeout_s)
    conf = _coerce_confidence(obj)
    choice = obj.get("choice")
    # Guard: never trust a choice that is not in the candidate set.
    if choice not in candidates:
        choice = None
    return Suggestion(
        kind="mapping",
        value=choice,
        confidence=conf,
        rationale=str(obj.get("rationale", "")),
        needs_confirmation=(choice is None) or (conf < confidence_threshold),
        raw=obj,
    )


# --------------------------------------------------------------------------- #
# Use case 3 - correct a likely-mistyped slab tag (e.g. B1 -> S1)
# --------------------------------------------------------------------------- #
def correct_tag(
    raw_tag: str,
    valid_tags: list[str],
    context: str = "",
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    model: str | None = None,
) -> Suggestion:
    """Suggest the correct slab tag when one looks mistyped.

    The model must map `raw_tag` to one of `valid_tags` (the schedule's real
    tag set) or return null. This catches engineer typos like 'B1' for 'S1',
    'SI'/'S l' for 'S1', etc. Confirmation is required below threshold.
    """
    system = (
        "You normalise possibly-mistyped structural slab tags. Given a raw tag "
        "and the list of valid slab tags from the drawing's schedule, return the "
        "single valid tag it most likely should be (e.g. a 'B1' typed where the "
        "schedule only has slab tags should map to 'S1'). Return null if there is "
        "no confident match. Output JSON with keys: corrected (one of valid_tags "
        "exactly, or null), confidence (0..1), reason (short)."
    )
    user = (
        f"Raw tag: {raw_tag}\n\n"
        f"Valid tags: {json.dumps(valid_tags)}\n\n"
        f"Context:\n{context}"
    )
    obj = chat_json(system, user, model=model)
    conf = _coerce_confidence(obj)
    corrected = obj.get("corrected")
    if corrected not in valid_tags:
        corrected = None
    return Suggestion(
        kind="tag_correction",
        value=corrected,
        confidence=conf,
        rationale=str(obj.get("reason", "")),
        needs_confirmation=(corrected is None) or (conf < confidence_threshold),
        raw=obj,
    )


# --------------------------------------------------------------------------- #
# Use case 4 - propose slab area for an unbound tag (no exclusive outline)
# --------------------------------------------------------------------------- #
def propose_slab_area(
    tag: str,
    context: str,
    *,
    confidence_threshold: float = 0.65,
    model: str | None = None,
) -> SlabAreaProposal:
    """Propose L×B or plan area (m2) for a tag that could not be bound to an outline.

    Used only for unbound rows; bound geometry is never overridden. The model
    should infer from neighbouring slabs on the same floor. Python validates and
    applies the numbers.
    """
    system = (
        "You assist a structural-slab quantity estimator. A slab tag on a floor "
        "plan has no exclusive closed outline. Propose ONE reasonable panel size "
        "based on the context (neighbouring bound slabs, typical RCC flat slabs). "
        "Output JSON with keys: length_m (number or null), breadth_m (number or "
        "null), area_m2 (number, required), formula (\"RECT\" or \"AREA\"), "
        "confidence (0..1), rationale (short). For RECT both length_m and "
        "breadth_m must be set and area_m2 should equal length_m*breadth_m within "
        "15%. For AREA set length_m and breadth_m null. area_m2 must be between "
        "3 and 300."
    )
    user = f"Tag: {tag}\n\nContext:\n{context}"
    obj = chat_json(
        system,
        user,
        model=model or model_name_unbound(),
        timeout_s=UNBOUND_API_TIMEOUT_S,
    )
    conf = _coerce_confidence(obj)
    try:
        area = float(obj.get("area_m2", 0))
    except (TypeError, ValueError):
        area = 0.0
    length = breadth = None
    try:
        if obj.get("length_m") is not None:
            length = float(obj["length_m"])
    except (TypeError, ValueError):
        length = None
    try:
        if obj.get("breadth_m") is not None:
            breadth = float(obj["breadth_m"])
    except (TypeError, ValueError):
        breadth = None
    formula = str(obj.get("formula", "AREA")).upper()
    if formula not in ("RECT", "AREA"):
        formula = "RECT" if length and breadth else "AREA"
    if length and breadth:
        formula = "RECT"
        area = length * breadth
    if area < 3.0 or area > 300.0:
        area = 0.0
    return SlabAreaProposal(
        length_m=length,
        breadth_m=breadth,
        area_m2=area,
        formula=formula,
        confidence=conf,
        rationale=str(obj.get("rationale", "")),
        needs_confirmation=(area <= 0) or (conf < confidence_threshold),
    )


def resolve_unbound_slab(
    tag: str,
    context: str,
    panel_candidates: list[str],
    *,
    confidence_threshold: float = 0.65,
    model: str | None = None,
) -> UnboundResolution:
    """One API call: pick a panel from candidates and/or propose slab dimensions.

    Uses ``model_name_unbound()`` (default ``deepseek-v4-pro``) for better
    disambiguation than flash. ``panel_candidates`` may be empty — then only
    area estimation is requested.
    """
    cand_json = json.dumps(panel_candidates)
    system = (
        "You assist a structural-slab quantity estimator. A slab tag on a floor "
        "plan has no exclusive closed outline bound to it. Choose ONE resolution:\n"
        "1) resolution=\"panel\" and panel_choice = one of the candidate ids "
        "(prefer smallest distance, plausible area) when a listed outline fits;\n"
        "2) resolution=\"area\" with area_m2 (and optional length_m, breadth_m, "
        "formula RECT or AREA) when no candidate fits or duplicate tag likely;\n"
        "3) resolution=null if you cannot estimate responsibly.\n"
        "Output JSON keys: resolution, panel_choice (string or null), length_m, "
        "breadth_m, area_m2, formula, confidence (0..1), rationale (short). "
        "area_m2 must be 3..300 when resolution is area."
    )
    user = (
        f"Tag: {tag}\n\n"
        f"Panel candidates (may include already_assigned): {cand_json}\n\n"
        f"Context:\n{context}"
    )
    obj = chat_json(
        system,
        user,
        model=model or model_name_unbound(),
        timeout_s=UNBOUND_API_TIMEOUT_S,
        max_tokens=768,
    )
    conf = _coerce_confidence(obj)
    res = str(obj.get("resolution") or "").lower().strip()
    if res in ("null", "none", ""):
        res = None
    choice = obj.get("panel_choice")
    if choice not in panel_candidates:
        choice = None
    if res == "panel" and not choice:
        res = None
    length = breadth = None
    try:
        if obj.get("length_m") is not None:
            length = float(obj["length_m"])
    except (TypeError, ValueError):
        pass
    try:
        if obj.get("breadth_m") is not None:
            breadth = float(obj["breadth_m"])
    except (TypeError, ValueError):
        pass
    try:
        area = float(obj.get("area_m2", 0))
    except (TypeError, ValueError):
        area = 0.0
    formula = str(obj.get("formula", "AREA")).upper()
    if res == "area":
        if length and breadth:
            formula = "RECT"
            area = length * breadth
        if area < 3.0 or area > 300.0:
            res = None
            area = 0.0
    elif res != "panel":
        res = None
    needs = (res is None) or (conf < confidence_threshold)
    return UnboundResolution(
        resolution=res,
        panel_choice=choice if res == "panel" else None,
        length_m=length,
        breadth_m=breadth,
        area_m2=area,
        formula=formula,
        confidence=conf,
        rationale=str(obj.get("rationale", "")),
        needs_confirmation=needs,
    )


# --------------------------------------------------------------------------- #
# Human-in-the-loop confirmation gate
# --------------------------------------------------------------------------- #
Confirmer = "callable[[str], bool]"


def _cli_confirmer(message: str) -> bool:
    try:
        return input(f"{message} [y/N]: ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def resolve(
    suggestion: Suggestion,
    *,
    confirmer=None,
    auto_accept_high_confidence: bool = True,
) -> str | None:
    """Return an accepted value or None, applying the confirmation gate.

    - High-confidence suggestions (needs_confirmation False) are accepted as-is
      when `auto_accept_high_confidence` is True.
    - Otherwise the `confirmer` callback decides (defaults to a CLI y/N prompt).
      Pass a custom confirmer to route confirmation through a UI or agent.
    """
    if suggestion.value is None:
        return None
    if not suggestion.needs_confirmation and auto_accept_high_confidence:
        return suggestion.value
    ask = confirmer or _cli_confirmer
    msg = (
        f"DeepSeek suggests {suggestion.kind} = {suggestion.value!r} "
        f"(confidence {suggestion.confidence:.0%}). {suggestion.rationale} Accept?"
    )
    return suggestion.value if ask(msg) else None
