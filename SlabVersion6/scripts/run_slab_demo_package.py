"""
Build the slab demo package: run all 5 reference drawings with a progress bar.

Uses DemoBatchResponder for LLM drawings (no input() prompts).

Run from SlabVersion6:
  set PYTHONPATH=src
  python scripts/run_slab_demo_package.py

Output:
  Output/Demo/<id>_estimate.xlsx
  Output/Demo/demo_summary.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from openpyxl import load_workbook  # noqa: E402

from slab_dxf.dxf_only import run_dxf_only_report  # noqa: E402
from slab_dxf.responders import DemoBatchResponder  # noqa: E402

OUT_DIR = ROOT / "Output" / "Demo"
EO_DIR = REPO / "SharePoint_Package" / "Slab_and_Beam_Concrete_Estimation" / "Slab" / "Estimator Output"

DRAWINGS = [
    {
        "id": "01_Slab04_Test",
        "title": "Drawing 1 — Slab -04 Test",
        "dxf": ROOT / r"data reference\Slab Test\Slab -04 Test.dxf",
        "use_llm": False,
        "llm_note": "Not required — thickness from NOTE; all S-tags bound.",
        "eo": EO_DIR / "Slab04Test_EO.xlsx",
    },
    {
        "id": "02_Slab03_Test",
        "title": "Drawing 2 — Slab -03 Test",
        "dxf": ROOT / r"data reference\Slab Test\Slab -03 test.dxf",
        "use_llm": False,
        "llm_note": "Not required — standard tagged slab plan.",
        "eo": EO_DIR / "Slab03_Test_EO.xlsx",
    },
    {
        "id": "03_Slab04_Terrace",
        "title": "Drawing 3 — Slab-04 Terrace",
        "dxf": ROOT / r"data reference\Slab Test\With LLM\Slab-04_terrace.dxf",
        "use_llm": True,
        "llm_note": "LLM for unbound/orphan panels if geometry binding gaps exist.",
        "eo": EO_DIR / "Slab04_Terrace_EO.xlsx",
    },
    {
        "id": "04_Without_Note",
        "title": "Drawing 4 — Without thickness NOTE",
        "dxf": ROOT / r"data reference\Slab Test\With LLM\Slab -04 Test - Without Note.dxf",
        "use_llm": True,
        "llm_note": "LLM proposes slab thickness when NOTE block is missing.",
        "eo": None,
    },
    {
        "id": "05_Missing_Tag",
        "title": "Drawing 5 — Missing tags",
        "dxf": ROOT / r"data reference\Slab Test\With LLM\Slab -04 Test missing tag.dxf",
        "use_llm": True,
        "llm_note": "LLM names orphan outlines (U-tags) where S-tags were removed.",
        "eo": None,
    },
]


def _bar(done: int, total: int, width: int = 36) -> str:
    if total <= 0:
        return "[" + ("-" * width) + "]"
    filled = int(width * done / total)
    return "[" + "#" * filled + "-" * (width - filled) + "]"


def _print_progress(done: int, total: int, label: str) -> None:
    pct = 100.0 * done / total if total else 0.0
    line = f"\r{_bar(done, total)} {done}/{total} ({pct:5.1f}%)  {label[:52]:<52}"
    print(line, end="", flush=True)


def _model_totals(xlsx: Path) -> tuple[float | None, float | None, int]:
    wb = load_workbook(xlsx, data_only=True)
    if "Summary" not in wb.sheetnames:
        return None, None, 0
    ws = wb["Summary"]
    conc = shut = None
    review = 0
    for r in range(1, ws.max_row + 1):
        a = ws.cell(r, 1).value
        if a == "TOTAL":
            conc = ws.cell(r, 7).value
            shut = ws.cell(r, 8).value
        if isinstance(a, str) and "Review items" in a:
            try:
                review = int(a.split(":")[1].split()[0])
            except (IndexError, ValueError):
                pass
    return (
        round(float(conc), 3) if conc is not None else None,
        round(float(shut), 3) if shut is not None else None,
        review,
    )


def _eo_totals(xlsx: Path | None) -> tuple[float | None, float | None]:
    if xlsx is None or not xlsx.is_file():
        return None, None
    wb = load_workbook(xlsx, data_only=True)
    conc = shut = None
    for sn in wb.sheetnames:
        ws = wb[sn]
        for r in range(1, ws.max_row + 1):
            label = ws.cell(r, 1).value
            if not isinstance(label, str):
                continue
            su = label.upper()
            if "CONCRETE" in su and conc is None:
                for c in range(2, min(12, ws.max_column + 1)):
                    v = ws.cell(r, c).value
                    if isinstance(v, (int, float)) and v > 0:
                        conc = float(v)
                        break
            if "SHUTTER" in su and shut is None:
                for c in range(2, min(12, ws.max_column + 1)):
                    v = ws.cell(r, c).value
                    if isinstance(v, (int, float)) and v > 0:
                        shut = float(v)
                        break
            if label == "TOTAL" or su == "TOTAL":
                row_vals = [
                    ws.cell(r, c).value
                    for c in range(1, min(12, ws.max_column + 1))
                ]
                nums = [float(v) for v in row_vals if isinstance(v, (int, float))]
                if len(nums) >= 2:
                    conc = conc or nums[-2]
                    shut = shut or nums[-1]
    return (
        round(conc, 3) if conc is not None else None,
        round(shut, 3) if shut is not None else None,
    )


def _pct(model: float | None, eo: float | None) -> str:
    if model is None or eo is None or eo == 0:
        return "n/a"
    return f"{100.0 * model / eo:.1f}%"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total = len(DRAWINGS)
    results: list[dict] = []

    print("Slab demo package build")
    print(f"Output folder: {OUT_DIR}")
    print()

    for i, spec in enumerate(DRAWINGS):
        label = f"{spec['id']} ..."
        _print_progress(i, total, label)

        dxf: Path = spec["dxf"]
        if not dxf.is_file():
            print(f"\n  SKIP missing DXF: {dxf}")
            results.append({"id": spec["id"], "title": spec["title"], "status": "missing_dxf", "error": str(dxf)})
            continue

        out = OUT_DIR / f"{spec['id']}_estimate.xlsx"
        t0 = time.perf_counter()
        responder = DemoBatchResponder() if spec["use_llm"] else None
        try:
            summary = run_dxf_only_report(
                dxf,
                out,
                use_llm=spec["use_llm"],
                responder=responder,
            )
            elapsed = round(time.perf_counter() - t0, 1)
            m_conc, m_shut, review = _model_totals(out)
            e_conc, e_shut = _eo_totals(spec.get("eo"))
            llm_extra = {}
            if responder is not None:
                llm_extra = {
                    "llm_tag_corrections": len(responder.proposals.get("tag_corrections", [])),
                    "llm_bindings": len(responder.proposals.get("slab_bindings", [])),
                    "llm_unbound": len(responder.proposals.get("unbound_estimates", [])),
                    "llm_orphans": len(responder.proposals.get("orphan_tags", [])),
                }
            results.append(
                {
                    "id": spec["id"],
                    "title": spec["title"],
                    "input_dxf": str(dxf),
                    "output_xlsx": str(out),
                    "use_llm": spec["use_llm"],
                    "llm_note": spec["llm_note"],
                    "elapsed_s": elapsed,
                    "status": "ok",
                    "floors": summary.get("floors_detected"),
                    "slabs_total": summary.get("slabs_total"),
                    "review_items": summary.get("review_items", review),
                    "model_concrete_m3": m_conc or summary.get("total_concrete_m3"),
                    "model_shuttering_m2": m_shut or summary.get("total_shuttering_m2"),
                    "estimator_concrete_m3": e_conc,
                    "estimator_shuttering_m2": e_shut,
                    "concrete_vs_eo": _pct(m_conc, e_conc),
                    "shuttering_vs_eo": _pct(m_shut, e_shut),
                    "estimator_eo": str(spec["eo"]) if spec.get("eo") else None,
                    **llm_extra,
                }
            )
        except Exception as ex:
            results.append(
                {
                    "id": spec["id"],
                    "title": spec["title"],
                    "status": "error",
                    "error": f"{type(ex).__name__}: {ex}",
                }
            )

    _print_progress(total, total, "Complete")
    print("\n")

    summary_path = OUT_DIR / "demo_summary.json"
    summary_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("Results:")
    print(f"  {'Drawing':<22} {'LLM':^5} {'Conc m3':>9} {'EO m3':>9} {'vs EO':>7} {'Time':>7}")
    print("  " + "-" * 62)
    for r in results:
        if r.get("status") != "ok":
            print(f"  {r.get('id','?'):<22}  FAIL  {r.get('error','')[:40]}")
            continue
        print(
            f"  {r['id']:<22} {'Y' if r['use_llm'] else 'N':^5} "
            f"{r.get('model_concrete_m3') or 0:>9.3f} "
            f"{r.get('estimator_concrete_m3') or 0:>9} "
            f"{r.get('concrete_vs_eo','n/a'):>7} "
            f"{r.get('elapsed_s',0):>6.0f}s"
        )
    print(f"\nSummary JSON: {summary_path}")
    failed = sum(1 for r in results if r.get("status") != "ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
