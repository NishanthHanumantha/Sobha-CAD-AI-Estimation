from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

TAG_RE = re.compile(r"^S\d{1,3}(?:-PL)?$", re.IGNORECASE)
COLS = ("F", "G", "H", "I", "J")
COL_IDX = {"F": 6, "G": 7, "H": 8, "I": 9, "J": 10}


@dataclass
class RowVals:
    row: int
    tag: str
    vals: dict[str, float | None]


def _to_float(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _collect_rows(xlsx_path: Path) -> dict[str, list[RowVals]]:
    ws = load_workbook(xlsx_path, data_only=True)["Slabs"]
    out: dict[str, list[RowVals]] = defaultdict(list)
    for r in range(1, ws.max_row + 1):
        tag = ws.cell(r, 4).value
        if not isinstance(tag, str):
            continue
        tag = tag.strip()
        if not TAG_RE.fullmatch(tag):
            continue
        vals = {c: _to_float(ws.cell(r, COL_IDX[c]).value) for c in COLS}
        out[tag].append(RowVals(row=r, tag=tag, vals=vals))
    return out


def _pair_by_concrete(out_rows: list[RowVals], exp_rows: list[RowVals]) -> list[tuple[RowVals, RowVals]]:
    used = [False] * len(exp_rows)
    pairs: list[tuple[RowVals, RowVals]] = []
    for o in out_rows:
        best_i = None
        best_d = None
        for i, e in enumerate(exp_rows):
            if used[i]:
                continue
            ov = o.vals.get("I")
            ev = e.vals.get("I")
            d = abs((ov or 0.0) - (ev or 0.0))
            if best_d is None or d < best_d:
                best_d = d
                best_i = i
        if best_i is not None:
            used[best_i] = True
            pairs.append((o, exp_rows[best_i]))
    return pairs


def _pair_by_row(output_xlsx: Path, expected_xlsx: Path) -> list[tuple[RowVals, RowVals]]:
    ws_out = load_workbook(output_xlsx, data_only=True)["Slabs"]
    ws_exp = load_workbook(expected_xlsx, data_only=True)["Slabs"]
    max_row = min(ws_out.max_row, ws_exp.max_row)
    pairs: list[tuple[RowVals, RowVals]] = []
    for r in range(1, max_row + 1):
        to = ws_out.cell(r, 4).value
        te = ws_exp.cell(r, 4).value
        if not isinstance(to, str) or not isinstance(te, str):
            continue
        to = to.strip()
        te = te.strip()
        if not TAG_RE.fullmatch(to) or not TAG_RE.fullmatch(te):
            continue
        if to.upper() != te.upper():
            continue
        out_row = RowVals(row=r, tag=to, vals={c: _to_float(ws_out.cell(r, COL_IDX[c]).value) for c in COLS})
        exp_row = RowVals(row=r, tag=te, vals={c: _to_float(ws_exp.cell(r, COL_IDX[c]).value) for c in COLS})
        pairs.append((out_row, exp_row))
    return pairs


def compare_workbooks(output_xlsx: Path, expected_xlsx: Path, *, match_mode: str = "tag_concrete") -> dict:
    out_map = _collect_rows(output_xlsx)
    exp_map = _collect_rows(expected_xlsx)

    common_tags = sorted(set(out_map) & set(exp_map))
    if match_mode == "row":
        pairs = _pair_by_row(output_xlsx, expected_xlsx)
    else:
        pairs = []
        for tag in common_tags:
            pairs.extend(_pair_by_concrete(out_map[tag], exp_map[tag]))

    metrics: dict[str, dict[str, float | int]] = {}
    for col in COLS:
        abs_errs: list[float] = []
        pct_errs: list[float] = []
        for o, e in pairs:
            ov = o.vals.get(col)
            ev = e.vals.get(col)
            if ov is None or ev is None:
                continue
            d = abs(ov - ev)
            abs_errs.append(d)
            if abs(ev) > 1e-9:
                pct_errs.append((d / abs(ev)) * 100.0)
        if abs_errs:
            metrics[col] = {
                "n": len(abs_errs),
                "mae": round(sum(abs_errs) / len(abs_errs), 4),
                "mape_pct": round(sum(pct_errs) / max(len(pct_errs), 1), 2),
            }
        else:
            metrics[col] = {"n": 0, "mae": None, "mape_pct": None}

    top_concrete = []
    for o, e in pairs:
        ov = o.vals.get("I")
        ev = e.vals.get("I")
        if ov is None or ev is None:
            continue
        top_concrete.append(
            {
                "tag": o.tag,
                "out_row": o.row,
                "expected_row": e.row,
                "out_concrete": round(ov, 6),
                "expected_concrete": round(ev, 6),
                "abs_diff": round(abs(ov - ev), 6),
            }
        )
    top_concrete.sort(key=lambda x: x["abs_diff"], reverse=True)

    return {
        "output_xlsx": str(output_xlsx),
        "expected_xlsx": str(expected_xlsx),
        "match_mode": match_mode,
        "output_tag_count": len(out_map),
        "expected_tag_count": len(exp_map),
        "common_tag_count": len(common_tags),
        "paired_rows": len(pairs),
        "metrics": metrics,
        "top_concrete_diffs": top_concrete[:25],
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Compare slab output workbook against expected workbook")
    parser.add_argument("--output", type=Path, required=True, help="Generated output workbook")
    parser.add_argument("--expected", type=Path, required=True, help="Expected workbook for comparison")
    parser.add_argument("--report", type=Path, default=Path("Output2/slab_comparison_report.json"))
    parser.add_argument(
        "--match-mode",
        choices=["tag_concrete", "row"],
        default="tag_concrete",
        help="Pair rows by tag+closest concrete (legacy) or by same sheet row",
    )
    args = parser.parse_args()

    report = compare_workbooks(args.output, args.expected, match_mode=args.match_mode)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote comparison report: {args.report}")
    print(f"Paired rows: {report['paired_rows']}, common tags: {report['common_tag_count']}")
    for c in COLS:
        m = report["metrics"][c]
        print(f"{c}: n={m['n']} mae={m['mae']} mape={m['mape_pct']}")


if __name__ == "__main__":
    main()
