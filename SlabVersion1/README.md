# SlabVersion1 — progress through 2026-05-27

Frozen snapshot of the slab CAD estimation project **before** the 2026-05-28 estimator-layout alignment work.

## Included (typical)

- Core pipeline: `src/run_b2_slab_estimation.py`, `src/slab_dxf/*` (except `estimator_align.py`)
- LLM section mapping (`llm_mapper.py`), project config bootstrap (`project_rules.py`)
- Hybrid / CAD-only binding, Excel template fill (`xlsx_clean.py`)
- Reference data: `data reference/Slab/`
- Comparison utility: `src/compare_slab_outputs.py` (S-tag format `S1`–`S99`)
- Docs: `Code Explanation.md`, `Estimation core code.md`, `StepSlabEst.txt`

## Not included (Version 2 only)

- `src/slab_dxf/estimator_align.py`
- `--write-into-expected-template` CLI mode
- Expected-workbook layout fill (`SLAB2_expected_aligned.xlsx`)

## Run from this folder

```powershell
cd SlabVersion1
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py --auto-map-llm --auto-map-fallback deterministic --hybrid --write-into-template --output Output1\SLAB_WS_Output_2.xlsx
```

Copy `.env` from the parent project root if you use Gemini (`GEMINI_API_KEY`).

## Parent workspace

Active development continues in the repo root and in **`SlabVersion2/`**.
