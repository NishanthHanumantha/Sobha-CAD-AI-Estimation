"""Split a multi-floor slab DXF into one file per floor plan (modelspace).

Floor plans are detected via the same title discovery used by the slab estimator
(``discover_floor_titles``). Each modelspace entity is assigned to the nearest
floor title using its bounding-box centre.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import ezdxf
from ezdxf import bbox
from ezdxf.addons.importer import Importer
from ezdxf.document import Drawing

# Allow running as: PYTHONPATH=src python scripts/split_dxf_by_floor.py
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from slab_dxf.dxf_only import discover_floor_titles  # noqa: E402


def _nearest_title_index(
    x: float, y: float, titles: list[tuple[float, float, str]]
) -> int:
    best_i = 0
    best_d = float("inf")
    for i, (tx, ty, _name) in enumerate(titles):
        d = math.hypot(x - tx, y - ty)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i


def _entity_centroid(entity) -> tuple[float, float] | None:
    try:
        ext = bbox.extents([entity], fast=True)
    except Exception:
        return None
    if not ext.has_data:
        return None
    return (
        (float(ext.extmin.x) + float(ext.extmax.x)) / 2.0,
        (float(ext.extmin.y) + float(ext.extmax.y)) / 2.0,
    )


def _slug_from_title(name: str) -> str:
    s = name.upper()
    for token in ("FRAMING", "PLAN", "FLOOR", "LVL", "LEVEL", "&"):
        s = s.replace(token, " ")
    s = re.sub(r"[^A-Z0-9]+", "_", s).strip("_")
    return s.lower()[:48] or "floor"


def _new_doc_like(source: Drawing) -> Drawing:
    version = source.dxfversion or "R2018"
    try:
        return ezdxf.new(version)
    except Exception:
        return ezdxf.new("R2018")


def split_dxf_by_floor(
    source_path: Path,
    output_dir: Path,
    *,
    stem: str | None = None,
) -> list[Path]:
    source_path = source_path.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.readfile(source_path)
    titles = discover_floor_titles(doc)
    if not titles:
        raise SystemExit(
            f"No floor plan titles found in {source_path.name}. "
            "Expected TEXT/MTEXT like 'GROUND FLOOR FRAMING PLAN'."
        )

    msp = doc.modelspace()
    by_floor: list[list] = [[] for _ in titles]
    skipped = 0
    for entity in msp:
        c = _entity_centroid(entity)
        if c is None:
            skipped += 1
            continue
        by_floor[_nearest_title_index(c[0], c[1], titles)].append(entity)

    base_stem = stem or source_path.stem.strip()
    written: list[Path] = []

    for i, (_tx, _ty, title) in enumerate(titles):
        entities = by_floor[i]
        slug = _slug_from_title(title)
        out_path = output_dir / f"{base_stem}_{slug}.dxf"

        dest = _new_doc_like(doc)
        dest.filename = str(out_path)
        importer = Importer(doc, dest)
        target = dest.modelspace()
        for entity in entities:
            importer.import_entity(entity, target)
        importer.finalize()
        dest.saveas(out_path)
        written.append(out_path)
        print(f"{title}: {len(entities)} entities -> {out_path.name}")

    if skipped:
        print(f"Skipped {skipped} entities with no measurable extent.")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Split a multi-floor slab DXF into one DXF per floor plan."
    )
    parser.add_argument(
        "--dxf",
        type=Path,
        required=True,
        help="Input DXF with multiple floor plans in modelspace",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output folder (default: <dxf_dir>/split)",
    )
    parser.add_argument(
        "--stem",
        default=None,
        help="Output filename stem (default: input file stem)",
    )
    args = parser.parse_args()
    out = args.output_dir or (args.dxf.parent / "split")
    split_dxf_by_floor(args.dxf, out, stem=args.stem)
    print(f"Wrote {len(list(out.glob('*.dxf')))} files to {out}")


if __name__ == "__main__":
    main()
