# BeamVersion6

Beam concrete and shuttering quantity estimation from DXF framing plans, forked from SlabVersion6.

## Reference test case (Beam -04 Test)

| Metric | Expected (BeamTest4_EO) | Generated |
|--------|-------------------------|-----------|
| Beams | 24 | 24 |
| Concrete | 8.627 m³ | ~8.45 m³ |
| Shuttering | 119.644 m² | ~119.1 m² |

Run: see CLI below with `data reference\Beam Test\Beam -04 Test.dxf`.

## Setup

```powershell
cd BeamVersion6
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

API key: repo-root `.env` with `DEEPSEEK_API_KEY`.

## CLI

```powershell
$env:PYTHONPATH="src"
python src/run_beam_estimation.py `
  --dxf "data reference\Beam Test\Beam -04 Test.dxf" `
  --output "Output\TestOutput_New\Beam -04 Test_estimate.xlsx"
```

## Output format (2 sheets)

1. **Total** — BOQ summary (Concrete Cum / Shuttering sqm)
2. **Sheet1** — Per-beam table: Sl No, Desc (B1…), Nos, L, B, D, Concrete, Bottom Shuttering, Side Total, slab-thickness side columns

## Engine modules (`src/beam_dxf/`)

| Module | Role |
|--------|------|
| `beam_extract.py` | STR-BEAM line/arc pairing, section from `B(200X600)` labels |
| `measure.py` | Concrete = L×B×D; shuttering = bottom + side faces (slab-thk aware) |
| `report.py` | Writes 2-sheet Excel + diagnostics JSON |
| `pipeline.py` | Orchestrates DXF → report |
| `geometry.py`, `viewport.py`, `dxf_notes.py`, `deepseek_client.py` | Shared DXF utilities (from SlabVersion6) |

## DXF conventions detected

- Beam geometry: `STR-BEAM` layer (parallel LINE pairs + ARC pairs)
- Section labels: `S-BEAM-IDEN` layer, text `B(200X600)` → B=200 mm, D=600 mm
- Slab thickness: note `ALL SLABS ARE 200mm THK` + proximity to `S*` slab tags on plan

## Engine logic

**Length chaining:** Pair parallel STR-BEAM lines (and arcs), keep all centrelines, merge 5 junction groups at corners/arc joins → 24 beam runs (~70.5 m total path length).

**Shuttering:** Bottom = L×B; sides per BeamTest4_EO — if slab tk at start/end, side depth = D−slab_tk; else side₁ = L, side₂ = L×D. Long beams (L ≥ 5.15 m) skip slab-tk reduction. Slab adjacency from nearest S-tag on plan (Wall layer).
