"""Preserve Excel template structure; remove broken external links via ZIP surgery."""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from openpyxl.utils import get_column_letter

_EXT_F_IN_XML = re.compile(r"<f(?:\s[^>]*)?>[^<]*\[[0-9]+\][^<]*</f>")
_SHARED_F_SLAVE = re.compile(r'<f\b[^>]*\bt="shared"[^>]*/>')
_SHARED_F_MASTER = re.compile(r'<f\b[^>]*\bt="shared"[^>]*>[\s\S]*?</f>')


def _read_zip(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path, "r") as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _write_zip(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)


def _strip_external_formulas_xml(data: bytes) -> bytes:
    text = data.decode("utf-8")
    text = _EXT_F_IN_XML.sub("", text)
    text = _remove_shared_formula_tags(text)
    return text.encode("utf-8")


def _remove_shared_formula_tags(xml: str) -> str:
    """Drop shared-formula records; cached <v> on each cell is kept.

    Removing external or scalar formulas from a shared-formula anchor leaves
  hundreds of orphan ``<f t="shared" si="N"/>`` slaves — Excel repair error.
    """
    xml = _SHARED_F_SLAVE.sub("", xml)
    xml = _SHARED_F_MASTER.sub("", xml)
    return xml


def _sanitize_workbook_xml(data: bytes) -> bytes:
    text = data.decode("utf-8")
    text = re.sub(
        r"<externalReferences[^>]*>.*?</externalReferences>",
        "",
        text,
        flags=re.DOTALL,
    )
    # Hundreds of defined names point at other workbooks ([2]Rate analysis, etc.)
    text = re.sub(
        r"<definedNames[^>]*>.*?</definedNames>",
        "",
        text,
        flags=re.DOTALL,
    )
    return text.encode("utf-8")


def _sanitize_content_types(data: bytes) -> bytes:
    text = data.decode("utf-8")
    text = re.sub(
        r'<Override\s+PartName="/xl/externalLinks/[^"]+"\s+ContentType="[^"]+"\s*/>',
        "",
        text,
    )
    text = re.sub(
        r'<Override\s+PartName="/xl/calcChain\.xml"\s+ContentType="[^"]+"\s*/>',
        "",
        text,
    )
    return text.encode("utf-8")


def _sanitize_workbook_rels(data: bytes) -> bytes:
    text = data.decode("utf-8")
    text = re.sub(
        r'<Relationship\s+[^>]*officeDocument/2006/relationships/externalLink"[^>]*/>',
        "",
        text,
    )
    text = re.sub(
        r'<Relationship\s+[^>]*officeDocument/2006/relationships/calcChain"[^>]*/>',
        "",
        text,
    )
    return text.encode("utf-8")


def remove_external_links_zip(path: Path) -> None:
    """Remove external link parts; keep original XML bytes (regex only, no ET reserialize)."""
    files = _read_zip(path)

    drop_prefixes = ("xl/externalLinks/",)
    drop_exact = {"xl/calcChain.xml"}
    files = {
        name: data
        for name, data in files.items()
        if not any(name.startswith(p) for p in drop_prefixes) and name not in drop_exact
    }

    if "[Content_Types].xml" in files:
        files["[Content_Types].xml"] = _sanitize_content_types(files["[Content_Types].xml"])
    if "xl/_rels/workbook.xml.rels" in files:
        files["xl/_rels/workbook.xml.rels"] = _sanitize_workbook_rels(
            files["xl/_rels/workbook.xml.rels"]
        )
    if "xl/workbook.xml" in files:
        files["xl/workbook.xml"] = _sanitize_workbook_xml(files["xl/workbook.xml"])

    for name in list(files):
        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
            files[name] = _strip_external_formulas_xml(files[name])

    _write_zip(path, files)


def copy_workbook_preserve_template(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    remove_external_links_zip(dst)
    return dst


def strip_external_links(src: Path, dst: Path | None = None) -> Path:
    dst = dst or src
    if src.resolve() != dst.resolve():
        return copy_workbook_preserve_template(src, dst)
    tmp = dst.with_name(dst.stem + ".__tmp__.xlsx")
    shutil.copy2(src, tmp)
    remove_external_links_zip(tmp)
    shutil.move(str(tmp), str(dst))
    return dst


def _resolve_sheet_path(files: dict[str, bytes], sheet_name: str) -> str | None:
    wb_text = files["xl/workbook.xml"].decode("utf-8")
    m = re.search(rf'<sheet[^>]*name="{re.escape(sheet_name)}"[^>]*r:id="([^"]+)"', wb_text)
    if not m:
        m = re.search(
            r'name="' + re.escape(sheet_name) + r'"[^>]*\}id="([^"]+)"',
            wb_text,
        )
    if not m:
        return None
    rid = m.group(1)
    rels_text = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    m2 = re.search(rf'Id="{re.escape(rid)}"[^>]*Target="([^"]+)"', rels_text)
    if not m2:
        return None
    target = m2.group(1).lstrip("/")
    if target.startswith("xl/"):
        return target
    return "xl/" + target


def _set_cell_value(xml: str, coord: str, value: object) -> str:
    if value is None:
        return xml
    if isinstance(value, bool):
        v_text = "1" if value else "0"
    elif isinstance(value, (int, float)):
        v_text = repr(float(value))
    else:
        v_text = (
            str(value)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    cell_pattern = re.compile(
        rf'(<c r="{re.escape(coord)}"[^>]*>)(.*?)(</c>)',
        re.DOTALL,
    )
    match = cell_pattern.search(xml)
    if match:
        inner = re.sub(r"<f[^>]*>.*?</f>", "", match.group(2), flags=re.DOTALL)
        if v_text == "":
            new_inner = inner if inner.strip() and "<v>" not in inner else ""
        elif "<v>" in inner:
            new_inner = re.sub(r"<v>[^<]*</v>", f"<v>{v_text}</v>", inner)
        else:
            new_inner = (inner or "") + f"<v>{v_text}</v>"
        return xml[: match.start()] + match.group(1) + new_inner + match.group(3) + xml[match.end() :]

    row_num = int(re.search(r"\d+", coord).group())
    new_cell = f'<c r="{coord}"><v>{v_text}</v></c>'
    row_pattern = re.compile(rf'(<row r="{row_num}"[^>]*>)(.*?)(</row>)', re.DOTALL)
    row_match = row_pattern.search(xml)
    if row_match:
        body = row_match.group(2) + new_cell
        return (
            xml[: row_match.start()]
            + row_match.group(1)
            + body
            + row_match.group(3)
            + xml[row_match.end() :]
        )
    return xml


def patch_cells_in_sheet(
    xlsx_path: Path,
    sheet_name: str,
    cell_values: dict[str, object],
) -> None:
    if not cell_values:
        return
    files = _read_zip(xlsx_path)
    sheet_path = _resolve_sheet_path(files, sheet_name)
    if not sheet_path:
        raise KeyError(f"Sheet {sheet_name!r} not found in {xlsx_path}")
    xml = files[sheet_path].decode("utf-8")
    for coord, value in cell_values.items():
        xml = _set_cell_value(xml, coord, value)
    xml = _remove_shared_formula_tags(xml)
    files[sheet_path] = xml.encode("utf-8")
    _write_zip(xlsx_path, files)


def apply_row_updates_to_slabs(
    xlsx_path: Path,
    updates: list[tuple[int, dict[int, object]]],
) -> None:
    cell_values: dict[str, object] = {}
    for row, cols in updates:
        for col_idx, val in cols.items():
            cell_values[f"{get_column_letter(col_idx)}{row}"] = val
    patch_cells_in_sheet(xlsx_path, "Slabs", cell_values)
