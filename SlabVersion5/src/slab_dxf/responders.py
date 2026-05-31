"""
Pluggable interaction backends for the slab pipeline.

The estimation pipeline occasionally needs a human decision: confirm an LLM
slab-thickness assumption, accept a mistyped-tag correction, or type a slab
area for a floor with no tagged panels. Historically these used ``input()``,
which blocks - unusable from a web server.

A ``Responder`` abstracts those decisions so the SAME pipeline can run:
  * ConsoleResponder - interactive CLI (preserves the original behaviour).
  * AutoResponder    - non-blocking; records every proposal and auto-applies
                       only high-confidence items (used for the web "analyze"
                       pass that shows the user what the LLM proposes).
  * DictResponder    - applies the user's confirmations from the web form
                       (used for the "finalize" pass that writes the Excel).

LLM binding suggestions are intentionally not surfaced as questions in the
non-interactive responders: close/high-confidence ones auto-apply inside the
pipeline, the rest are simply skipped, keeping the web flow focused on the
three user-facing decisions (thickness, tag fixes, manual areas).
"""

from __future__ import annotations

import re


def _parse_mm(text) -> int | None:
    """Parse a thickness in mm from free text ('150', '150 mm', '0.15 m')."""
    if text is None:
        return None
    s = str(text).lower()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    val = float(m.group(1))
    if "mm" in s:
        mm = val
    elif re.search(r"\bm\b|metre|meter", s) and val < 5:
        mm = val * 1000.0
    elif val < 5:
        mm = val * 1000.0
    else:
        mm = val
    mm_i = int(round(mm))
    return mm_i if 50 <= mm_i <= 600 else None


class Responder:
    """Base interaction backend. Defaults are non-interactive and safe."""

    interactive = False
    binding_confirmer = staticmethod(lambda _msg: False)

    def __init__(self) -> None:
        self.proposals: dict[str, list] = {
            "thickness": [],
            "tag_corrections": [],
            "manual_floors": [],
        }

    def thickness(
        self, floor, suggested_mm, confidence, rationale, default_mm
    ) -> float:
        return float(suggested_mm if suggested_mm is not None else default_mm)

    def confirm_tag(self, from_tag, to_tag, confidence, rationale, auto) -> bool:
        return bool(auto)

    def manual_area(self, floor, detected_area_m2, n_outlines, guidance) -> str:
        return ""


class ConsoleResponder(Responder):
    """Original interactive CLI behaviour (input() prompts)."""

    interactive = True
    binding_confirmer = None  # -> deepseek_client falls back to its CLI y/N

    def thickness(self, floor, suggested_mm, confidence, rationale, default_mm) -> float:
        if suggested_mm is not None:
            prompt = (
                "\n[ASSUMPTION NEEDED] No slab-thickness note was found "
                f"for '{floor}'.\n"
                f"  DeepSeek suggests: {suggested_mm} mm "
                f"(confidence {confidence:.0%})\n"
                f"  Reason: {rationale}\n"
                "  -> Press Enter to ACCEPT, or type the correct thickness in mm: "
            )
        else:
            prompt = (
                f"\n[ASSUMPTION NEEDED] No slab-thickness note for '{floor}' and "
                "DeepSeek could not propose one.\n"
                f"  -> Type the slab thickness in mm (Enter for default "
                f"{int(default_mm)} mm): "
            )
        try:
            ans = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            ans = ""
        if ans == "" or ans.lower() in ("y", "yes"):
            return float(suggested_mm if suggested_mm is not None else default_mm)
        user_mm = _parse_mm(ans)
        if user_mm is None:
            try:
                ans2 = input("  Enter a numeric thickness in mm: ").strip()
            except (EOFError, KeyboardInterrupt):
                ans2 = ""
            user_mm = _parse_mm(ans2)
        if user_mm is not None:
            return float(user_mm)
        return float(suggested_mm if suggested_mm is not None else default_mm)

    def confirm_tag(self, from_tag, to_tag, confidence, rationale, auto) -> bool:
        if auto:
            return True
        try:
            ans = input(
                f"  Fix tag {from_tag!r} -> {to_tag!r} "
                f"(confidence {confidence:.0%})? [y/N]: "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        return ans in ("y", "yes")

    def manual_area(self, floor, detected_area_m2, n_outlines, guidance) -> str:
        prompt = (
            f"\n[NO SLAB TAGS] Floor '{floor}' has no slab tags/panels detected.\n"
            f"{guidance}"
            f"  Detected {n_outlines} outline(s) totalling {detected_area_m2:.2f} m2.\n"
            "  Enter slab area(s): total m2 (e.g. 120) and/or panels LxB "
            "(e.g. 10x12, 8x6). Enter to keep detected outlines: "
        )
        try:
            return input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            return ""


class AutoResponder(Responder):
    """Records every proposal and auto-applies only high-confidence items.

    Used by the web "analyze" pass: it never blocks, produces a preliminary
    estimate, and exposes ``.proposals`` so the UI can ask the user to confirm.
    """

    def thickness(self, floor, suggested_mm, confidence, rationale, default_mm) -> float:
        chosen = suggested_mm if suggested_mm is not None else int(default_mm)
        self.proposals["thickness"].append(
            {
                "floor": floor,
                "suggested_mm": suggested_mm,
                "default_mm": int(default_mm),
                "confidence": round(confidence, 3) if confidence is not None else None,
                "rationale": rationale,
                "applied_mm": int(chosen),
            }
        )
        return float(chosen)

    def confirm_tag(self, from_tag, to_tag, confidence, rationale, auto) -> bool:
        self.proposals["tag_corrections"].append(
            {
                "from": from_tag,
                "to": to_tag,
                "confidence": round(confidence, 3) if confidence is not None else None,
                "rationale": rationale,
                "auto_applied": bool(auto),
            }
        )
        return bool(auto)

    def manual_area(self, floor, detected_area_m2, n_outlines, guidance) -> str:
        self.proposals["manual_floors"].append(
            {
                "floor": floor,
                "detected_area_m2": round(detected_area_m2, 3),
                "outlines": n_outlines,
                "guidance": guidance.strip() if guidance else "",
            }
        )
        return ""  # preliminary keeps detected outlines


class DictResponder(Responder):
    """Applies the user's confirmations gathered from the web form.

    confirmations = {
      "thickness": {floor_name: mm, ...},
      "tag_corrections": ["B1", "C2", ...],   # FROM-tags the user accepted
      "manual_areas": {floor_name: "10x12, 8x6", ...},
    }
    """

    def __init__(self, confirmations: dict | None = None) -> None:
        super().__init__()
        c = confirmations or {}
        self._thk = {str(k).upper(): v for k, v in (c.get("thickness") or {}).items()}
        self._tags = {str(t).upper() for t in (c.get("tag_corrections") or [])}
        self._manual = {
            str(k).upper(): v for k, v in (c.get("manual_areas") or {}).items()
        }

    def thickness(self, floor, suggested_mm, confidence, rationale, default_mm) -> float:
        override = self._thk.get(str(floor).upper())
        mm = _parse_mm(override) if override is not None else None
        chosen = mm if mm is not None else (
            suggested_mm if suggested_mm is not None else int(default_mm)
        )
        self.proposals["thickness"].append(
            {"floor": floor, "applied_mm": int(chosen), "user_override": mm is not None}
        )
        return float(chosen)

    def confirm_tag(self, from_tag, to_tag, confidence, rationale, auto) -> bool:
        accepted = str(from_tag).upper() in self._tags
        self.proposals["tag_corrections"].append(
            {"from": from_tag, "to": to_tag, "accepted": accepted}
        )
        return accepted

    def manual_area(self, floor, detected_area_m2, n_outlines, guidance) -> str:
        return self._manual.get(str(floor).upper(), "")
