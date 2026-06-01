# SlabVersion5

**Frozen baseline** (see `VERSION.txt`). Active development is in **SlabVersion6/**.

Lean snapshot of the SlabVersion4 DXF-only model: DeepSeek LLM assist, framing-line
panel reconstruction, area fix, 2-decimal Excel reporting, and the local web tool.
This folder also keeps Phase1 presentation assets and doc/build scripts.

## Setup

```powershell
cd SlabVersion5
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example ..\.env    # or copy .env.example .env and set DEEPSEEK_API_KEY
```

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
| `Output/` | Generated Excel take-offs |
| `tests/` | Regression tests (area measurement) |
| `scripts/deepseek_smoke_test.py` | Verify API key |
