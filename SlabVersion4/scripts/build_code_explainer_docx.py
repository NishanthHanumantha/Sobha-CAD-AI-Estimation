"""
Generate docs/Code_Explanation.docx — a step-by-step walkthrough of the code
behind each major stage of the DXF-only slab estimation pipeline.

Run:  python scripts/build_code_explainer_docx.py
Output: docs/Code_Explanation.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(parents=True, exist_ok=True)
OUT = DOCS / "Code_Explanation.docx"

INK = RGBColor(0x0F, 0x17, 0x2A)
BLUE = RGBColor(0x1E, 0x3A, 0x8A)
MUTED = RGBColor(0x47, 0x55, 0x69)


def _shade(paragraph, hex_fill: str) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    pPr.append(shd)


def code(doc: Document, snippet: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(6)
    p.paragraph_format.right_indent = Pt(6)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    _shade(p, "F1F5F9")
    run = p.add_run(snippet.strip("\n"))
    run.font.name = "Consolas"
    run.font.size = Pt(8.5)
    run.font.color.rgb = RGBColor(0x0B, 0x23, 0x49)


def para(doc: Document, text: str, size: float = 10.5, bold: bool = False,
         color: RGBColor = INK) -> None:
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color


def bullet(doc: Document, text: str) -> None:
    p = doc.add_paragraph(style="List Bullet")
    r = p.add_run(text)
    r.font.size = Pt(10)


def h1(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.bold = True
    r.font.size = Pt(15)
    r.font.color.rgb = BLUE
    p.paragraph_format.space_before = Pt(12)


def step(doc: Document, num: int, title: str, where: str) -> None:
    p = doc.add_paragraph()
    r = p.add_run(f"Step {num}.  {title}")
    r.font.bold = True
    r.font.size = Pt(13.5)
    r.font.color.rgb = INK
    p.paragraph_format.space_before = Pt(14)
    w = doc.add_paragraph()
    rw = w.add_run(f"Where in code: {where}")
    rw.font.italic = True
    rw.font.size = Pt(9.5)
    rw.font.color.rgb = MUTED


def build() -> None:
    doc = Document()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title.add_run("Sobha Slab Concrete Estimation")
    r.font.bold = True
    r.font.size = Pt(20)
    r.font.color.rgb = INK
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rs = sub.add_run("Code Explanation — the logic behind each major step (DXF-only pipeline)")
    rs.font.size = Pt(11)
    rs.font.color.rgb = MUTED

    para(doc,
         "This document walks through the working model step by step. Each step lists where it "
         "lives in the source, a short snippet of the real code, and a plain-English explanation "
         "of what it does and why. All steps run in Python; the only optional LLM step (workbook "
         "section mapping) is not part of this DXF-only flow.", 10.5)

    # ---- Step 0: orchestration
    h1(doc, "Overview — the orchestrator")
    step(doc, 0, "Entry point that runs the whole pipeline", "dxf_only.py · run_dxf_only_report()")
    code(doc, '''
doc = ezdxf.readfile(dxf_path)
titles    = discover_floor_titles(doc)               # 1. find each floor plan
full      = _drawing_bounds(doc)                      #    overall drawing extent
all_tags  = extract_tags_in_viewport_by_names(doc, full, None)   # 2. slab tags
layers    = _detect_poly_layers(doc, full)            # 3. candidate outline layers
all_polys = extract_slab_polygons(doc, full, candidate_layers=layers)
all_polys = [p for p in all_polys
             if not _is_non_slab_layer(p.layer) and p.area_m2 <= MAX_SLAB_AREA_M2]  # 4. filter

# 5. assign every tag and outline to its nearest floor title
for t in all_tags:  tags_by_floor[_nearest_title_index(t.x, t.y, titles)].append(t)
for p in all_polys: polys_by_floor[_nearest_title_index(*p.centroid, titles)].append(p)

for fi, (tx, ty, name) in enumerate(titles):          # 6. one table per floor
    if ftags:  frecords = _measure_tagged_floor(name, ftags, fpolys, thickness)
    else:      frecords = _measure_untagged_floor(name, viable, thickness)
_write_report_xlsx(output_xlsx, records, diagnostics) # 7. write Excel + json
''')
    para(doc,
         "This single function is the spine of the model. It reads the DXF once, then calls the "
         "specialized helpers below in order: discover floors, pull tags and outlines, filter "
         "junk geometry, split everything per floor, measure each floor, and finally write the "
         "report. Every other step is one of these helper calls.", 10.5)

    # ---- Step 1
    h1(doc, "Stage A — Read the drawing & find the floors")
    step(doc, 1, "Discover and de-duplicate floor titles",
         "dxf_only.py · discover_floor_titles(), _title_is_floor_plan(), _clean_title()")
    code(doc, '''
def _title_is_floor_plan(text: str) -> bool:
    su = text.upper()
    if any(tok in su for tok in _EXCLUDE_TOKENS):     # skip SCHEDULE/DETAIL/LEGEND...
        return False
    has_floor = any(tok in su for tok in _FLOOR_TOKENS)   # FLOOR/TERRACE/GROUND/...
    has_plan  = any(tok in su for tok in _PLAN_TOKENS)    # PLAN/LAYOUT/FRAMING
    return has_floor and has_plan

def discover_floor_titles(doc):
    # collect every TEXT/MTEXT that reads like a floor-plan title...
    # then MERGE titles with the same name or sitting within 8 m of each other
    same_name = m[3].upper() == name.upper()
    close = math.hypot(x - m_avg_x, y - m_avg_y) < _TITLE_MERGE_DIST_MM
    return [(avg_x, avg_y, name) for each merged title]
''')
    bullet(doc, "Scans all text entities and keeps only ones that look like a floor-plan title "
                "(must contain a floor word AND a plan word, e.g. 'FIRST FLOOR FRAMING PLAN').")
    bullet(doc, "_clean_title() strips AutoCAD MTEXT codes (\\L, \\H, %%u) so titles read cleanly.")
    bullet(doc, "Duplicate title blocks (same text, or within 8 m) are merged to their average "
                "position, so a 4-floor sheet yields exactly 4 floor anchors — not dozens.")

    # ---- Step 2
    h1(doc, "Stage B — Extract the raw evidence (tags & outlines)")
    step(doc, 2, "Extract slab tags (S1, S2, …)",
         "binder.py · extract_tags_in_viewport_by_names()")
    code(doc, '''
for e in msp:
    if e.dxftype() not in ("TEXT", "MTEXT"): continue
    s  = _clean_text(e.dxf.text if e.dxftype()=="TEXT" else e.text).strip()
    su = s.upper()
    if not re.fullmatch(r"S\\d{1,3}", su):            # only S followed by 1-3 digits
        continue
    ins = e.dxf.insert
    tags.append(SlabTag(tag=su, x=ins.x, y=ins.y, layer=e.dxf.layer))
''')
    bullet(doc, "Each slab label in the drawing is a text entity like 'S12'. The regex S\\d{1,3} "
                "accepts S1..S999 and ignores everything else (dimensions, notes, grid bubbles).")
    bullet(doc, "It records the label text plus its X/Y insertion point — the position is what "
                "later ties a tag to the correct slab outline.")

    step(doc, 3, "Extract closed slab outlines",
         "binder.py · _detect_poly_layers(), extract_slab_polygons(); geometry.py · SlabPolygon.from_points()")
    code(doc, '''
# only closed polylines, on a slab-candidate layer, within the drawing bounds
closed = e.closed if e.dxftype()=="LWPOLYLINE" else e.is_closed
if not closed: continue
pts = [(v[0], v[1]) for v in e.get_points("xy")]
area_m2 = abs(shoelace(pts)) / 2.0 / 1_000_000.0      # shoelace formula, mm2 -> m2
if 0.05 <= area_m2 <= 5000:
    polys.append(SlabPolygon.from_points(handle, layer, pts))
''')
    bullet(doc, "_detect_poly_layers() figures out which CAD layers actually carry slab outlines "
                "(known names first, then the most common closed-polyline layers) so new projects "
                "with different layer naming still work.")
    bullet(doc, "extract_slab_polygons() keeps only closed polylines and computes each one's area "
                "with the shoelace formula. SlabPolygon.from_points() also derives perimeter, "
                "length, breadth and centroid once, up front.")

    # ---- Step 3 filter
    step(doc, 4, "Filter out non-slab geometry",
         "dxf_only.py · _is_non_slab_layer(), MAX_SLAB_AREA_M2; geometry.py · is_viable_slab_polygon()")
    code(doc, '''
all_polys = [p for p in all_polys
             if not _is_non_slab_layer(p.layer)       # drop CUTOUT/OPENING/WALL/GRID...
             and p.area_m2 <= MAX_SLAB_AREA_M2]        # drop > 300 m2 building outlines

def is_viable_slab_polygon(poly):                     # reject beam strips / label boxes
    if poly.area_m2 < 5.0: return False
    if poly.breadth_m < MIN_SLAB_BREADTH_M: return False
    if poly.length_m / poly.breadth_m > MAX_LENGTH_BREADTH_RATIO: return False
    if poly.area_m2 / (poly.length_m * poly.breadth_m) < 0.45: return False
    return True
''')
    bullet(doc, "Two cheap guards remove the biggest sources of wrong bindings we hit earlier: "
                "annotation/opening layers, and giant outlines (>300 m²) that are really building "
                "or wall boundaries, not a single slab.")
    bullet(doc, "is_viable_slab_polygon() additionally rejects long thin strips (beams) and label "
                "boxes by checking minimum breadth, aspect ratio, and how rectangular the shape is.")

    # ---- Step 4 assign
    h1(doc, "Stage C — Split per floor & bind tags to slabs")
    step(doc, 5, "Assign each tag and outline to its nearest floor",
         "dxf_only.py · _nearest_title_index()")
    code(doc, '''
def _nearest_title_index(x, y, titles):
    best_i, best_d = 0, float("inf")
    for i, (tx, ty, _name) in enumerate(titles):
        d = math.hypot(x - tx, y - ty)               # straight-line distance to title
        if d < best_d: best_d, best_i = d, i
    return best_i
''')
    bullet(doc, "Because the floors sit side by side on one sheet, every tag and every outline is "
                "routed to whichever floor title is physically closest. This is what lets the model "
                "produce 4 separate tables from one drawing.")

    step(doc, 6, "Bind each tag to its own slab outline",
         "dxf_only.py · _bind_floor_tags(), _assign_min_cost(); geometry.py · point_to_polygon_distance()")
    code(doc, '''
# cost[i][j] = distance (m) from tag i to outline j  (0 if the tag sits inside j)
cost = [[point_to_polygon_distance(t.x, t.y, p.points) / 1000.0 for p in polygons]
        for t in tags]
pairs = _assign_min_cost(cost)                        # SciPy Hungarian: 1 tag : 1 outline
for i, j in pairs:
    if cost[i][j] > MAX_BIND_DIST_M:                  # 8 m cap -> else leave unbound
        continue
    inside = point_in_polygon(tags[i].x, tags[i].y, polygons[j].points)
    bindings[i] = TagBinding(..., bind_method="point_inside" if inside else "nearest")
''')
    bullet(doc, "Binding is treated as an assignment problem: build a cost matrix of tag→outline "
                "distances (0 when the tag is inside the outline) and solve it with SciPy's "
                "Hungarian algorithm so each outline is used by exactly one tag.")
    bullet(doc, "point_to_polygon_distance() returns 0 inside the shape, otherwise the distance to "
                "the nearest edge. A tag farther than 8 m from any outline is left unbound rather "
                "than mislabeled.")
    bullet(doc, "Note: this is the exact spot we identified for the 'bound nearest / unbound' "
                "improvement — making containment a hard priority over total distance.")

    # ---- Step measure
    h1(doc, "Stage D — Measure quantities")
    step(doc, 7, "Convert each bound outline into concrete & shuttering",
         "measure.py · measure_from_binding(); geometry.py · oriented_rectangle_dims()")
    code(doc, '''
geom_len, geom_br, geom_ft = effective_slab_dims(poly)   # RECT (LxB) or AREA
if formula_type == "AREA":
    conc = poly.area_m2 * thickness
    shut = poly.area_m2
else:  # RECT
    conc = length * breadth * thickness
    shut = length * breadth
''')
    bullet(doc, "Rectangular slabs use length × breadth (from oriented_rectangle_dims, which uses "
                "true edge geometry / min-area bounding box, not a naive axis bbox). Irregular "
                "shapes fall back to their measured area.")
    bullet(doc, "Concrete volume = plan area × slab thickness; shuttering = the soffit plan area. "
                "Thickness comes from a note near the floor title, else a default (0.2 m).")

    step(doc, 8, "Floors with no S-tags (e.g. Ground beam plan)",
         "dxf_only.py · _measure_untagged_floor()")
    code(doc, '''
ordered = sorted(viable_polys, key=lambda p: (-p.centroid[1], p.centroid[0]))  # top->bottom
for idx, poly in enumerate(ordered, start=1):
    b = TagBinding(tag=f"U{idx}", polygon=poly, bind_method="untagged_outline", ...)
    m = measure_from_binding(b, None, cad_only=True, default_thickness_m=thickness)
''')
    bullet(doc, "If a floor has outlines but no S-labels, every viable outline is still measured "
                "and auto-numbered U1, U2, … so the floor isn't silently dropped. The sheet is "
                "clearly flagged as auto-detected.")

    # ---- Step write
    h1(doc, "Stage E — Write the report")
    step(doc, 9, "Build the multi-sheet Excel workbook",
         "dxf_only.py · _write_report_xlsx(), _floor_sheet_name()")
    code(doc, '''
summary = wb.active; summary.title = "Summary"        # 1 row per floor + grand total
...
for floor in floor_order:                             # then one sheet per floor
    ws = wb.create_sheet(_floor_sheet_name(floor, used_names))
    ws.append(_SLAB_HEADERS)
    for r in frecords: ws.append([r.tag, r.bind_method, ..., r.concrete_m3, r.shuttering_m2])
    ws.append(["TOTAL", f"{len(frecords)} slabs", ..., f_conc, f_shut])   # bold totals
wb.save(output_xlsx)
''')
    bullet(doc, "openpyxl writes a Summary sheet (one line per floor + a grand total) plus one "
                "detailed sheet per floor. Each floor sheet ends with a bold TOTAL row for "
                "concrete and shuttering.")
    bullet(doc, "_floor_sheet_name() maps long titles to short, unique, Excel-safe tab names "
                "(e.g. 'Ground Floor', 'First Floor', 'Terrace', 'Bottom Level').")
    bullet(doc, "Alongside the .xlsx, a *_diagnostics.json captures per-floor counts (tags, bound, "
                "bound-inside, unbound, totals) used to judge accuracy.")

    doc.save(str(OUT))
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    build()
