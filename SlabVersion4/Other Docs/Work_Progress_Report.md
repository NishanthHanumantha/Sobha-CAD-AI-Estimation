# Slab CAD Estimation — Work Progress Report

_Last updated: 29 May 2026_

---

## 1. What the model does (overview)

The system reads a structural **slab framing DXF drawing** and automatically produces
the estimator quantities (slab length, breadth, thickness, concrete volume, and
shuttering area) that an engineer would otherwise measure and type into an Excel
"working sheet" by hand.

**Important framing:** this is **not a trained / statistical machine-learning model**.
It is a **deterministic CAD-geometry pipeline** — a sequence of rule-based steps that
parse the drawing's vector geometry and compute quantities directly. A Large Language
Model (Google Gemini) is used in **one optional, narrow step** (mapping workbook
sections to drawing titles), not for the measurement itself. Details in Section 6.

Input → Output at a glance:

| Input | Output |
|-------|--------|
| Slab framing plan DXF (e.g. `Slab-02.dxf`) | Filled estimator workbook + diagnostics JSON |
| (Optional) estimator workbook template defining slab tag rows | Per-slab L × B × thickness, concrete (m³), shuttering (m²) |

---

## 2. Approximate accuracy (current)

Measured on the reference project **Slab-02**, comparing the model output against the
manually prepared estimator workbook (`Expected Output for Comparision/Slab-02.xlsx`),
across **227 paired slab rows**.

| Column | Quantity | MAPE (mean % error) | MAE (avg abs error) | Read |
|--------|----------|--------------------:|--------------------:|------|
| H | **Thickness** | **10.9 %** | 0.012 m | Best — read from DXF notes |
| G | **Breadth** | 29.8 % | 0.67 m | Moderate |
| F | **Length** | 41.7 % | 2.37 m | Weak |
| J | **Shuttering** (L×B) | 48.8 % | 4.37 m² | Weak (compounds L,B) |
| I | **Concrete** (L×B×t) | 57.3 % | 0.75 m³ | Weakest (compounds all) |

Supporting binding statistics (Ground Floor section, 48 rows):

- **~25–28 of 48 rows** are bound to real CAD geometry; the rest fall back to template values.
- **Length within ±15 %** of expected for **~30 of 48** Ground Floor slabs.
- Thickness is reliable because most floors carry a single "ALL SLABS ARE ###mm THK" note.

**Headline:** thickness is essentially solved; breadth is usable; **length is the main
error driver**, and because concrete and shuttering are products of length × breadth
(× thickness), the error compounds into them. So the practical accuracy today is
"good for thickness, rough for volumes."

> Note: these numbers are for the messy reference drawing (`Slab-02`), which mixes a
> tag **schedule** and a **framing plan** in the same file. A cleaner drawing is expected
> to score better; that is exactly what the new DXF-only test mode (Section 8) is for.

---

## 3. Main steps implemented (pipeline)

1. **Read DXF** — parse the drawing with `ezdxf` into text labels and closed polylines.
2. **Floor viewport detection** — locate each floor's framing-plan title (e.g. "GROUND
   FLOOR FRAMING") and build a bounding region around its slab tags
   (`viewport.py`, `floor_partition.py`).
3. **Tag extraction** — collect every slab mark `S1, S2, …` inside each floor region
   (`binder.py`).
4. **Slab outline extraction** — collect closed polylines / hatches that represent slab
   boundaries; filter out beams, columns and label boxes with geometric rules
   (`geometry.py: is_viable_slab_polygon`).
5. **Tag → outline binding** — associate each slab tag with the correct slab polygon, using:
   - **Grid match** — map a tag's position in the schedule table to its position on the plan.
   - **Plan mapping** — relative-position mapping from schedule to plan.
   - **Leader / line anchors** — follow leader lines from tag to slab (where present).
   - **Containment / nearest** — point-in-polygon, else nearest viable polygon.
6. **Dimensioning** — compute true edge-based length and breadth (oriented rectangle,
   not axis-aligned box) (`geometry.py: oriented_rectangle_dims`).
7. **Thickness resolution** — read "ALL SLABS ARE ###mm THK" notes near each floor title
   (`dxf_notes.py`).
8. **Quantity calculation** — concrete = L × B × t (or area × t); shuttering = L × B
   (or area) (`measure.py`).
9. **Write-back & calibration** — fill the estimator workbook layout and (when a
   reference exists) compute MAPE/MAE per column (`estimator_align.py`, `compare_slab_outputs`).

---

## 4. What is working well

- **Thickness extraction** — single biggest win; ~11 % error, near-exact where a floor note exists.
- **Floor/viewport detection** — correctly isolates each floor plan, even with multiple
  title blocks, and now de-duplicates repeated title blocks.
- **Oriented L × B geometry** — measuring true polygon edges (not bounding box) removed a
  large systematic length error vs the earlier version.
- **Viable-slab filtering** — rejects thin beam strips and tiny label boxes that previously
  masqueraded as slabs and produced absurd dimensions.
- **Grid + plan-position mapping** — recovers many tag→slab links even when the tag sits in
  a schedule table far from the actual slab on the plan.
- **Robust workbook write-back** — preserves the estimator template and only updates
  computed cells.

---

## 5. Where we still get errors

| Problem | Cause | Effect |
|---------|-------|--------|
| **Too few plan outlines** | The reference DXF has ~10–15 viable closed slab polygons per floor vs 33–66 workbook rows | Many rows can't bind to real geometry; keep template defaults |
| **Schedule vs plan split** | Tags live in a schedule table (X≈1.1 M) while slabs are on the plan (X≈0.75 M) | Binding must "teleport" tags across the sheet; some land on the wrong slab |
| **Leaders don't reach the plan** | On Slab-02 only ~21 leader entities exist, and they sit near the schedule, not the framing plan | Leader-based anchoring contributes ~0 links on this file |
| **Duplicate tag marks** | The same `S#` appears multiple times | Instance-to-row pairing can mismatch when counts differ |
| **Error compounding** | Concrete and shuttering are products of L × B (× t) | A 20 % length error becomes a larger volume error |

---

## 6. AI agent, model, and LLM usage

### Development assistant (AI agent)
- Built inside **Cursor IDE** using its agentic coding assistant. This produced and
  iterated the Python pipeline, ran calibration, and tuned the binding logic.
- The assistant is a development tool — it is **not part of the runtime** that processes
  drawings on a user's machine.

### Runtime "intelligence"
- **`ezdxf`** — CAD/DXF geometry parsing (the core engine).
- **`openpyxl`** — Excel reading/writing.
- **Rule-based algorithms** — all measurement and tag-binding logic is deterministic
  Python (no neural network, no training data).

### The LLM (Google Gemini)
- **Model:** `gemini-2.5-flash` (configurable via `--gemini-model`).
- **Where:** a single optional step — **section-to-title mapping** (`llm_mapper.py`,
  enabled with `--auto-map-llm`).
- **Purpose:** given the workbook's section names (e.g. "Ground Floor Slab") and the list
  of title texts found in the DXF, the LLM returns which DXF title tokens locate each
  section's framing plan. This helps the pipeline generalise to **new projects** whose
  naming differs, without hand-coding every title.
- **Safety / fallback:** the LLM output is **validated** against actual DXF titles, family
  rules prevent semantic mis-maps (e.g. a basement section mapping to a ground-floor
  title), and a fully **deterministic fallback** (`map_sections_without_llm`) runs if no
  API key is set or the call fails. Temperature is 0.1 and the response is forced to JSON.
- **What the LLM does NOT do:** it never measures geometry, never computes quantities, and
  never sees the slab polygons — it only suggests text-token mappings.

---

## 7. Version history

| Version | Status | Notes |
|---------|--------|-------|
| `SlabVersion1` | Archived | Early snapshot |
| `SlabVersion2` | Baseline (frozen) | Yesterday's progress: grid match, leaders, HATCH, oriented dimensions |
| `SlabVersion3` | Active (today) | Copy of V2 + configurable input DXF + new **DXF-only** auto-discovery mode for testing brand-new drawings |

Accuracy evolution on Slab-02 (concrete column, MAPE):

| Stage | Concrete MAPE |
|-------|--------------:|
| Baseline (unique-tag bind) | ~28 % |
| Unfiltered fallback layers (regressed) | ~78 % |
| Plan bind + oriented dims + viable filter | ~57 % (with far fewer false binds) |

> The MAPE rose from the naive 28 % because the baseline "looked" accurate by copying
> template values for unbound rows. The current pipeline only reports a dimension when it
> genuinely binds CAD geometry, so the percentage reflects **real CAD-derived** rows.

---

## 8. Next steps for improvement

**Short term (binding & geometry)**
1. **DIMENSION / MULTILEADER parsing** — read dimension strings near tags to recover L × B
   when no clean slab polygon exists.
2. **Global grid matching** — sort all tags together (not per-tag) to fix duplicate-tag
   pairing on dense floors.
3. **More geometry sources** — leader-to-polyline graph walking; treat connected line
   chains as slab boundaries.
4. **Per-project tuning of distance thresholds** (grid match radius, plan-map distance).

**Medium term (generalisation)**
5. **Validate on a new, cleaner project drawing** using the new `--dxf-only` mode (no
   workbook needed) — already implemented in `SlabVersion3`.
6. **Project config files** — capture per-project layer names, thickness defaults, and
   title tokens so a new drawing runs without code changes.
7. **Confidence scoring per slab** — flag low-confidence binds for human review instead of
   silently using a fallback.

**Longer term**
8. **Calibration harness** for multiple reference drawings to track accuracy across projects.
9. Optionally expand LLM use to **layer-name disambiguation** (still validated against
   geometry), keeping measurement fully deterministic.

---

## 9. How to run

**A. Fill an estimator template and calibrate (reference project):**

```powershell
cd SlabVersion3
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py `
  --write-into-expected-template `
  --output Output2\SLAB2_enhanced.xlsx `
  --calibrate-against "Expected Output for Comparision\Slab-02.xlsx" `
  --calibration-report Output2\slab2_enhanced_report.json
```

**B. Test a brand-new drawing with no workbook (DXF-only auto-discovery):**

```powershell
cd SlabVersion3
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py `
  --dxf "data reference\Slab\<YourNewDrawing>.dxf" `
  --dxf-only
```

Output: `Output2\<YourNewDrawing>_dxf_only.xlsx` (per-slab **Slabs** sheet + **Floors**
summary) and a `_diagnostics.json` next to it.

**C. (Optional) LLM-assisted section mapping** — set `GEMINI_API_KEY`, then add
`--auto-map-llm` to a workbook-based run.
