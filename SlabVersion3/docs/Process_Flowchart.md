# Slab CAD Estimation — Process Flowchart

How a drawing flows through the system, from input DXF to final quantities.
(Open in Markdown preview to render the diagrams.)

---

## 1. Top-level flow (entry + mode selection)

```mermaid
flowchart TD
    A([User runs run_b2_slab_estimation.py]) --> B[Parse CLI args<br/>resolve --dxf / --workbook]
    B --> C{DXF file exists?}
    C -- No --> CE[[Error: Input DXF not found]]
    C -- Yes --> D{Which mode?}

    D -- "--dxf-only<br/>(new drawing, no workbook)" --> E[DXF-only auto-discovery pipeline]
    D -- "--write-into-expected-template<br/>(reference / template fill)" --> F[Estimator template pipeline]
    D -- "section pipeline<br/>(workbook sections)" --> G[Sections pipeline]

    D -.->|optional flag| L{--auto-map-llm ?}
    L -- Yes --> LL[LLM section mapping<br/>Gemini gemini-2.5-flash]
    L -- No / default --> LD[Deterministic section mapping]
    LL -. provides section->title tokens .-> F
    LL -. on failure .-> LD
    LD -.-> F

    E --> Z([Write report .xlsx + diagnostics .json])
    F --> Z
    G --> Z
    Z --> CAL{--calibrate-against given?}
    CAL -- Yes --> CALC[Compare vs expected workbook<br/>MAPE / MAE per column F-J]
    CAL -- No --> END([Done])
    CALC --> END
```

---

## 2. Estimator template pipeline (workbook-based, with calibration)

`estimator_align.run_expected_template_pipeline`

```mermaid
flowchart TD
    A[Read DXF with ezdxf] --> B[Parse expected sections<br/>from workbook template<br/>tags, thickness, formula per row]
    B --> C[Build floor anchors<br/>find_viewport per floor title<br/>margin 250,000 mm]
    C --> D[Build floor thickness map<br/>read 'ALL SLABS ARE ###mm THK' notes]
    D --> E{For each floor section}

    E --> F[Extract slab tags S1..Sn<br/>inside floor viewport]
    F --> G[Extract slab outlines<br/>plan polylines + viewport polylines + HATCH<br/>merge pools]
    G --> H[Compute schedule centroid<br/>separate schedule tags from plan tags]
    H --> I[Build tag anchors<br/>leader / line-leader tips]
    I --> J[Filter viable slabs<br/>reject beams, columns, label boxes]

    J --> K[[Bind tags to outlines<br/>see Binding sub-flow]]
    K --> M[Measure each row<br/>oriented L x B, area, thickness]
    M --> N[Concrete = L x B x t<br/>Shuttering = L x B]
    N --> O[Queue row updates F,G,H,I,J]
    O --> E

    E -->|all sections done| P[Write workbook<br/>preserve template, update cells]
    P --> Q[Write bind diagnostics JSON]
```

---

## 3. Tag → outline binding (the core matching logic)

Used by both pipelines. Tries the most reliable method first.

```mermaid
flowchart TD
    A{For each slab tag instance} --> B[Grid match first<br/>map schedule-table position<br/>to plan polygon grid]
    B --> C{Matched within<br/>distance limit?}
    C -- Yes --> HIT[(Bound: grid_match)]
    C -- No --> D[Plan mapping<br/>relative schedule->plan position]
    D --> E{Viable plan<br/>polygon near?}
    E -- Yes --> HIT2[(Bound: plan_mapped)]
    E -- No --> F[Leader / line anchor<br/>follow leader tip to slab]
    F --> G{Tag inside<br/>a polygon?}
    G -- Yes --> HIT3[(Bound: point_inside / leader_anchor)]
    G -- No --> H[Nearest viable polygon<br/>within max centroid distance]
    H --> I{Found large<br/>viable slab?}
    I -- Yes --> HIT4[(Bound: nearest_large)]
    I -- No --> J{Only tiny poly?}
    J -- Yes --> REJ[Reject small poly<br/>keep template default]
    J -- No --> UNB[(Unbound)]

    HIT --> M[Measure geometry]
    HIT2 --> M
    HIT3 --> M
    HIT4 --> M
    REJ --> M
    UNB --> M
```

---

## 4. DXF-only auto-discovery pipeline (new drawing, no workbook)

`dxf_only.run_dxf_only_report`

```mermaid
flowchart TD
    A[Read DXF with ezdxf] --> B[Discover floor regions<br/>title text contains PLAN + FLOOR keyword]
    B --> C[Keep titles near slab-tag clusters<br/>strip %%U codes, dedup overlaps via IoU]
    C --> D{Any region found?}
    D -- No --> DF[Fallback: whole tag cloud = one region]
    D -- Yes --> E{For each floor region}
    DF --> E

    E --> F[Resolve thickness<br/>note near title, else --default-thickness]
    F --> G[Detect slab layers in region]
    G --> H[Extract closed slab polygons<br/>filter viable slabs]
    H --> I[Extract all S-tags in region]
    I --> J[Bind each tag<br/>containing first, then nearest]
    J --> K[Measure L x B x t,<br/>concrete, shuttering per slab]
    K --> E

    E -->|done| L[Write Slabs sheet + Floors summary .xlsx]
    L --> M[Write _diagnostics.json<br/>totals, bound counts per floor]
```

---

## 5. Where the LLM fits (optional, narrow)

```mermaid
flowchart LR
    subgraph Deterministic core - always runs
      G1[ezdxf geometry parse] --> G2[tag + outline extraction]
      G2 --> G3[binding] --> G4[measurement] --> G5[quantities]
    end

    subgraph LLM - optional, only with --auto-map-llm
      X1[DXF title texts] --> X2[Gemini gemini-2.5-flash]
      WB[Workbook section names] --> X2
      X2 --> X3[section -> title-token map]
      X3 --> X4[validate against real DXF titles]
    end

    X4 -. selects which floor titles<br/>to locate .-> G1
    note[LLM never sees geometry,<br/>never computes quantities]:::n
    classDef n fill:#fff3cd,stroke:#e0a800;
```
