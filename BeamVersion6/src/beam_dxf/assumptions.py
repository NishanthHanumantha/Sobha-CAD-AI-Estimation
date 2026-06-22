"""Shared helpers for slab/section assumption reporting."""

from __future__ import annotations

from typing import Any


def slab_thickness_to_dict(st: Any) -> dict | None:
    """Serialize slab thickness for API/Excel (tolerates stale bool placeholders)."""
    if st is None or isinstance(st, bool):
        return None
    if isinstance(st, dict):
        return {
            "value_mm": st.get("value_mm"),
            "value_m": st.get("value_m"),
            "source": st.get("source"),
            "rationale": st.get("rationale") or "",
            "from_drawing": st.get("from_drawing", True),
        }
    return {
        "value_mm": st.value_mm,
        "value_m": st.value_m,
        "source": st.source,
        "rationale": getattr(st, "rationale", ""),
        "from_drawing": getattr(st, "from_drawing", True),
    }


def slab_thickness_from_drawing(st: Any) -> bool:
    if st is None or isinstance(st, bool):
        return True
    if isinstance(st, dict):
        return bool(st.get("from_drawing", True))
    return bool(getattr(st, "from_drawing", True))
