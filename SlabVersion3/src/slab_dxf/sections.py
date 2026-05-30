from __future__ import annotations

from dataclasses import dataclass

# Per-section DXF title matching (all tokens must appear in cleaned title text).
# exclude: drop titles containing any of these substrings (avoids wrong floor copy).
@dataclass(frozen=True)
class ViewportSpec:
    patterns: tuple[str, ...]
    exclude: tuple[str, ...] = ()


def _vp(patterns: list[str], exclude: list[str] | None = None) -> ViewportSpec:
    return ViewportSpec(tuple(patterns), tuple(exclude or []))


VIEWPORT_BY_SECTION: dict[str, ViewportSpec] = {
    "b2_tower": _vp(["BASEMENT 02", "FRAMING"]),
    "b2_podium": _vp(["BASEMENT 02", "FRAMING"]),
    "b1_tower": _vp(["BASEMENT 01", "FRAMING"]),
    "b1_podium": _vp(["BASEMENT 01", "FRAMING"]),
    "b3": _vp(["BASEMENT 03", "FRAMING"]),
    "b3_ssl": _vp(["BASEMENT-03", "SSL"]),
    "ground_tower": _vp(["GROUND", "FRAMING"], ["STILT", "BASEMENT", "TYPICAL"]),
    "ground_podium": _vp(["GROUND", "FRAMING"], ["STILT", "BASEMENT", "TYPICAL"]),
    "stilt_1_tower": _vp(["STILT", "01", "FRAMING"], ["02", "03", "04", "08"]),
    "stilt_1_podium": _vp(["STILT", "01", "FRAMING"], ["02", "03", "04", "08"]),
    "stilt_2_tower": _vp(["STILT", "02", "FRAMING"], ["01", "03", "04", "08"]),
    "stilt_2_podium": _vp(["STILT", "02", "FRAMING"], ["01", "03", "04", "08"]),
    "stilt_3_tower": _vp(["STILT", "03", "FRAMING"], ["01", "02", "04", "08"]),
    "stilt_3_podium": _vp(["STILT", "03", "FRAMING"], ["01", "02", "04", "08"]),
    "stilt_04_tower": _vp(["STILT", "04", "FRAMING"], ["01", "02", "03"]),
    "stilt_04_podium": _vp(["STILT", "04", "FRAMING"], ["01", "02", "03"]),
    "podium_floor_tower": _vp(["PODIUM FLOOR", "9TH", "FRAMING"]),
    "podium_floor_podium": _vp(["PODIUM FLOOR", "9TH", "FRAMING"]),
    "10th_floor_slab_quan": _vp(["10TH", "FRAMING"]),
    "service_floor_19th_3": _vp(["SERVICE", "FRAMING"]),
    "typical": _vp(["TYPICAL", "FRAMING"], ["WITHOUT", "REFUGE"]),
    "typical_1": _vp(["WITHOUT", "1BHK", "FRAMING"]),
    "refuge_floor_16th_24": _vp(["REFUGE", "FRAMING"]),
    "63rd_floor_fitness_c": _vp(["63RD", "FITNESS", "FRAMING"]),
    "64th_floor_swimming": _vp(["64TH", "SWIMMING", "POOL", "FRAMING"], ["DECK"]),
    "64th_floor_swimming_1": _vp(["64TH", "DECK", "FRAMING"]),
    "terrace": _vp(["TERRACE", "FRAMING"]),
}

# Backward-compatible plain pattern lists for code that expects list[str]
VIEWPORT_PATTERNS_LEGACY: dict[str, list[str]] = {
    k: list(v.patterns) for k, v in VIEWPORT_BY_SECTION.items()
}

ENABLED_SECTIONS: tuple[str, ...] = (
    "b2_tower",
    "b2_podium",
    "b1_tower",
    "b1_podium",
)

LOW_CONFIDENCE_RETUNE_SECTIONS: tuple[str, ...] = (
    "stilt_3_podium",
    "stilt_3_tower",
    "stilt_1_tower",
    "stilt_2_tower",
    "ground_tower",
)


@dataclass(frozen=True)
class SectionViewportConfig:
    section_id: str
    title_patterns: list[str]
    prefer_sewri: bool = True

    @classmethod
    def from_section_id(cls, section_id: str) -> SectionViewportConfig:
        spec = VIEWPORT_BY_SECTION.get(section_id)
        if not spec:
            raise KeyError(f"No viewport patterns for section {section_id}")
        return cls(section_id=section_id, title_patterns=list(spec.patterns))
