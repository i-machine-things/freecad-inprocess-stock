# SPDX-License-Identifier: LGPL-2.1-or-later
"""The stock left after CAM operations, as a clean solid.

How removal is modelled
-----------------------
A cutter removes everything its body passes through. For each operation:

1. The toolpath is split into depth levels. Flat moves give exact levels. In a
   2.5D operation a ramp or helix counts at the flat level just above it; in a
   3D operation sloped moves are cut into pieces no taller than ZStep and each
   piece counts at a level at or above its highest point.
2. At each level, the 2D area the tool sweeps is the level's moves buffered by
   the tool radius (shapely/GEOS).
3. The tool body's radius above its tip is read from the tool bit's solid and
   stepped into bands. Each band uses the smallest radius the body has anywhere
   above that height, so necked tools and thread mills never over-cut the model.
4. The swept areas, raised by each band's height, are stacked in Z and cut from
   the job's stock. Round boundaries are fitted back to arcs, so tool-radius
   walls come out as cylinders.

Every approximation leaves material in rather than taking it out (within
FIT_TOL). Rapid moves (G0) are not counted as cutting.
"""

import bisect
import math
import time

import FreeCAD
import Part

EPS = 1e-3  # mm: depth comparisons
MARGIN = 1.0  # mm: removal solids reach this far above the stock
SPLIT_FRACTION = 0.3  # sloped share of cutting length that makes an operation 3D
MAX_BANDS = 8  # tool profile bands per operation
PROFILE_SAMPLES = 64
CHORD = 0.005  # mm: toolpath arcs become polylines this close to the arc
QUAD_SEGS = 16  # segments per quarter circle when buffering
FIT_TOL = 0.01  # mm: boundaries fitted to arcs and lines within this
SLIVER = 0.025  # mm: gaps narrower than twice this between passes are closed

LINES = {"G0", "G00", "G1", "G01"}
ARCS = {"G2", "G02", "G3", "G03"}
RAPIDS = {"G0", "G00"}
CYCLES = {"G73", "G81", "G82", "G83", "G84", "G85", "G86", "G89"}


def _shapely():
    try:
        import shapely
    except ImportError:
        raise RuntimeError(
            "In-process Stock needs the Python package 'shapely' "
            "(FreeCAD ships it with BIM's IfcOpenShell)"
        ) from None
    return shapely


# --------------------------------------------------------------------------- job and operations


def is_job(obj):
    import Path.Main.Job as PathJob

    return isinstance(getattr(obj, "Proxy", None), PathJob.ObjectJob)


def find_job(obj):
    if is_job(obj):
        return obj
    from PathScripts import PathUtils

    return PathUtils.findParentJob(obj)


def _chain(op):
    """op, then the operations it dresses up, down to the base operation."""
    while op is not None:
        yield op
        base = getattr(op, "Base", None)
        op = base if isinstance(base, FreeCAD.DocumentObject) else None


def operations(source):
    """(job, [operations]): the job's active operations, in order, up to and including
    `source` when it is an operation (or a dressup, or an operation under a dressup)."""
    import Path.Dressup.Utils as PathDressup

    job = find_job(source)
    if job is None:
        raise ValueError("%s is not a CAM job or operation" % source.Label)
    ops = []
    found = source is job
    for op in job.Operations.Group:
        if getattr(PathDressup.baseOp(op), "Active", True):
            ops.append(op)
        if source in _chain(op):
            found = True
            break
    if not found:
        raise ValueError("%s is not in the operations of %s" % (source.Label, job.Label))
    return job, ops


def _frame(op):
    """The operation's work plane: its path is stored in this frame."""
    try:
        from Path.Base.Util import workplaneForOp
    except ImportError:  # before FreeCAD 26.3 every operation cuts along Z
        return FreeCAD.Placement()
    return workplaneForOp(op)


# --------------------------------------------------------------------------- tool profile


def _radius_at(shape, h):
    r = 0.0
    for w in shape.slice(FreeCAD.Vector(0, 0, 1), h):
        bb = w.BoundBox
        r = max(r, bb.XMax, -bb.XMin, bb.YMax, -bb.YMin)
    return r


def tool_bands(tool, height, tolerance):
    """[(h, r)], tolerance used: from height h above its tip up, the tool body is at
    least r wide, for heights up to `height`. Read from the tool bit's solid (tip at
    the origin, pointing down -Z). Each radius is the smallest the body has at or
    above that height, so the bands never claim more than the tool can remove."""
    shape = tool.Shape.copy()
    shape.Placement = FreeCAD.Placement()
    height = max(min(height, shape.BoundBox.ZMax - 0.01), 0.01)
    n = PROFILE_SAMPLES
    hs = [max(height * (i / n) ** 2, 0.005) for i in range(n + 1)]  # dense near the tip
    rs = [_radius_at(shape, h) for h in hs]
    for i in range(n - 1, -1, -1):
        rs[i] = min(rs[i], rs[i + 1])
    while True:
        bands = []
        for h, r in zip(hs, rs):
            if not bands or r > bands[-1][1] + tolerance:
                bands.append((h if bands else 0.0, r))
        if len(bands) <= MAX_BANDS:
            break
        tolerance *= 1.5
    return [(h, r) for h, r in bands if r > 2 * CHORD], tolerance


# --------------------------------------------------------------------------- toolpath pieces


class _Piece:
    """One cutting move (or drill cycle) with explicit start and end."""

    __slots__ = ("start", "end", "name", "center", "top", "sloped", "length")

    def __init__(self, start, end, name, length, center=None):
        self.start, self.end, self.name, self.length, self.center = start, end, name, length, center
        self.top = max(start.z, end.z)
        self.sloped = abs(end.z - start.z) > 1e-6


def _pieces(path, high):
    """Cutting moves of `path` as pieces (rapids are skipped)."""
    pos = FreeCAD.Vector(0, 0, high)
    for cmd in path.Commands:
        name = cmd.Name.upper()
        p = cmd.Parameters
        if name == "G91":
            raise ValueError("incremental (G91) toolpaths are not supported")
        if name in LINES or name in ARCS:
            end = FreeCAD.Vector(p.get("X", pos.x), p.get("Y", pos.y), p.get("Z", pos.z))
            if name in ARCS:
                c = FreeCAD.Vector(pos.x + p.get("I", 0.0), pos.y + p.get("J", 0.0), 0)
                length = max((end - pos).Length, math.hypot(pos.x - c.x, pos.y - c.y))
                yield _Piece(pos, end, name, length, c)  # length: only weighs 2.5D vs 3D
            elif name not in RAPIDS:
                yield _Piece(pos, end, name, (end - pos).Length)
            pos = end
        elif name in CYCLES:
            x, y = p.get("X", pos.x), p.get("Y", pos.y)
            bottom = FreeCAD.Vector(x, y, p["Z"])
            yield _Piece(bottom, bottom, name, 0.0)  # counts at the hole bottom
            pos = FreeCAD.Vector(x, y, max(pos.z, p.get("R", pos.z)))


def _split(piece, zstep):
    """A sloped straight move cut into pieces no taller than zstep."""
    dz = abs(piece.end.z - piece.start.z)
    if piece.name not in ("G1", "G01") or dz <= zstep:
        return [piece]
    n = int(math.ceil(dz / zstep))
    out, a = [], piece.start
    for s in range(1, n + 1):
        b = piece.start + (piece.end - piece.start) * (s / n)
        out.append(_Piece(a, b, "G1", piece.length / n))
        a = b
    return out


def _arc_points(pc):
    """XY points along an arc move, after its start, within CHORD of the arc."""
    s, e, c = pc.start, pc.end, pc.center
    r = math.hypot(s.x - c.x, s.y - c.y)
    a0 = math.atan2(s.y - c.y, s.x - c.x)
    a1 = math.atan2(e.y - c.y, e.x - c.x)
    ccw = pc.name in ("G3", "G03")
    da = (a1 - a0) % (2 * math.pi) if ccw else -((a0 - a1) % (2 * math.pi))
    if abs(da) < 1e-9:
        da = 2 * math.pi if ccw else -2 * math.pi
    step = 2 * math.acos(max(-1.0, 1 - CHORD / r)) if r > CHORD else math.pi
    n = max(1, int(math.ceil(abs(da) / step)))
    pts = [(c.x + r * math.cos(a0 + da * i / n), c.y + r * math.sin(a0 + da * i / n)) for i in range(1, n)]
    return pts + [(e.x, e.y)]


def _polylines(pieces):
    """Pieces as continuous XY polylines, plus the drill cycle points."""
    lines, points, cur, pos = [], [], None, None
    for pc in pieces:
        if pc.name in CYCLES:
            points.append((pc.end.x, pc.end.y))
            pos = None
            continue
        if pos is None or (pc.start - pos).Length > 1e-6:
            if cur:
                lines.append(cur)
            cur = [(pc.start.x, pc.start.y)]
        if pc.center is not None:
            cur.extend(_arc_points(pc))
        else:
            cur.append((pc.end.x, pc.end.y))
        pos = pc.end
    if cur:
        lines.append(cur)
    return lines, points


def _swept(lines, points, r):
    """Region a tool of radius r sweeps along `lines` and at `points`. Buffer
    polygons are inscribed in the true circles, so this never over-claims."""
    from shapely.geometry import MultiLineString, MultiPoint

    shapely = _shapely()
    rr = r - CHORD
    parts = []
    if lines:
        parts.append(MultiLineString(lines).buffer(rr, quad_segs=QUAD_SEGS))
    if points:
        parts.append(MultiPoint(points).buffer(rr, quad_segs=QUAD_SEGS))
    return shapely.union_all(parts) if parts else None


def _union(regions):
    regions = [r for r in regions if r is not None and not r.is_empty]
    if len(regions) < 2:
        return regions[0] if regions else None
    return _shapely().union_all(regions)


# --------------------------------------------------------------------------- polygons to faces


def _circle(a, b, c):
    """Center and radius of the circle through three XY points, or None if collinear."""
    d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]))
    if abs(d) < 1e-12:
        return None
    sa, sb, sc = a[0] ** 2 + a[1] ** 2, b[0] ** 2 + b[1] ** 2, c[0] ** 2 + c[1] ** 2
    ux = (sa * (b[1] - c[1]) + sb * (c[1] - a[1]) + sc * (a[1] - b[1])) / d
    uy = (sa * (c[0] - b[0]) + sb * (a[0] - c[0]) + sc * (b[0] - a[0])) / d
    return (ux, uy), math.hypot(a[0] - ux, a[1] - uy)


def _fits_arc(pts, i, k):
    if k - i < 3:
        return None
    circle = _circle(pts[i], pts[(i + k) // 2], pts[k])
    if circle is None or circle[1] > 1e4:
        return None
    (cx, cy), r = circle
    turn = None
    for j in range(i, k + 1):
        if abs(math.hypot(pts[j][0] - cx, pts[j][1] - cy) - r) > FIT_TOL:
            return None
        if j < k:  # the arc must also stay close to each polygon edge
            half = math.hypot(pts[j + 1][0] - pts[j][0], pts[j + 1][1] - pts[j][1]) / 2
            if half >= r or r - math.sqrt(r * r - half * half) > FIT_TOL:
                return None
    for j in range(i, k - 1):  # one turning direction: no S-bends
        (x0, y0), (x1, y1), (x2, y2) = pts[j], pts[j + 1], pts[j + 2]
        cross = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
        if abs(cross) > 1e-12:
            if turn is None:
                turn = cross > 0
            elif turn != (cross > 0):
                return None
    return circle


def _fits_line(pts, i, k):
    (x0, y0), (x1, y1) = pts[i], pts[k]
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 1e-9:
        return False
    along = 0.0
    for j in range(i + 1, k):
        dx, dy = pts[j][0] - x0, pts[j][1] - y0
        if abs((x1 - x0) * dy - (y1 - y0) * dx) / length > FIT_TOL:
            return False
        t = ((x1 - x0) * dx + (y1 - y0) * dy) / length
        if t < along - FIT_TOL or t > length + FIT_TOL:  # no spikes doubling back
            return False
        along = max(along, t)
    return True


def _ring_wire(coords):
    """A closed ring of points as a wire of arcs and lines."""
    pts = [tuple(p) for p in coords]
    if pts[0] == pts[-1]:
        pts.pop()
    n = len(pts)
    # start at the sharpest corner so an arc is not split at the seam
    def turning(j):
        (x0, y0), (x1, y1), (x2, y2) = pts[j - 1], pts[j], pts[(j + 1) % n]
        a = math.atan2(y1 - y0, x1 - x0)
        b = math.atan2(y2 - y1, x2 - x1)
        return abs((b - a + math.pi) % (2 * math.pi) - math.pi)

    start = max(range(n), key=turning)
    pts = pts[start:] + pts[:start] + [pts[start]]
    v = [FreeCAD.Vector(x, y, 0) for x, y in pts]
    edges, i = [], 0
    while i < n:
        k = i + 1
        while k + 1 <= n and _fits_line(pts, i, k + 1):
            k += 1
        best_arc = None
        j = i + 3
        while j <= n and (j - i) < n and _fits_arc(pts, i, j):
            best_arc = j
            j += 1
        if best_arc is not None and best_arc > k:
            edges.append(Part.Arc(v[i], v[(i + best_arc) // 2], v[best_arc]).toShape())
            i = best_arc
        else:
            edges.append(Part.LineSegment(v[i], v[k]).toShape())
            i = k
    return Part.Wire(edges)


def _faces(region):
    """Part faces of a shapely region. Slivers between passes (narrower than
    2 * SLIVER) are closed, then the region shrinks by FIT_TOL so the fitted arcs
    and lines stay inside it."""
    region = region.buffer(SLIVER, quad_segs=QUAD_SEGS).buffer(-SLIVER - FIT_TOL, quad_segs=QUAD_SEGS)
    faces = []
    for poly in getattr(region, "geoms", [region]):
        if poly.geom_type != "Polygon" or poly.is_empty or poly.area < 1e-6:
            continue
        poly = poly.simplify(0)
        wires = [_ring_wire(poly.exterior.coords)] + [_ring_wire(r.coords) for r in poly.interiors]
        faces.append(Part.makeFace(wires, "Part::FaceMakerBullseye"))
    return faces


# --------------------------------------------------------------------------- per operation


class OpModel:
    """Swept regions of one operation, per tool band and depth level, in its frame."""

    def __init__(self, op, top, zstep, tolerance):
        import Path.Dressup.Utils as PathDressup

        self.op = op
        self.levels, self.bands, self.cum = [], [], []
        self.note = None
        tc = PathDressup.toolController(op)
        tool = getattr(tc, "Tool", None)
        if tool is None or getattr(tool, "Shape", None) is None or tool.Shape.isNull():
            self.note = "%s: skipped (no tool)" % op.Label
            return
        if not (op.Path and op.Path.Commands):
            self.note = "%s: skipped (no toolpath)" % op.Label
            return
        pieces = [
            pc for pc in _pieces(op.Path, top + 1000.0) if min(pc.start.z, pc.end.z) < top - EPS
        ]
        cutting = sum(pc.length for pc in pieces) or 1.0
        sloped = sum(pc.length for pc in pieces if pc.sloped)
        three_d = sloped / cutting >= SPLIT_FRACTION
        if three_d:
            pieces = [q for pc in pieces for q in (_split(pc, zstep) if pc.sloped else [pc])]

        flat = sorted({round(pc.top, 4) for pc in pieces if not pc.sloped})
        buckets = {z: [] for z in flat}
        for pc in pieces:
            if not pc.sloped:
                buckets[round(pc.top, 4)].append(pc)
                continue
            i = bisect.bisect_left(flat, pc.top - EPS)
            level = flat[i] if i < len(flat) else None
            if three_d:
                grid = round(math.ceil((pc.top - EPS) / zstep) * zstep, 4)
                if grid < top - EPS and (level is None or grid < level):
                    level = grid
            if level is not None:  # else: above every level, so it cuts nothing counted
                buckets.setdefault(level, []).append(pc)

        self.levels = sorted(buckets)
        if not self.levels:
            self.note = "%s: nothing below the stock top" % op.Label
            return
        self.bands, tol = tool_bands(tool, top - self.levels[0], tolerance)
        paths = [_polylines(buckets[level]) for level in self.levels]
        for h, r in self.bands:
            row, prev = [], None
            for level, (lines, points) in zip(self.levels, paths):
                if level + h < top:
                    prev = _union([prev, _swept(lines, points, r)])
                row.append(prev)
            self.cum.append(row)

        self.note = "%s: %s, %d levels, %d tool bands (%g mm), %s" % (
            op.Label,
            tool.Label,
            len(self.levels),
            len(self.bands),
            round(tol, 3),
            "3D, sloped moves on a %g mm grid" % zstep if three_d else "2.5D",
        )

    def region(self, z, k):
        """Swept region of band k at height z."""
        h = self.bands[k][0]
        i = bisect.bisect_right(self.levels, z - h + EPS) - 1
        return self.cum[k][i] if i >= 0 else None


def _stack(models, top):
    """Removal solids for operations sharing a frame: slabs stacked in Z, each the
    union of every band's region at that height (the regions only grow upward)."""
    events = sorted(
        {
            round(level + h, 4)
            for m in models
            for level in m.levels
            for h, _ in m.bands
            if level + h < top
        }
    )
    slabs, cur = [], None
    for z in events:
        region = _union([m.region(z, k) for m in models for k in range(len(m.bands))])
        if region is None:
            continue
        if cur and abs(region.area - cur[1].area) <= 1e-9 * max(region.area, 1.0):
            continue
        if cur:
            slabs.append((cur[0], z, cur[1]))
        cur = (z, region)
    if cur:
        slabs.append((cur[0], top + MARGIN, cur[1]))

    solids = []
    for z0, z1, region in slabs:
        faces = _faces(region)
        if not faces:
            continue
        comp = Part.makeCompound(faces)
        comp.translate(FreeCAD.Vector(0, 0, z0))
        solids.extend(comp.extrude(FreeCAD.Vector(0, 0, z1 - z0)).Solids)
    return solids


# --------------------------------------------------------------------------- result


class Result:
    def __init__(self, shape, notes, removed, seconds):
        self.shape, self.notes, self.removed, self.seconds = shape, notes, removed, seconds


def remaining_stock(source, zstep=0.5, tolerance=0.05):
    """The job's stock minus what its operations (up to `source`) remove."""
    _shapely()
    t0 = time.time()
    job, ops = operations(source)
    stock = job.Stock.Shape if job.Stock else None
    if stock is None or stock.isNull() or not stock.Solids:
        raise ValueError("%s has no stock solid" % job.Label)

    groups = []  # [frame, top, [OpModel]]: operations sharing a work plane
    notes = []
    for op in ops:
        frame = _frame(op)
        group = next((g for g in groups if g[0].isSame(frame, 1e-9)), None)
        if group is None:
            local = stock.copy()
            local.Placement = frame.inverse().multiply(local.Placement)
            group = [frame, local.BoundBox.ZMax, []]
            groups.append(group)
        model = OpModel(op, group[1], zstep, tolerance)
        notes.append(model.note)
        if model.bands:
            group[2].append(model)

    removal = []
    for frame, top, models in groups:
        for solid in _stack(models, top):
            solid.Placement = frame.multiply(solid.Placement)
            removal.append(solid)

    shape = stock.cut(removal) if removal else stock.copy()
    shape = shape.removeSplitter()
    if len(shape.Solids) == 1:
        shape = shape.Solids[0]
    elif shape.Solids:
        shape = Part.makeCompound(shape.Solids)
    return Result(shape, notes, stock.Volume - shape.Volume, time.time() - t0)
