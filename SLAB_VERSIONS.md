# Slab estimation — version folders

| Folder | Date | Purpose |
|--------|------|---------|
| **`SlabVersion1/`** | Through 2026-05-27 | LLM mapping, hybrid/CAD pipeline, Sobha template fill, calibration compare |
| **`SlabVersion4/`** | 2026-05-30 | DeepSeek LLM, panel polygonizer, web UI, area fix, 2dp reporting |
| **`SlabVersion5/`** | 2026-05-30 | **Current lean snapshot** — V4 engine only (CLI + web); fresh drawings in `data reference/Slab/` |
| **Repo root** | Entry point only | `README.md`, `.env`, `SLAB_VERSIONS.md`, scripts — no duplicate `src/` or outputs |

## Layout (each version folder)

```
SlabVersion1/  or  SlabVersion2/
├── src/                          # Python pipeline
├── data reference/Slab/          # DXF + reference Excel
├── Expected Output for Comparision/
├── Output1/                      # SlabVersion1 run artifacts (xlsx, json)
├── Output2/                      # SlabVersion2 run artifacts
├── requirements.txt
├── Code Explanation.md
├── Estimation core code.md
└── README.md                     # Version-specific commands
```

## Cursor / local workflow

1. **Daily work:** edit inside **`SlabVersion2/`** (current pipeline). Use **`SlabVersion1/`** for the older flow only.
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

## Output folders

| Folder | Version | Re-organize |
|--------|---------|-------------|
| `Output1/` | SlabVersion1 artifacts | `organize_outputs.ps1` |
| `Output2/` | SlabVersion2 artifacts | `organize_outputs.ps1` |

Legacy names `output/` and `output2/` are migrated automatically and removed when empty.

## Clean repo root

Duplicate trees at root were removed. To re-clean after accidental copies:

```powershell
powershell -ExecutionPolicy Bypass -File .\cleanup_root_duplicates.ps1
```
