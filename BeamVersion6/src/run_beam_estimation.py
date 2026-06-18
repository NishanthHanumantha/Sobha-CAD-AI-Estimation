"""
BeamVersion6 CLI — DXF beam concrete/shuttering estimation.

Example:
  python src/run_beam_estimation.py ^
    --dxf "data reference\\Beam Test\\Beam -04 Test.dxf" ^
    --output "Output\\TestOutput\\Beam -04 Test_estimate.xlsx"
"""

from __future__ import annotations

import argparse
from pathlib import Path

from beam_dxf.pipeline import run_beam_report

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "Output"


def main() -> None:
    parser = argparse.ArgumentParser(description="Beam DXF estimation (BeamVersion6)")
    parser.add_argument("--dxf", type=Path, required=True, help="Input beam DXF drawing")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output Excel path or folder (default: Output/<dxf-stem>_estimate.xlsx)",
    )
    parser.add_argument(
        "--default-breadth",
        type=float,
        default=0.2,
        help="Fallback beam breadth in metres (default 0.2)",
    )
    parser.add_argument(
        "--default-depth",
        type=float,
        default=0.6,
        help="Fallback beam depth in metres (default 0.6)",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Use DeepSeek LLM for section label fixes, slab thickness, and section guidance",
    )
    args = parser.parse_args()

    dxf = args.dxf if args.dxf.is_absolute() else ROOT / args.dxf
    if not dxf.exists():
        raise FileNotFoundError(f"Input DXF not found: {dxf}")
    print(f"Input DXF: {dxf}")

    out = args.output or OUTPUT_DIR / f"{dxf.stem}_estimate.xlsx"
    out = out if out.is_absolute() else ROOT / out
    if out.suffix.lower() != ".xlsx" or (out.exists() and out.is_dir()):
        out.mkdir(parents=True, exist_ok=True)
        out = out / f"{dxf.stem}_estimate.xlsx"
    else:
        out.parent.mkdir(parents=True, exist_ok=True)

    summary = run_beam_report(
        dxf,
        out,
        default_breadth_m=args.default_breadth,
        default_depth_m=args.default_depth,
        use_llm=args.use_llm,
    )

    print("Estimation complete.")
    print(f"  Report: {out}")
    print(f"  Excel sheets: {', '.join(summary.get('excel_sheets', []))}")
    print(f"  Beams detected: {summary['beams_detected']}")
    print(f"  Total concrete: {summary['total_concrete_m3']} m3")
    print(f"  Total shuttering: {summary['total_shuttering_m2']} m2")


if __name__ == "__main__":
    main()
