"""
Reconstruct slab panels from an open framing-line network.

Some structural drawings do not draw slab panels as individual closed polylines.
Instead the slab/framing is a dense web of OPEN lines (e.g. on layer S_FRAMES),
and each enclosed region between those lines is a slab panel. The standard
closed-polyline extractor cannot see these panels.

This module nodes that line network and polygonises it into closed faces using
shapely, so each face becomes a candidate slab panel that the normal tag-binding
and measurement pipeline can consume. Geometry only - no LLM, no fabrication.

Enabled behind the --reconstruct-panels flag; requires `shapely`.
"""

from __future__ import annotations

from ezdxf.document import Drawing

from .geometry import Bounds, SlabPolygon

# Layers whose lines bound slab panels: an explicit framing web (S_FRAMES) or,
# failing that, the beam/floor-edge network that encloses each slab bay.
_FRAME_LAYER_TOKENS = ("FRAME", "SLAB", "BEAM", "FLOOR")
# Never treat these as boundary lines - they are text/annotation/columns/dims.
_FRAME_EXCLUDE_TOKENS = (
    "IDEN", "HATCH", "DIM", "TEXT", "ANNO", "NOS", "NO.", "DETL", "DETAIL",
    "SECTION", "COL", "SYMB", "LEADER", "TITLE",
)
# Plausible single-panel area window (m2). Larger faces are floor/zone outlines;
# smaller ones are slivers from line noise.
DEFAULT_MIN_PANEL_M2 = 0.5
DEFAULT_MAX_PANEL_M2 = 300.0


def detect_frame_layers(doc: Drawing) -> set[str]:
    """Layers that look like a slab framing-line web (by name)."""
    layers: set[str] = set()
    for layer in doc.layers:
        name = layer.dxf.name
        upper = name.upper()
        if any(tok in upper for tok in _FRAME_EXCLUDE_TOKENS):
            continue
        if any(tok in upper for tok in _FRAME_LAYER_TOKENS):
            layers.add(name)
    return layers


def _entity_segments(e) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    t = e.dxftype()
    if t == "LINE":
        s, en = e.dxf.start, e.dxf.end
        return [((s.x, s.y), (en.x, en.y))]
    if t == "LWPOLYLINE":
        pts = [(v[0], v[1]) for v in e.get_points("xy")]
    elif t == "POLYLINE":
        pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
    else:
        return []
    segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    closed = (e.closed if t == "LWPOLYLINE" else e.is_closed) if pts else False
    if closed and len(pts) > 2:
        segs.append((pts[-1], pts[0]))
    return segs


# Beam centerlines are often drawn as single lines that don't quite meet at
# joints. Snapping endpoints within this tolerance (mm) closes those gaps so
# the loops polygonise. Small relative to any real slab dimension.
DEFAULT_SNAP_TOL_MM = 50.0


def reconstruct_panels(
    doc: Drawing,
    bounds: Bounds,
    *,
    frame_layers: set[str] | None = None,
    min_area_m2: float = DEFAULT_MIN_PANEL_M2,
    max_area_m2: float = DEFAULT_MAX_PANEL_M2,
    snap_tol_mm: float = DEFAULT_SNAP_TOL_MM,
) -> list[SlabPolygon]:
    """Polygonise the framing-line web into slab-panel polygons.

    Returns SlabPolygon faces whose area is within [min_area_m2, max_area_m2]
    and whose centroid lies within ``bounds``. ``snap_tol_mm`` closes small
    gaps between line endpoints before polygonising. Raises a clear error if
    shapely is not installed.
    """
    try:
        from shapely.geometry import LineString
        from shapely.ops import polygonize, snap, unary_union
    except ImportError as ex:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "Panel reconstruction needs the 'shapely' package. Install it with "
            "`python -m pip install shapely`."
        ) from ex

    layers = frame_layers or detect_frame_layers(doc)
    if not layers:
        return []

    msp = doc.modelspace()
    segments = []
    for e in msp:
        if e.dxf.layer not in layers:
            continue
        for a, b in _entity_segments(e):
            if a == b:
                continue
            # Keep segments touching the region (cheap endpoint test).
            if not (
                bounds.contains(a[0], a[1], margin=50_000)
                or bounds.contains(b[0], b[1], margin=50_000)
            ):
                continue
            segments.append(LineString([a, b]))
    if not segments:
        return []

    merged = unary_union(segments)
    if snap_tol_mm > 0:
        # Self-snap nodes the network and welds near-touching endpoints.
        merged = unary_union(snap(merged, merged, snap_tol_mm))
    panels: list[SlabPolygon] = []
    for i, face in enumerate(polygonize(merged)):
        area_m2 = face.area / 1_000_000.0
        if area_m2 < min_area_m2 or area_m2 > max_area_m2:
            continue
        cx, cy = face.centroid.x, face.centroid.y
        if not bounds.contains(cx, cy, margin=10_000):
            continue
        pts = [(float(x), float(y)) for x, y in face.exterior.coords[:-1]]
        if len(pts) < 3:
            continue
        try:
            panels.append(SlabPolygon.from_points(f"panel{i}", "S_FRAMES_RECON", pts))
        except ValueError:
            continue
    return panels
