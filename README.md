# Sobha Slab CAD Estimation

Project is organized into two frozen snapshots:

| Folder | When | Use for |
|--------|------|---------|
| **[SlabVersion1/](SlabVersion1/)** | Through 2026-05-27 | Sobha template fill, LLM mapping, hybrid/CAD pipeline |
| **[SlabVersion2/](SlabVersion2/)** | 2026-05-28 (current) | + estimator expected-layout fill (`estimator_align.py`) |

See **[SLAB_VERSIONS.md](SLAB_VERSIONS.md)** for layout and maintenance scripts.

## Quick start (current / V2)

```powershell
cd SlabVersion2
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py --write-into-expected-template --calibrate-against "Expected Output for Comparision\Slab-02.xlsx"
```

Outputs: `SlabVersion2/Output2/`  
V1 outputs: `SlabVersion1/Output1/`

## Secrets

Keep `GEMINI_API_KEY` in **this folder’s** `.env` only (not copied into version snapshots).

## Docs inside each version

- `SlabVersion2/Code Explanation.md`
- `SlabVersion2/Estimation core code.md`
- `docs/SlabVersion1/` and `docs/SlabVersion2/` under each snapshot’s `docs/` folder
