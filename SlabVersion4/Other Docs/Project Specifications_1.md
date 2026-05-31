# Project Specifications_1 — AI Concrete Estimation (Slab)

## 1) Aim
Develop an AI-assisted estimation system that takes a **CAD DXF** slab framing plan as input and produces a **slab concrete + shuttering estimation Excel workbook** matching the structure of the existing Sobha Sewri slab working sheet.

## 2) Current Phase / Scope
**Phases 1–3 (Completed):** Basement 02 Tower — pattern learning, DXF viewport segmentation, tag→polygon binding, CAD measurement, workbook reconciliation.

**Phase 4 (Completed — production template path):**
- Multi-section pipeline across **25 floor blocks** (B1/B2, ground, stilt, typical, terrace, refuge, etc.)
- **Hybrid binding** (workbook-assisted dimension matching) as production default for accuracy
- Template fill: `output/SLAB_WS_Output_1.xlsx` — reference layout + CAD values in columns **F–J**
- Excel package sanitization (external links removed; shared-formula orphans fixed) — file opens in Excel **without repair errors**

**CAD-only mode** remains available (`--cad-only`) for experiments; on this DXF, tags are often **300–400 m** from slab polylines, so hybrid binding is recommended for production.

## 3) Inputs
| Input | Path | Role |
|--------|------|------|
| **DXF (CAD plan)** | `data reference/Slab/INIZIO ALL LVLS TYPICAL FLOOR FRAMING PLAN 10-04-2026 - Working for Slab.dxf` | Viewport titles, slab tags (`Sxx`), slab polyline geometry |
| **Reference workbook** | `data reference/Slab/Slab - Working Sheet.xlsx` | Sheet layout, section list, tags, formula type, thickness, header/summary blocks |

## 4) Outputs
| Output | Description |
|--------|-------------|
| **`output/SLAB_WS_Output_1.xlsx`** | **Primary deliverable** — copied from reference template; CAD quantities in F–J per slab row |
| `output/template_fill_summary.json` | Per-section bind/match/confidence stats for template run |
| `output/sections_index.json` | Section row ranges parsed from workbook |
| `output/{section}_Estimation_From_CAD.xlsx` | Per-section CAD export (when not using `--write-into-template`) |
| `output/all_sections_pipeline_summary.json` | Batch section summaries |
| `Project Specifications_1.md` / `.xlsx` | This specification (living doc) |
| `Work Progress Report.docx` / `.xlsx` | Phase log and session summary |

## 5) Data source rules (what comes from where)

### 5.1 From reference workbook only (not DXF)
Copied unchanged into `SLAB_WS_Output_1.xlsx`:
- **Project name** (e.g. `PROJECT - SOBHA SEWRI MUMBAI`, row 1)
- **Activity** (e.g. `ACTIVITY - SLABS`, row 2)
- **Slab thickness parameter row** (row 2, columns H–L: 0.15, 0.21, 0.20, …)
- **Summary tables** (rows 4–25: floor columns, tower/podium concrete & shuttering totals)
- Per-slab **Floor, Block, S.No, Description (tag), Nos** (columns A–E)
- Per-slab **thickness in column H** and **RECT vs AREA** formula type (read from reference row, used in CAD math)

### 5.2 From DXF (CAD)
- Floor **viewport** selection (title TEXT/MTEXT)
- **Slab tag** locations (`S1`, `S7`, …)
- **Slab boundary** geometry (closed polylines) → length, breadth, or area

### 5.3 Written by pipeline (columns F–J)
For each slab data row, the tool updates:
- **F** — Length / Area (CAD)
- **G** — Breadth / Perimeter (CAD, RECT rows)
- **H** — Thickness (from reference row for that slab)
- **I** — Concrete qty (computed: RECT `L×B×T` or AREA `Area×T`)
- **J** — Shuttering qty (computed: RECT `L×B` or AREA `Area`)

## 6) Estimation pattern (Basement 02 Tower reference)
From `Slab - Working Sheet.xlsx` (sheet `Slabs`), Basement 02 Tower = **37 slab items**.

### 6.1 Thickness rules
- **Typical slab thickness**: `0.200 m` (row 2 / column H on slab rows)
- **Thickened slab thickness**: `0.275 m` where marked in reference sheet
- Header row 2 thickness values (0.15, 0.21, 0.20, 0.25, …) are **workbook constants**, not parsed from DXF today

### 6.2 Formula types
- **RECT:** Concrete `Nos × L × B × T`; Shuttering `Nos × L × B`
- **AREA:** Concrete `Nos × Area × T`; Shuttering `Nos × Area`

**B2 Tower observed:** RECT `29`, AREA `8`

## 7) Approach / Steps (DXF → Excel)
1. **Parse workbook** — discover sections (col K “Quantity” markers), slab tags, row numbers, formula type, thickness
2. **Copy template** — `Slab - Working Sheet.xlsx` → output; strip external workbook links; fix shared-formula XML
3. **Parse DXF** — `ezdxf` for TEXT/MTEXT tags and CHANGES-layer (etc.) closed polylines
4. **Segment viewport** — match section title patterns; pick title instance with most S-tags
5. **Bind tags** — hybrid: nearest polygon + dimension fit vs workbook; CAD-only: geometry only
6. **Measure & compute** — mm→m; apply RECT/AREA + thickness from workbook row
7. **Patch cells** — ZIP-level update of columns F–J only on `Slabs` sheet

## 8) AI reporting requirement
Generated summaries include:
- **AI agent:** Cursor Coding Agent
- **AI model:** Codex 5.3
- **Confidence %** per section (reconciliation vs reference row tolerances: 5% or 0.15 m)

## 9) Current results snapshot (template run, hybrid, 2026-05-27)
| Section | Slabs | Avg confidence |
|---------|-------|----------------|
| b2_tower | 37 | 95.5% |
| b2_podium | 37 | 94.1% |
| typical / typical_1 | 69 each | 88.2% |
| All 25 sections | ~1,200+ rows | 78–95% (floor-dependent) |

Full detail: `output/template_fill_summary.json`

## 10) Commands

**Production template (recommended):**
```bash
cd sobha-concrete-estimation
set PYTHONPATH=src
python src/run_b2_slab_estimation.py --all-sections --hybrid --write-into-template --output output/SLAB_WS_Output_1.xlsx
```

**Refresh project docs only (no CAD re-run):**
```bash
python src/update_project_tracking.py --docs-only
```

**Full refresh (docs + optional B2 baseline + CAD):**
```bash
python src/update_project_tracking.py
```

## 11) Auto-updated on
2026-05-27 16:04:55
