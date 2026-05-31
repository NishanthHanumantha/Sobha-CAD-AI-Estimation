# Estimation Core Code — Important Files

This document lists the **important code files** used for full slab estimation in this project, grouped by role.

---

## Must-know (estimation pipeline)

| File | Why it matters |
|------|----------------|
| **`src/run_b2_slab_estimation.py`** | Main entry — you run this. Chooses sections, hybrid/CAD-only, template output. |
| **`src/slab_dxf/pipeline.py`** | **Orchestrator** — ties everything together: workbook → DXF → measure → write Excel. |
| **`src/slab_dxf/workbook.py`** | Reads reference Excel: sections, slab tags, thickness, RECT/AREA type, row numbers. |
| **`src/slab_dxf/viewport.py`** | Picks the correct **floor plan** in the DXF (title text + bounding box). |
| **`src/slab_dxf/binder.py`** | Matches each **S-tag** to a **slab polyline** (core matching logic). |
| **`src/slab_dxf/measure.py`** | Computes length/breadth/area → **concrete & shuttering** quantities. |
| **`src/slab_dxf/xlsx_clean.py`** | Copies template, fixes Excel issues, **writes columns F–J** only. |

These seven files are the heart of full slab estimation.

---

## Supporting (logic & config)

| File | Why it matters |
|------|----------------|
| **`src/slab_dxf/geometry.py`** | Polygon area, length/breadth, mm→m conversions — used by binder & measure. |
| **`src/slab_dxf/reconcile.py`** | Compares CAD vs reference; builds **confidence %**. |
| **`src/slab_dxf/sections.py`** | Per-floor **DXF title patterns** (B2, stilt, typical, terrace, etc.). |

---

## Docs / maintenance (not part of estimation run)

| File | Why it matters |
|------|----------------|
| **`src/update_project_tracking.py`** | Refreshes `Project Specifications_1` and `Work Progress Report`. |
| **`src/work_progress_docx.py`** | Builds the `.docx` progress report. |
| **`src/audit_xlsx.py`** | Debug/audit tool for Excel package issues. |
| **`src/audit_shared_formulas.py`** | Debug/audit tool for shared-formula XML in worksheets. |

---

## Dependency file

| File | Why it matters |
|------|----------------|
| **`requirements.txt`** | Python libraries: `ezdxf`, `openpyxl`, `python-docx`. |

---

## Execution flow (one line)

```text
run_b2_slab_estimation.py
  → pipeline.py
      → workbook.py + viewport.py + binder.py
      → measure.py + reconcile.py
      → xlsx_clean.py
```

---

## Production command

```bash
set PYTHONPATH=src
python src/run_b2_slab_estimation.py --all-sections --hybrid --write-into-template
```

**Main output:** `output/SLAB_WS_Output_1.xlsx`  
**Stats:** `output/template_fill_summary.json`

---

## Required inputs (not code)

| Path | Role |
|------|------|
| `data reference/Slab/Slab - Working Sheet.xlsx` | Template layout, sections, tags, thickness, formula rules |
| `data reference/Slab/INIZIO ALL LVLS TYPICAL FLOOR FRAMING PLAN 10-04-2026 - Working for Slab.dxf` | CAD geometry and slab tags |

---

## Related documentation

- **`Code Explanation.md`** — End-to-end flow, libraries, and where AI is (and is not) used.
- **`Project Specifications_1.md`** — Project scope, data sources, and commands.

---

*Last updated: 2026-05-27*
