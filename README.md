# Sobha-CAD-AI-Estimation

Sobha slab framing: DXF → concrete & shuttering take-off (Excel), with optional DeepSeek LLM assist and a local web tool.

## Version folders

| Folder | Notes |
|--------|--------|
| **SlabVersion1/** | Template fill, LLM mapping, hybrid/CAD pipeline |
| **SlabVersion2/** | + estimator expected-layout fill |
| **SlabVersion3/** | DXF-only pipeline, flowchart docs |
| **SlabVersion4/** | **Current** — DeepSeek LLM, panel polygonizer, web UI, area fix, 2dp reporting |

See **[SLAB_VERSIONS.md](SLAB_VERSIONS.md)** for layout details.

Legacy snapshot on GitHub: **[Slab_CAD_AI_Estimation/](Slab_CAD_AI_Estimation/)** (earlier B2 slab template workflow).

## Quick start (SlabVersion4)

```powershell
cd SlabVersion4
$env:PYTHONPATH="src"
python src/run_b2_slab_estimation.py --dxf-only --use-llm `
  --dxf "data reference\Slab\Slab -04 Test.dxf" `
  --output "OutputS4_Test_LLM_V4\estimate.xlsx"
```

Web tool:

```powershell
python webapp/app.py
# open http://127.0.0.1:5000
```

## What is NOT in Git (keep locally)

- `.env` (API keys)
- `Output*/` / `Outputs*/` (generated Excel)
- `data reference/**/*.dxf` (reference drawings; some exceed GitHub size limits)

## Docs (SlabVersion4)

- `docs/Slab_Estimation_Flowchart.docx`
- `docs/Slab_Estimator_Frontend_Guide.docx`
- `docs/Slab_Estimate_Output_Headers.docx`
