# Slab estimation — version folders

| Folder | Date | Purpose |
|--------|------|---------|
| **`SlabVersion1/`** | Through 2026-05-27 | LLM mapping, hybrid/CAD pipeline, Sobha template fill, calibration compare |
| **`SlabVersion2/`** | 2026-05-28 (current) | Everything in V1 plus estimator expected-layout fill (`estimator_align.py`) |
| **Repo root** | Working copy | Same code as SlabVersion2; use for day-to-day edits in Cursor |

## Layout (each version folder)

```
SlabVersion1/  or  SlabVersion2/
├── src/                          # Python pipeline
├── data reference/Slab/          # DXF + reference Excel
├── Expected Output for Comparision/
├── output/                       # Run artifacts
├── output2/
├── requirements.txt
├── Code Explanation.md
├── Estimation core code.md
└── README.md                     # Version-specific commands
```

## Cursor / local workflow

1. **Daily work:** edit files in the **repo root** (or open `SlabVersion2` as the folder if you prefer an isolated tree).
2. **Rollback reference:** open `SlabVersion1` to compare or rerun the pre-alignment command set.
3. **Re-snapshot:** run `organize_slab_versions.ps1` from the repo root (overwrites both version folders).

## Secrets

`.env` is **not** copied into version folders. Keep `GEMINI_API_KEY` in the repo root `.env` only.

## Re-organize command

```powershell
cd C:\Users\nishanth.h\sobha-concrete-estimation
powershell -ExecutionPolicy Bypass -File .\organize_slab_versions.ps1
```

After re-run, SlabVersion1 is trimmed again (no `estimator_align.py`).
