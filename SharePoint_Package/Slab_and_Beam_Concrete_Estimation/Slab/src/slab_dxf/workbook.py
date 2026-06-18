from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


@dataclass
class WorkbookSlabRow:
    tag: str
    sno: int | None
    nos: float
    length_or_area: float
    breadth_or_perimeter: float | None
    thickness_m: float
    formula_type: str  # RECT | AREA
    concrete_qty: float
    shuttering_qty: float
    sheet_row: int


@dataclass
class SlabSectionBlock:
    section_id: str
    label: str
    floor_name: str
    block_type: str  # tower | podium | other
    block_code: str | None
    rows: list[WorkbookSlabRow]


def _looks_like_tag(text: str) -> bool:
    s = text.strip().upper()
    if not s or len(s) > 24:
        return False
    # Reject obvious headers/labels
    blocked = {
        "DESCRIPTION",
        "SLAB",
        "TOWER SLAB",
        "PODIUM SLAB",
        "CONCRETE",
        "SHUTTERING",
        "TOTAL",
    }
    if s in blocked:
        return False
    # Generic project-safe tag heuristic: compact token with at least one digit.
    if " " in s:
        return False
    if not any(ch.isdigit() for ch in s):
        return False
    return bool(re.fullmatch(r"[A-Z0-9_\-./]+", s))


def _parse_row(wbf, wbv, r: int) -> WorkbookSlabRow | None:
    desc = wbf.cell(r, 4).value
    if not isinstance(desc, str) or not _looks_like_tag(desc):
        return None
    nos_raw = wbv.cell(r, 5).value
    try:
        nos = float(nos_raw if nos_raw is not None else 1)
    except (TypeError, ValueError):
        return None
    try:
        length_or_area = float(wbv.cell(r, 6).value or 0)
    except (TypeError, ValueError):
        return None
    f_conc = wbf.cell(r, 9).value or ""
    formula_type = "RECT" if "*G" in str(f_conc) else "AREA"
    g_val = wbv.cell(r, 7).value
    breadth = float(g_val) if g_val is not None else None
    return WorkbookSlabRow(
        tag=desc.strip(),
        sno=wbv.cell(r, 3).value,
        nos=nos,
        length_or_area=length_or_area,
        breadth_or_perimeter=breadth,
        thickness_m=float(wbv.cell(r, 8).value or 0.2),
        formula_type=formula_type,
        concrete_qty=float(wbv.cell(r, 9).value or 0),
        shuttering_qty=float(wbv.cell(r, 10).value or 0),
        sheet_row=r,
    )


def _infer_block_type_from_label(label: str) -> str:
    label_u = label.upper()
    if "PODIUM" in label_u:
        return "podium"
    if "TOWER" in label_u:
        return "tower"
    return "other"


def _make_section_id(floor_name: str, block_type: str, label: str) -> str:
    floor = (floor_name or "").upper()
    label_u = label.upper()
    if block_type == "other":
        block_type = _infer_block_type_from_label(label)

    if "BASEMENT 02" in floor or "BASEMENT 02" in label_u:
        prefix = "b2"
    elif "BASEMENT 01" in floor or "BASEMENT 01" in label_u or "BASEMENT- 01" in label_u:
        prefix = "b1"
    elif "BASEMENT 03" in floor or "BASEMENT 03" in label_u:
        prefix = "b3"
    elif "GROUND" in floor or "GROUND" in label_u:
        prefix = "ground"
    elif "STILT" in label_u:
        m = re.search(r"(\d+)", label_u)
        prefix = f"stilt_{m.group(1)}" if m else "stilt"
    elif "TYPICAL" in label_u:
        prefix = "typical"
    elif "TERRACE" in label_u:
        prefix = "terrace"
    elif "PODIUM FLOOR" in label_u:
        prefix = "podium_floor"
    else:
        prefix = re.sub(r"[^a-z0-9]+", "_", label.lower())[:20].strip("_") or "section"

    if block_type in ("tower", "podium"):
        return f"{prefix}_{block_type}"
    return prefix


def _section_context(wbf, marker_row: int) -> tuple[int, str, str, str | None]:
    """Return header_row, floor_name, block_type, block_code."""
    floor_name = ""
    block_type = "other"
    header_row = marker_row
    block_code = None

    for up in range(marker_row, max(1, marker_row - 25), -1):
        a = wbf.cell(up, 1).value
        if not isinstance(a, str):
            continue
        au = a.strip().upper()
        if au == "TOWER SLAB":
            block_type = "tower"
            header_row = up
        elif au == "PODIUM SLAB":
            block_type = "podium"
            header_row = up
        elif au.startswith(("BASEMENT", "GROUND", "STILT")) and "SLAB" not in au:
            floor_name = a.strip()
        bc = wbf.cell(up, 2).value
        if bc and block_code is None and str(bc).strip() not in ("", "Floor"):
            block_code = str(bc).strip()

    for up in range(marker_row, max(1, marker_row - 8), -1):
        bc = wbf.cell(up, 2).value
        if bc and str(bc).strip() not in ("", "Floor"):
            block_code = str(bc).strip()
            break

    return header_row, floor_name, block_type, block_code


def _section_end_row(wbf, marker_row: int, next_marker_row: int | None, max_row: int) -> int:
    end_row = (next_marker_row - 1) if next_marker_row else max_row
    for rr in range(marker_row, min(max_row, marker_row + 120)):
        a = wbf.cell(rr, 1).value
        if not isinstance(a, str):
            continue
        au = a.strip().upper()
        if au in ("TOTAL", "DESCRIPTION"):
            end_row = min(end_row, rr - 1)
            break
        if rr > marker_row + 3 and au in ("TOWER SLAB", "PODIUM SLAB"):
            end_row = min(end_row, rr - 1)
            break
        if rr > marker_row + 3 and au.startswith(("BASEMENT", "GROUND", "STILT")):
            end_row = min(end_row, rr - 1)
            break
    return end_row


def load_all_sections(xlsx_path: Path) -> list[SlabSectionBlock]:
    wbf = load_workbook(xlsx_path, data_only=False)["Slabs"]
    wbv = load_workbook(xlsx_path, data_only=True)["Slabs"]
    max_row = wbf.max_row

    markers: list[tuple[int, str]] = []
    for r in range(1, max_row + 1):
        k = wbf.cell(r, 11).value
        if k and "Quantity" in str(k):
            markers.append((r, str(k).strip()))

    sections: list[SlabSectionBlock] = []
    seen_ids: dict[str, int] = {}

    for i, (marker_row, label) in enumerate(markers):
        header_row, floor_name, block_type, block_code = _section_context(wbf, marker_row)
        if block_type == "other":
            block_type = _infer_block_type_from_label(label)

        next_marker = markers[i + 1][0] if i + 1 < len(markers) else None
        end_row = _section_end_row(wbf, marker_row, next_marker, max_row)

        rows: list[WorkbookSlabRow] = []
        for rr in range(header_row + 1, end_row + 1):
            row = _parse_row(wbf, wbv, rr)
            if not row:
                continue
            if block_code:
                cell_b = wbv.cell(rr, 2).value
                if cell_b is not None and str(cell_b).strip() != block_code:
                    continue
            rows.append(row)
            if block_code is None and wbv.cell(rr, 2).value:
                block_code = str(wbv.cell(rr, 2).value).strip()

        if not rows:
            continue

        section_id = _make_section_id(floor_name, block_type, label)
        if section_id in seen_ids:
            seen_ids[section_id] += 1
            section_id = f"{section_id}_{seen_ids[section_id]}"
        else:
            seen_ids[section_id] = 0

        sections.append(
            SlabSectionBlock(
                section_id=section_id,
                label=label,
                floor_name=floor_name,
                block_type=block_type,
                block_code=block_code,
                rows=rows,
            )
        )

    return sections


def load_b2_tower_rows(xlsx_path: Path) -> list[WorkbookSlabRow]:
    sec = load_section_by_label(xlsx_path, "Basement 02 Tower")
    return sec.rows if sec else _load_rows_range(xlsx_path, 32, 68)


def load_section(xlsx_path: Path, section_id: str) -> SlabSectionBlock | None:
    for sec in load_all_sections(xlsx_path):
        if sec.section_id == section_id:
            return sec
    return None


def load_section_by_label(xlsx_path: Path, label_substring: str) -> SlabSectionBlock | None:
    needle = label_substring.lower()
    for sec in load_all_sections(xlsx_path):
        if needle in sec.label.lower():
            return sec
    return None


def _load_rows_range(xlsx_path: Path, start: int, end: int) -> list[WorkbookSlabRow]:
    wbf = load_workbook(xlsx_path, data_only=False)["Slabs"]
    wbv = load_workbook(xlsx_path, data_only=True)["Slabs"]
    rows: list[WorkbookSlabRow] = []
    for r in range(start, end + 1):
        if wbf.cell(r, 2).value != "B2":
            continue
        row = _parse_row(wbf, wbv, r)
        if row:
            rows.append(row)
    return rows
