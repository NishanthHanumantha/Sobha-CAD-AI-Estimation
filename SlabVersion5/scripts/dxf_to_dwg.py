"""Convert DXF files in a folder to DWG (same basename, same folder).

Uses ODA File Converter when installed; otherwise Autodesk DWG TrueView
``accoreconsole.exe``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def _oda_convert(dxf: Path, dwg: Path) -> None:
    from ezdxf.addons import odafc

    if not odafc.is_installed():
        raise RuntimeError("ODA File Converter is not installed")
    odafc.convert(dxf, dwg, version="R2018", audit=True, replace=True)


def _find_accoreconsole() -> Path | None:
    candidates = [
        Path(r"C:\Program Files\Autodesk\DWG TrueView 2025 - English\accoreconsole.exe"),
        Path(r"C:\Program Files\Autodesk\AutoCAD 2025\accoreconsole.exe"),
        Path(r"C:\Program Files\Autodesk\AutoCAD 2024\accoreconsole.exe"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def _accore_convert(dxf: Path, dwg: Path, accore: Path) -> None:
    # +SAVEAS: version then path (no dialogs)
    scr = (
        "FILEDIA 0\n"
        "CMDDIA 0\n"
        "_SAVEAS\n"
        "2018\n"
        f'"{dwg.resolve()}"\n'
        "QUIT\n"
    )
    scr_path = dxf.with_suffix(".convert.scr")
    scr_path.write_text(scr, encoding="ascii")
    try:
        proc = subprocess.run(
            [
                str(accore),
                "/i",
                str(dxf.resolve()),
                "/s",
                str(scr_path.resolve()),
                "/l",
                "en-US",
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"accoreconsole failed ({proc.returncode}): {proc.stderr[-2000:]}"
            )
    finally:
        scr_path.unlink(missing_ok=True)
    if not dwg.is_file() or dwg.stat().st_size == 0:
        raise RuntimeError(f"DWG was not created: {dwg}")


def convert_folder(folder: Path, pattern: str = "*.dxf") -> list[Path]:
    folder = folder.resolve()
    accore = _find_accoreconsole()
    use_oda = False
    try:
        from ezdxf.addons import odafc

        use_oda = odafc.is_installed()
    except Exception:
        pass

    if not use_oda and accore is None:
        raise SystemExit(
            "No DXF→DWG converter found. Install ODA File Converter "
            "(winget install ODA.ODAFileConverter) or Autodesk DWG TrueView."
        )

    written: list[Path] = []
    for dxf in sorted(folder.glob(pattern)):
        dwg = dxf.with_suffix(".dwg")
        if use_oda:
            _oda_convert(dxf, dwg)
            backend = "ODA"
        else:
            _accore_convert(dxf, dwg, accore)  # type: ignore[arg-type]
            backend = "accoreconsole"
        written.append(dwg)
        print(f"[{backend}] {dxf.name} -> {dwg.name} ({dwg.stat().st_size:,} bytes)")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert DXF files in a folder to DWG.")
    parser.add_argument("folder", type=Path, help="Folder containing DXF files")
    parser.add_argument("--pattern", default="*.dxf", help="Glob pattern (default: *.dxf)")
    args = parser.parse_args()
    if not args.folder.is_dir():
        raise SystemExit(f"Not a directory: {args.folder}")
    convert_folder(args.folder, args.pattern)


if __name__ == "__main__":
    main()
