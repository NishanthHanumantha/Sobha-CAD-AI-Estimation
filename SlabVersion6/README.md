# SlabVersion6

Lean working copy of the SlabVersion5 DXF-only slab estimator: DeepSeek LLM assist,
framing-line panel reconstruction, area fix, 2-decimal Excel reporting, and the
local web tool. Copied from the frozen **SlabVersion5** baseline (2026-06-01).

SlabVersion5 is preserved unchanged as the snapshot; edit and run here in V6.

## Setup

```powershell
cd SlabVersion6
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

API key: use repo-root `.env` with `DEEPSEEK_API_KEY` (see `.env.example`).

Place new drawings in `data reference\Slab\`. Results go to `Output\`.

## CLI

```powershell
$env:PYTHONPATH="src"
python src/run_slab_estimation.py --use-llm `
  --dxf "data reference\Slab\your-drawing.dxf" `
  --output "Output\your-drawing_estimate.xlsx"
```

Options: `--reconstruct-panels`, `--frame-layers`, `--snap-tol-mm`, `--only-title`,
`--default-thickness`.

## Web tool

```powershell
$env:PYTHONPATH="src"
python webapp/app.py
```

Open http://127.0.0.1:5000

## Verify LLM

```powershell
$env:PYTHONPATH="src"
python scripts/deepseek_smoke_test.py
```

## Tests

```powershell
$env:PYTHONPATH="src"
python -m pytest tests/ -q
```

## Folder layout

| Path | Purpose |
|------|---------|
| `src/slab_dxf/` | Estimation engine |
| `src/run_slab_estimation.py` | CLI entry point |
| `webapp/` | Browser UI (analyze → confirm → download) |
| `data reference/Slab/` | Input DXF drawings (you add these) |
| `Output/` | Generated Excel take-offs (created at run time) |
| `tests/` | Regression tests (area measurement) |
| `scripts/deepseek_smoke_test.py` | Verify API key |

Presentation assets, extra docs, and build scripts remain in **SlabVersion5** only.
