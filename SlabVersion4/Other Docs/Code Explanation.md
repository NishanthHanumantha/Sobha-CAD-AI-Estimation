# Code Explanation — Slab Full Estimation (Brief)

This document explains how the **Slab CAD → Excel** pipeline works: what each part does, which **Python libraries** are used, and where **AI** fits in.

---

## 1. What “full estimation” means here

The tool does **not** rebuild the whole Excel sheet from scratch. It:

1. **Copies** the reference workbook layout (`Slab - Working Sheet.xlsx`).
2. **Reads** which floor sections and slab tags exist (from that workbook).
3. **Measures** each slab from the **DXF** drawing (length, breadth, or area).
4. **Computes** concrete and shuttering using the same **RECT / AREA** rules as the reference sheet.
5. **Writes** results into columns **F–J** of `output/SLAB_WS_Output_1.xlsx`.

**Header / summary area** (project name, activity, thickness row, tower/podium totals in rows 1–25) stays from the **reference workbook**, not from DXF.

---

## 2. End-to-end flow (current production command)

```bash
$env:GEMINI_API_KEY="your_key"
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py --auto-map-llm --gemini-model gemini-2.5-flash --hybrid --write-into-template --output output/SLAB2_WS_Output2.xlsx
```

```text
Reference Excel                    DXF file
      │                                │
      ▼                                ▼
 workbook.py                    ezdxf (read file)
 (sections, tags,               viewport.py
  thickness, formula)            (pick floor plan area)
      │                                │
      └──────────┬─────────────────────┐
                 ▼                     ▼
            llm_mapper.py         sections.py fallback
     (Gemini maps section IDs      (static token patterns)
      + viewport tokens)
                 │
      └──────────┬─────────────────────┘
                 ▼
            binder.py
      (match S-tag → slab polygon)
                 ▼
            measure.py
      (L/B or area → qty)
                 ▼
           reconcile.py
      (compare vs reference; confidence %)
                 ▼
           xlsx_clean.py
      (copy template, patch F–J cells)
                 ▼
    output/SLAB2_WS_Output2.xlsx
```

---

## 3. Important files (what each does)

| File | Role |
|------|------|
| `src/run_b2_slab_estimation.py` | **CLI entry** — chooses sections, hybrid vs CAD-only, template output path |
| `src/slab_dxf/workbook.py` | Parses reference Excel: section blocks, slab rows (S1, S2…), thickness, RECT/AREA type |
| `src/slab_dxf/viewport.py` | Finds the correct **floor plan** in the DXF (title text like “BASEMENT 02 FRAMING”) |
| `src/slab_dxf/binder.py` | Links each **S-tag** to a **closed polyline** (slab outline) |
| `src/slab_dxf/geometry.py` | Math: polygon area, bbox length/breadth, mm → m |
| `src/slab_dxf/measure.py` | Applies **RECT** or **AREA** formula + thickness → concrete & shuttering |
| `src/slab_dxf/reconcile.py` | Checks CAD vs reference row; builds **confidence %** |
| `src/slab_dxf/sections.py` | Per-floor **title patterns** (B2, stilt, typical, terrace, etc.) |
| `src/slab_dxf/xlsx_clean.py` | Copies template, removes broken Excel links, **patches F–J** without breaking the file |
| `src/slab_dxf/pipeline.py` | **Orchestrator** — loops all sections and calls the steps above |
| `src/update_project_tracking.py` | Refreshes specs & progress docs (separate from estimation run) |

---

## 4. Step-by-step logic (important only)

### A. Workbook parsing (`workbook.py` + **openpyxl**)

- Opens `Slab - Working Sheet.xlsx`.
- Finds sections using **“Quantity”** markers in column K.
- For each section, reads rows with tags `S1`, `S7`, etc.
- Detects formula type from column I: if formula uses `*G` → **RECT**, else **AREA**.
- Reads **thickness** from column H (default 0.2 m).

**Why openpyxl:** Standard way to read Excel structure and cell values in Python.

### B. DXF read & floor isolation (`viewport.py` + **ezdxf**)

- One DXF contains **many floors**; same S-tags repeat.
- Searches **TEXT/MTEXT** for titles (e.g. “SEWRI”, “BASEMENT 02”, “FRAMING”).
- Picks the title instance with the **most S-tags nearby** (avoids empty/wrong plan copy).
- Defines a **bounding box** around that plan — only entities inside are used.

**Why ezdxf:** Reads AutoCAD DXF entities (text, polylines) reliably without AutoCAD installed.

### C. Tag → slab binding (`binder.py` + **ezdxf** + **geometry**)

- Collects **S-tags** (TEXT/MTEXT) and **closed LWPOLYLINE** on layers like `CHANGES`, `AREAS`.
- For each tag, finds the best matching polygon:
  - **Hybrid mode (`--hybrid`):** score = distance + fit to reference L/B dimensions (more accurate on this project).
  - **CAD-only:** geometry only (tags are often **300+ m** from polylines on this DXF, so match rate is lower).

**Why not AI here:** Matching is rule-based geometry + numeric scoring — faster, repeatable, and auditable.

### D. Measurement & quantities (`measure.py` + **geometry**)

- **RECT:** length × breadth × thickness → concrete; length × breadth → shuttering.
- **AREA:** polygon area × thickness → concrete; area → shuttering.
- Thickness comes from the **reference row**, not from DXF text (today).

Uses standard **math** (shoelace formula for area, bounding box for L/B).

### E. Reconciliation (`reconcile.py`)

- Compares CAD F–J against reference values (tolerance: **5%** or **0.15 m**).
- Produces **confidence %** per row and section averages in JSON summary.

### F. Write Excel (`xlsx_clean.py` + **stdlib**: `zipfile`, `re`, `shutil`)

- Copies reference `.xlsx` as a ZIP package.
- Removes **external workbook links** and broken **shared formulas** (fixes Excel repair errors).
- Patches only **F–J** cell values in `sheet1.xml` — keeps formatting and headers intact.

**Why ZIP surgery instead of openpyxl save:** Full openpyxl save was stripping styles and breaking the template; ZIP patch preserves the original sheet structure.

---

## 5. Python libraries — where and why

| Library | Used in | Purpose |
|---------|---------|---------|
| **ezdxf** | `viewport.py`, `binder.py`, `pipeline.py` | Read DXF: TEXT/MTEXT tags, LWPOLYLINE slab outlines |
| **openpyxl** | `workbook.py`, legacy exports in `pipeline.py` | Read reference workbook; some standalone export sheets |
| **python-docx** | `work_progress_docx.py` only | Generate `Work Progress Report.docx` — **not** used in estimation math |
| **zipfile / re / shutil / json / math** (stdlib) | `xlsx_clean.py`, `pipeline.py`, etc. | Excel ZIP editing, text parsing, file copy, summaries |

**Dependencies:** see `requirements.txt` — `openpyxl`, `ezdxf`, `python-docx`.

---

## 6. Where AI is used (current state)

### At runtime (when using `--auto-map-llm`)

There **is a live LLM call** via Gemini in `llm_mapper.py`:

- Reads title-like text from DXF (`TEXT`/`MTEXT`)
- Maps workbook section IDs to relevant floor titles
- Produces temporary viewport token overrides for this drawing
- Writes mapping audit JSON to `output/llm_mapping_audit.json`

After mapping, geometry extraction and quantity math remain deterministic Python.

### What “AI” means in this project

| Meaning | Explanation |
|---------|-------------|
| **Development** | The codebase was built with **Cursor + Codex** (AI-assisted coding in the IDE). |
| **Metadata in outputs** | `pipeline.py` stamps `AI Agent: Cursor Coding Agent` and `AI Model: Codex 5.3` in JSON/Excel summaries for **traceability** (who/what helped build the tool). |
| **Runtime LLM mapping (optional)** | `--auto-map-llm` uses Gemini to adapt section-title mapping for new drawings without manually editing `sections.py`. |

### What AI still does **not** do

- Does not compute geometry directly
- Does not replace quantity formulas
- Does not overwrite workbook structure logic

---

## 7. Hybrid vs CAD-only (one line each)

| Mode | Flag | Behavior |
|------|------|----------|
| **Hybrid** (production) | `--hybrid` | Uses reference L/B to pick the correct polygon when tags are far from geometry |
| **CAD-only** | default without `--hybrid` | Pure geometry binding; lower accuracy on this Sewri DXF |

---

## 8. Data source cheat sheet

| Excel area | Source |
|------------|--------|
| Rows 1–2: Project, Activity, thickness parameters | Reference workbook |
| Rows 4–25: Summary tables | Reference workbook |
| Columns A–E: Floor, Block, S.No, Tag, Nos | Reference workbook |
| Columns F–J: Length, Breadth, Thickness, Concrete, Shuttering | **DXF geometry + workbook rules** (pipeline output) |

---

## 9. Quick reference — run & outputs

```bash
# Current recommended (new drawing + auto map)
python src/run_b2_slab_estimation.py --auto-map-llm --gemini-model gemini-2.5-flash --hybrid --write-into-template --output output/SLAB2_WS_Output2.xlsx

# Manual section mode (no LLM)
python src/run_b2_slab_estimation.py --sections ground_tower ground_podium terrace --hybrid --write-into-template --output output/SLAB2_WS_Output2.xlsx

# List sections in workbook
python src/run_b2_slab_estimation.py --list-sections
```

**Main output:** `output/SLAB2_WS_Output2.xlsx`  
**Stats:** `output/template_fill_summary.json`  
**LLM audit:** `output/llm_mapping_audit.json`

---

*Last updated: 2026-05-28*
