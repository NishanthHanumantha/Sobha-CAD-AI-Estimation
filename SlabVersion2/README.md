# SlabVersion2 — current progress (2026-05-28)

Full snapshot including **estimator-method alignment** for the expected workbook layout.

## New in Version 2

| Item | Path / flag |
|------|-------------|
| Estimator layout pipeline | `src/slab_dxf/estimator_align.py` |
| Fill expected template | `--write-into-expected-template` |
| Expected template path | `--expected-template` (default: `Expected Output for Comparision/Slab-02.xlsx`) |
| Tag compare `Sxx-PL` | `src/compare_slab_outputs.py` |
| FIRST FLOOR mapping | `llm_mapper.py`, `project_rules.py` |

## Recommended command (Slab-02)

```powershell
cd SlabVersion2
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py `
  --write-into-expected-template `
  --output Output2\SLAB2_expected_aligned.xlsx `
  --calibrate-against "Expected Output for Comparision\Slab-02.xlsx" `
  --calibration-report Output2\slab2_expected_aligned_report.json
```

## Sobha reference template (unchanged path)

```powershell
python src/run_b2_slab_estimation.py --auto-map-llm --auto-map-fallback deterministic --hybrid --write-into-template --output Output2\SLAB2_test_llm.xlsx
```

Copy `.env` from the parent project root for `GEMINI_API_KEY` if needed.

## Outputs in this snapshot

- `Output2/SLAB2_expected_aligned.xlsx`
- `Output2/slab2_expected_aligned_report.json`
- Earlier test outputs under `Output1/` and `Output2/` where copied
