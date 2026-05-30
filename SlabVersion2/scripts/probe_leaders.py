from pathlib import Path
import math
import ezdxf
from slab_dxf.viewport import _clean_text

doc = ezdxf.readfile(Path(__file__).resolve().parents[1] / "data reference/Slab/Slab-02.dxf")
msp = doc.modelspace()
# find S1 text
tags = []
for e in msp:
    if e.dxftype() not in ("TEXT", "MTEXT"):
        continue
    s = _clean_text(e.dxf.text if e.dxftype() == "TEXT" else e.text).strip().upper()
    if s != "S1":
        continue
    ins = e.dxf.insert
    tags.append((ins.x, ins.y))
print("S1 tags", len(tags))
leaders = []
for e in msp.query("LEADER"):
    verts = [(v[0], v[1]) for v in e.vertices]
    if len(verts) >= 2:
        leaders.append((e.dxf.handle, e.dxf.layer, verts[0], verts[-1]))
print("leaders", len(leaders))
for tx, ty in tags[:2]:
    best = None
    bd = 1e18
    for h, layer, v0, v1 in leaders:
        for role, (vx, vy) in [("start", v0), ("end", v1)]:
            d = math.hypot(vx - tx, vy - ty)
            if d < bd:
                bd = d
                best = (h, layer, role, vx, vy, v0, v1)
    print("tag", int(tx), int(ty), "nearest leader", bd / 1000, "m", best)
