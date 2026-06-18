"""
Two-phase orchestration of the slab pipeline for a web UI.

The console pipeline asks the user questions mid-run via ``input()``. A browser
cannot block like that, so the work is split into two non-blocking passes that
share the exact same estimation engine (``run_dxf_only_report``):

  analyze(...)  -> runs with an AutoResponder: produces a *preliminary* estimate
                   and a list of every decision the LLM proposed (per-floor
                   thickness assumptions, mistyped-tag fixes, floors needing a
                   manual area). Nothing blocks; high-confidence items are
                   auto-applied so the preview is realistic.

  finalize(...) -> runs with a DictResponder built from the user's confirmations
                   (edited thicknesses, accepted tag fixes, typed areas) and
                   writes the final Excel workbook.

Both passes are deterministic in geometry; the LLM only ever proposes
text/naming/assumptions, exactly as in the CLI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .dxf_only import run_dxf_only_report
from .responders import AutoResponder, DictResponder


@dataclass
class RunOptions:
    """Engine options mirroring the CLI flags."""

    use_llm: bool = True
    reconstruct_panels: bool = False
    frame_layers: set[str] | None = None
    snap_tol_mm: float = 50.0
    default_thickness_m: float = 0.15
    title_filter: str | None = None

    @classmethod
    def from_form(cls, form: dict) -> "RunOptions":
        def _truthy(v) -> bool:
            return str(v).lower() in ("1", "true", "on", "yes")

        fl = (form.get("frame_layers") or "").strip()
        layers = {s.strip() for s in fl.split(",") if s.strip()} or None
        title = (form.get("title_filter") or "").strip() or None
        try:
            snap = float(form.get("snap_tol_mm") or 50.0)
        except (TypeError, ValueError):
            snap = 50.0
        try:
            thk = float(form.get("default_thickness_mm") or 150.0) / 1000.0
        except (TypeError, ValueError):
            thk = 0.15
        return cls(
            use_llm=_truthy(form.get("use_llm", True)),
            reconstruct_panels=_truthy(form.get("reconstruct_panels", False)),
            frame_layers=layers,
            snap_tol_mm=snap,
            default_thickness_m=thk,
            title_filter=title,
        )


def analyze(dxf_path: Path, options: RunOptions, work_dir: Path) -> dict:
    """Preliminary pass: estimate + collect everything needing confirmation."""
    work_dir.mkdir(parents=True, exist_ok=True)
    preview_xlsx = work_dir / "preview.xlsx"
    responder = AutoResponder()
    summary = run_dxf_only_report(
        Path(dxf_path),
        preview_xlsx,
        default_thickness_m=options.default_thickness_m,
        title_filter=options.title_filter,
        use_llm=options.use_llm,
        reconstruct_panels=options.reconstruct_panels,
        frame_layers=options.frame_layers,
        snap_tol_mm=options.snap_tol_mm,
        responder=responder,
    )
    # De-duplicate proposed tag corrections (same FROM may appear per instance).
    seen: set[str] = set()
    tag_props = []
    for c in responder.proposals["tag_corrections"]:
        key = str(c["from"]).upper()
        if key in seen:
            continue
        seen.add(key)
        tag_props.append(c)

    bind_props = []
    seen_bind: set[str] = set()
    for b in responder.proposals.get("slab_bindings") or []:
        if b.get("auto_applied"):
            continue
        key = str(b.get("tag", "")).upper()
        if not key or key in seen_bind:
            continue
        seen_bind.add(key)
        bind_props.append(b)

    unbound_props = []
    seen_ub: set[str] = set()
    for u in responder.proposals.get("unbound_estimates") or []:
        if u.get("auto_applied"):
            continue
        key = str(u.get("tag", "")).upper()
        if not key or key in seen_ub:
            continue
        seen_ub.add(key)
        unbound_props.append(u)

    orphan_props = [
        o
        for o in (responder.proposals.get("orphan_tags") or [])
        if not o.get("auto_applied")
    ]

    return {
        "summary": summary,
        "proposals": {
            "thickness": responder.proposals["thickness"],
            "tag_corrections": tag_props,
            "slab_bindings": bind_props,
            "unbound_estimates": unbound_props,
            "orphan_tags": orphan_props,
            "manual_floors": responder.proposals["manual_floors"],
        },
    }


def finalize(
    dxf_path: Path,
    options: RunOptions,
    confirmations: dict,
    output_xlsx: Path,
) -> dict:
    """Final pass: apply user confirmations and write the output workbook."""
    responder = DictResponder(confirmations)
    summary = run_dxf_only_report(
        Path(dxf_path),
        Path(output_xlsx),
        default_thickness_m=options.default_thickness_m,
        title_filter=options.title_filter,
        use_llm=options.use_llm,
        reconstruct_panels=options.reconstruct_panels,
        frame_layers=options.frame_layers,
        snap_tol_mm=options.snap_tol_mm,
        responder=responder,
    )
    return summary
