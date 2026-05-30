"""Quick probe for HATCH/LEADER on Slab-02.dxf."""
from pathlib import Path
import ezdxf
from collections import Counter

doc = ezdxf.readfile(Path(__file__).resolve().parents[1] / "data reference/Slab/Slab-02.dxf")
msp = doc.modelspace()

# HATCH
areas = []
for e in msp.query("HATCH"):
    try:
        paths = list(e.paths)
        for p in paths:
            verts = []
            if hasattr(p, "vertices"):
                verts = [(v[0], v[1]) for v in p.vertices]
            elif hasattr(p, "get_points"):
                verts = list(p.get_points())
            if len(verts) >= 3:
                area = abs(
                    sum(
                        verts[i][0] * verts[(i + 1) % len(verts)][1]
                        - verts[(i + 1) % len(verts)][0] * verts[i][1]
                        for i in range(len(verts))
                    )
                ) / 2e6
                areas.append((e.dxf.layer, area, len(verts)))
    except Exception as ex:
        pass
areas.sort(key=lambda x: -x[1])
print("HATCH top areas:", areas[:12])

# LEADER
for e in msp.query("LEADER")[:3]:
    print("LEADER layer", e.dxf.layer, "verts", len(e.vertices))

# MULTILEADER
for e in msp.query("MULTILEADER")[:2]:
    print("MLEADER", e.dxftype())
