"""
SlabVersion5 CLI — DXF-only slab concrete/shuttering estimation.

Examples:
  python src/run_slab_estimation.py --dxf "data reference\\Slab\\drawing.dxf"
  python src/run_slab_estimation.py --dxf-only --use-llm --reconstruct-panels \\
      --dxf "data reference\\Slab\\drawing.dxf" --output Output\\estimate.xlsx
"""

from __future__ import annotations

import argparse
from pathlib import Path

from slab_dxf.dxf_only import run_dxf_only_report

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DXF = ROOT / "data reference" / "Slab"
OUTPUT_DIR = ROOT / "Output"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Slab DXF-only estimation (SlabVersion5)"
    )
    parser.add_argument(
        "--dxf",
        type=Path,
        required=True,
        help="Input slab DXF drawing",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output Excel path (default: Output/<dxf-stem>_estimate.xlsx)",
    )
    parser.add_argument(
        "--default-thickness",
        type=float,
        default=0.15,
        help="Fallback slab thickness in metres when no note / LLM assumption",
    )
    parser.add_argument(
        "--only-title",
        type=str,
        default=None,
        help="Process only the floor block whose title contains this text",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Use DeepSeek for tag fixes, thickness assumptions, binding fallback",
    )
    parser.add_argument(
        "--reconstruct-panels",
        action="store_true",
        help="Rebuild closed panels from open framing-line networks (shapely)",
    )
    parser.add_argument(
        "--frame-layers",
        default=None,
        help="Comma-separated framing layers for panel reconstruction",
    )
    parser.add_argument(
        "--snap-tol-mm",
        type=float,
        default=50.0,
        help="Endpoint snap tolerance in mm before polygonising (default 50)",
    )
    args = parser.parse_args()

    dxf = args.dxf if args.dxf.is_absolute() else ROOT / args.dxf
    if not dxf.exists():
        raise FileNotFoundError(f"Input DXF not found: {dxf}")
    print(f"Input DXF: {dxf}")

    out = args.output or OUTPUT_DIR / f"{dxf.stem}_estimate.xlsx"
    out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)

    summary = run_dxf_only_report(
        dxf,
        out,
        default_thickness_m=args.default_thickness,
        title_filter=args.only_title,
        use_llm=args.use_llm,
        reconstruct_panels=args.reconstruct_panels,
        frame_layers=(
            {s.strip() for s in args.frame_layers.split(",") if s.strip()}
            if args.frame_layers
            else None
        ),
        snap_tol_mm=args.snap_tol_mm,
    )

    print("Estimation complete.")
    print(f"  Report: {out}")
    print(f"  Floors detected: {summary['floors_detected']}")
    print(f"  Slabs total: {summary['slabs_total']} (bound: {summary['slabs_bound']})")
    print(f"  Total concrete: {summary['total_concrete_m3']} m3")
    print(f"  Total shuttering: {summary['total_shuttering_m2']} m2")


if __name__ == "__main__":
    main()
