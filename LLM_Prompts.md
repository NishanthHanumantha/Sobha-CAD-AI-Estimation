# LLM Prompts — Slab & Beam Estimation

Reference for all DeepSeek prompts used when **Use DeepSeek LLM** is enabled (web UI) or `--use-llm` is passed (CLI). Geometry, areas, and BOQ numbers are always computed in Python; the LLM only assists with **text, naming, and assumptions**.

**Requires:** `DEEPSEEK_API_KEY` in repo-root `.env` (see `.env.example`).

---

## Models & thresholds

| Setting | Env variable | Default | Used for |
|---------|--------------|---------|----------|
| General | `DEEPSEEK_MODEL` | `deepseek-v4-flash` | Tag fixes, thickness, mapping, beam |
| Unbound / orphan | `DEEPSEEK_UNBOUND_MODEL` | `deepseek-v4-pro` | Unbound slabs, orphan panels |

| Threshold | Value | Effect |
|-----------|-------|--------|
| Slab general (`DEFAULT_CONFIDENCE_THRESHOLD`) | **0.8** | Below → user confirmation (web review / CLI prompt) |
| Unbound / beam auto-apply | **0.65** | Used by `propose_slab_area`, `resolve_unbound_slab`, beam LLM |

**Appended to every system prompt** (in `chat_json()`):

```
Respond ONLY with a single valid JSON object.
```

---

## Slab prompts

**Source file:** `SlabVersion6/src/slab_dxf/deepseek_client.py`

**Pipeline call sites:** `dxf_only.py`, `orphan_fill.py`, `unbound_fill.py` (via `use_llm` / web `web_pipeline.py`).

---

### 1. Missing detail / thickness — `propose_assumption()`

**When:** No slab thickness on drawing; also framing-plan guidance when no tagged panels exist.

**System:**

```
You assist a structural-slab quantity estimator. When a detail is missing from a drawing, propose ONE reasonable assumption based on the given context and common Indian RCC practice. Never invent measured geometry. Output JSON with keys: value (string, the assumed value with unit; or null if you cannot responsibly assume), confidence (0..1), rationale (short).
```

**User (thickness — from `dxf_only.py`):**

```
Question: No slab thickness is noted. What single slab thickness in millimetres should be assumed for RCC slab quantity estimation?

Context:
<DXF text snippets near plan title / bounds>
```

**User (framing plan — from `dxf_only.py`):**

```
Question: Floor '<floor>' is a framing plan showing beams/columns but no tagged slab panels. How should its slab concrete be estimated, and what should the user measure/enter?

Context:
<DXF text snippets>
```

---

### 2. Tag typo fix — `correct_tag()`

**When:** Raw tag not in the drawing’s valid S-tag schedule (e.g. `B1` → `S1`).

**System:**

```
You normalise possibly-mistyped structural slab tags. Given a raw tag and the list of valid slab tags from the drawing's schedule, return the single valid tag it most likely should be (e.g. a 'B1' typed where the schedule only has slab tags should map to 'S1'). Return null if there is no confident match. Output JSON with keys: corrected (one of valid_tags exactly, or null), confidence (0..1), reason (short).
```

**User:**

```
Raw tag: <tag>

Valid tags: ["S1","S2",...]

Context: <nearby text / schedule context>
```

---

### 3. Map item to candidate — `suggest_mapping()`

**When:** Orphan outline (closed panel with no S-tag inside); unbound tag → nearest panel candidate.

**System:**

```
You map an item to the single best option from a fixed candidate list for a slab estimator. You MUST choose from the provided candidates only, or return null if none is a credible match. Output JSON with keys: choice (one of the candidates exactly, or null), confidence (0..1), rationale (short).
```

**User (orphan — item text from `orphan_fill.py`):**

```
Item: This closed slab outline has NO S-tag text inside it. Choose the slab tag id that should label this panel (from the drawing's S-tag series), or the fallback id if none fits.

Candidates: ["S1","S2",...,"ORPHAN_3"]

Context:
Floor: ...
Orphan panel area: ... m2
Centroid: (...)
Tags on floor: ...
Sample tagged panels already measured:
  S1: area=... m2 at (...)
```

**User (unbound panel pick — from `dxf_only.py`):**

```
Item: Slab tag <tag> (geometry-unbound)

Candidates: [<panel ids>]

Context: <distances, areas, candidate descriptions>
```

---

### 4. Unbound slab area — `propose_slab_area()`

**When:** Unbound tag with no exclusive outline; area-only estimate (uses **v4-pro** by default).

**System:**

```
You assist a structural-slab quantity estimator. A slab tag on a floor plan has no exclusive closed outline. Propose ONE reasonable panel size based on the context (neighbouring bound slabs, typical RCC flat slabs). Output JSON with keys: length_m (number or null), breadth_m (number or null), area_m2 (number, required), formula ("RECT" or "AREA"), confidence (0..1), rationale (short). For RECT both length_m and breadth_m must be set and area_m2 should equal length_m*breadth_m within 15%. For AREA set length_m and breadth_m null. area_m2 must be between 3 and 300.
```

**User:**

```
Tag: <tag>

Context:
<neighbouring bound slabs, floor context>
```

---

### 5. Unbound resolution (panel OR area) — `resolve_unbound_slab()`

**When:** Finalize / gap LLM for unbound tags (uses **v4-pro**).

**System:**

```
You assist a structural-slab quantity estimator. A slab tag on a floor plan has no exclusive closed outline bound to it. Choose ONE resolution:
1) resolution="panel" and panel_choice = one of the candidate ids (prefer smallest distance, plausible area) when a listed outline fits;
2) resolution="area" with area_m2 (and optional length_m, breadth_m, formula RECT or AREA) when no candidate fits or duplicate tag likely;
3) resolution=null if you cannot estimate responsibly.
Output JSON keys: resolution, panel_choice (string or null), length_m, breadth_m, area_m2, formula, confidence (0..1), rationale (short).
area_m2 must be 3..300 when resolution is area.
```

**User:**

```
Tag: <tag>

Panel candidates (may include already_assigned): [...]

Context:
<distances, areas, siblings, already-assigned flags>
```

---

## Beam prompts

**Source file:** `BeamVersion6/src/beam_dxf/beam_llm.py`  
**Transport:** Reuses `BeamVersion6/src/beam_dxf/deepseek_client.py` (`propose_assumption`, `chat_json`).

---

### 1. Slab thickness for shuttering — `resolve_slab_thickness_m()`

Uses slab **`propose_assumption()`** (same system prompt as §1 above).

**User question (hard-coded in `beam_llm.py`):**

```
What slab thickness (mm) should be used for beam side shuttering deduction at this floor?
```

**Context:** SLAB / THK / THICK text snippets near plan title, e.g.:

```
- (12 m from title) SLAB THK 200mm ...
```

Falls back to default **200 mm** if DXF note exists, LLM off, no API key, or confidence &lt; 0.65.

---

### 2. Parse non-standard section label — `_llm_parse_section_label()`

**When:** `S-BEAM-IDEN` text does not match the regex `200x600` pattern.

**System:**

```
You parse RCC beam section sizes from structural drawing labels. Output JSON keys: breadth_mm (integer or null), depth_mm (integer or null), confidence (0..1), rationale (short). Typical beams are 150–300 mm wide and 300–900 mm deep.
```

**User:**

```
Label text: <raw S-BEAM-IDEN text>
```

---

### 3. Beam with no section label — `propose_beam_section()`

**When:** Beam centreline has no nearby IDEN label (manual-area-style guidance).

**System:**

```
You assist a beam quantity estimator. A beam run has geometry but no section label. Propose ONE reasonable beam section for BOQ. Output JSON: breadth_mm (integer), depth_mm (integer), confidence (0..1), rationale (short).
```

**User:**

```
Nearby beam sections on this plan:
- 0.2×0.6 m
- 0.25×0.75 m
Beam centreline length: <L> m.
```

Or, if no labels on plan:

```
No section labels on plan; use typical Indian RCC practice.
Beam centreline length: <L> m.
```

---

## Web UI — what the checkbox enables

| Tab | Checkbox | Prompts used | When |
|-----|----------|--------------|------|
| **Slab** | Use DeepSeek LLM | Tag fix, thickness, manual-area guidance | **Analyze** |
| **Slab** | (same) | Unbound / orphan (`resolve_unbound_slab`, `suggest_mapping`) | **Finalize** — only for rows you confirm in review |
| **Beam** | Use DeepSeek LLM | Slab thickness, section label parse, section guidance | **Estimate** (single step) |

**CLI:** `SlabVersion6/src/run_slab_estimation.py --use-llm` and `BeamVersion6/src/run_beam_estimation.py --use-llm`.

---

## Where to edit prompts

| Purpose | File | Function / location |
|---------|------|---------------------|
| Slab — all five use cases | `SlabVersion6/src/slab_dxf/deepseek_client.py` | `propose_assumption`, `correct_tag`, `suggest_mapping`, `propose_slab_area`, `resolve_unbound_slab` |
| Slab thickness question text | `SlabVersion6/src/slab_dxf/dxf_only.py` | ~line 956 |
| Orphan item description | `SlabVersion6/src/slab_dxf/orphan_fill.py` | ~line 112 (`item_description=`) |
| Beam — slab tk question | `BeamVersion6/src/beam_dxf/beam_llm.py` | `resolve_slab_thickness_m()` |
| Beam — section label / guidance | `BeamVersion6/src/beam_dxf/beam_llm.py` | `_llm_parse_section_label()`, `propose_beam_section()` |
| Model names & API key | `SlabVersion6/src/slab_dxf/deepseek_client.py` | top of file (`DEFAULT_MODEL`, env vars) |

**Safe change practice:** Edit the `system` string (and user template if needed), run one known DXF with `--use-llm`, and check diagnostics / web review for confidence and rationale before rolling out.

---

## Design rules (do not break)

1. LLM must **not** invent measured geometry — only text, tag choice, or assumptions.
2. Python validates all numeric outputs (area bounds 3–300 m², section mm ranges, candidate must be in list).
3. Low confidence → `needs_confirmation` → web review or CLI `y/N`.
4. No API key → deterministic pipeline only; no errors raised from `deepseek_client`.

---

*Last synced with SlabVersion6 / BeamVersion6 codebase. Update this file when changing prompts in source.*
