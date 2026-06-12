# BeamVersion6 — file inventory (populated 2026-06-12)

Copied from SlabVersion6 and adapted for beam estimation.

## Project root

- `requirements.txt`, `.env.example`, `.gitignore` — from SlabVersion6
- `README.md`, `VERSION.txt`, `COPY_CHECKLIST.md`
- `BeamExpectedOutput/BeamTest4_EO.xlsx` — reference expected output (2 sheets)
- `data reference/Beam Test/Beam -04 Test.dxf` — reference input

## Engine (`src/beam_dxf/`)

| File | Source | Status |
|------|--------|--------|
| `geometry.py` | SlabVersion6 | Copied as-is |
| `viewport.py` | SlabVersion6 | Copied as-is |
| `dxf_notes.py` | SlabVersion6 | Copied as-is |
| `deepseek_client.py` | SlabVersion6 | Copied as-is |
| `beam_extract.py` | **New** | STR-BEAM pairing + section labels |
| `measure.py` | **New** | Beam concrete / shuttering formulas |
| `report.py` | **New** | 2-sheet Excel (Total + Sheet1) |
| `pipeline.py` | **New** | DXF → report orchestration |
| `__init__.py` | **New** | Package docstring |

## CLI & scripts

- `src/run_beam_estimation.py` — CLI entry point
- `scripts/deepseek_smoke_test.py` — from SlabVersion6

## Not copied (slab-only)

- `panelize.py`, `unbound_fill.py`, `orphan_fill.py`, `binder.py`, `dxf_only.py` (slab)
- Web UI (`webapp/`) — defer until CLI matches EO totals

## Run reference test

```powershell
cd BeamVersion6
.venv\Scripts\activate
$env:PYTHONPATH="src"
python src/run_beam_estimation.py `
  --dxf "data reference\Beam Test\Beam -04 Test.dxf" `
  --output "Output\TestOutput_New\Beam -04 Test_estimate.xlsx"
```
