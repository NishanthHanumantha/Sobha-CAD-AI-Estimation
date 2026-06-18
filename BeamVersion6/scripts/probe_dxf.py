"""Quick DXF probe for beam layers and blocks."""
import sys
from collections import Counter
import ezdxf

path = sys.argv[1] if len(sys.argv) > 1 else r"data reference/Beam Test/BT_GC_1.dxf"
doc = ezdxf.readfile(path)

print("DXF version:", doc.dxfversion)
print("Modelspace entities:", len(list(doc.modelspace())))

def explore_block(name, depth=0, max_depth=3):
    if depth > max_depth:
        return
    try:
        b = doc.blocks.get(name)
    except KeyError:
        return
    ents = list(b)
    layers = Counter(e.dxf.layer for e in ents)
    types = Counter(e.dxftype() for e in ents)
    indent = "  " * depth
    print(f"{indent}Block '{name}': {len(ents)} ents, types={dict(types)}")
    for layer, count in layers.most_common(8):
        print(f"{indent}  layer {layer}: {count}")
    for e in ents:
        if e.dxftype() == "INSERT":
            explore_block(e.dxf.name, depth + 1, max_depth)

explore_block("first floor", 0, 4)

print("\n--- Blocks with beam layers ---")
for b in doc.blocks:
    layers = set(e.dxf.layer for e in b)
    beam_layers = [l for l in layers if "BEAM" in l.upper() or "STR" in l.upper()]
    if beam_layers:
        print(f"Block {b.name}: {len(list(b))} ents, layers: {beam_layers[:10]}")

print("\n--- Title / beam label text ---")
for b in doc.blocks:
    for e in b:
        if e.dxftype() in ("TEXT", "MTEXT"):
            t = (e.dxf.text if e.dxftype() == "TEXT" else e.text).upper()
            if any(k in t for k in ("B(", "BEAM", "FLOOR", "PLAN", "GC", "GROUND")):
                print(f"  {b.name} layer={e.dxf.layer}: {t[:100]}")
