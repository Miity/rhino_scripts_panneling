# -*- coding: utf-8 -*-
"""Prepare outside cuts and unique, separate internal lines from panel linework.

Run in Rhino 6/7/8 with _EditPythonScript or _ScriptEditor. Step 1: select
coplanar curves of any kind, no need to turn them into polylines (panels, seam strips,
loose edges, duplicates are fine; the areas are worked out on polyline copies, 0.1 mm /
5 degrees, curves/CrvToPolyline.py as a module, the curves themselves are not changed); every area they enclose counts as a panel, and each separate
group of touching areas becomes its own panel. Step 2: select what belongs on ``int``
(Enter = nothing). Step 3: select what belongs on ``ink`` (Enter = every other
visible curve and text; objects already on ``int`` stay there, also when selected in step 1; their count is printed). Only curves inside the panels (texts by their
centre) are used in steps 2 and 3; a curve reaching past the cut contour goes
trimmed at it (the part outside the panel is dropped);
everything else is left untouched. Panels are hidden after success and can be restored with
Rhino's _Show command. Geometry goes 1:1 (nothing is cleaned or smoothed): a contour or inner
line that runs along one selected curve is that curve itself or its part (a NURBS stays a NURBS,
nothing turned into a polyline); only a line put together from several selected curves is a
polyline (count printed); a micro
zigzag / spike that breaks the contour stops the script (FindZigzags fixes it,
Preflight shows them on the cutting file). Each panel becomes one outside loop on ``cut``; every
other edge goes once, touching pieces joined into one curve, to ``int`` if
any panel line is picked in step 2, otherwise to ``ink``. Steps 2 and 3 move
the selected objects as they are (no copy). Each outside must be a simple loop
(panels touching at a single point are rejected).

The script creates internal lines first and the outside loops last. The order
in which a plotter cuts layers must still be set in the plotter software.
"""

import math
import os
import sys

try:
    import Rhino
    import System
    import rhinoscriptsyntax as rs
    import scriptcontext as sc
    for folder in ("markup", "curves"):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), folder))
    import TextToCurves
    import TrimOutsidePanel
    import CrvToPolyline
except ImportError:
    Rhino = System = rs = sc = TextToCurves = TrimOutsidePanel = CrvToPolyline = None


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def along(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t)


def parameter(p, a, b):
    d = sub(b, a)
    return dot(sub(p, a), d) / dot(d, d)


def point_segment_distance(p, a, b):
    return dist(p, along(a, b, max(0.0, min(1.0, parameter(p, a, b)))))


def signed_area(poly):
    return 0.5 * sum(cross(poly[i], poly[(i + 1) % len(poly)])
                     for i in range(len(poly)))


def strips(poly):
    """Edges of a polygon by horizontal strips: a point is tested only against the edges at its height."""
    n = len(poly)
    y0 = min(p[1] for p in poly)
    height = (max(p[1] for p in poly) - y0) / n or 1.0
    rows = [[] for _ in range(n)]
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        for k in range(*row_range(min(a[1], b[1]), max(a[1], b[1]), (y0, height, rows))):
            rows[k].append((a, b))
    return y0, height, rows


def row_range(low, high, prepared):
    y0, height, rows = prepared
    return (max(0, int(math.floor((low - y0) / height))),
            min(len(rows), int(math.floor((high - y0) / height)) + 1))


def edges_at(poly, y, prepared=None, pad=0.0):
    """Edges of poly that may reach height y (± pad); every edge when it is not prepared by strips."""
    if prepared is None:
        return [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]
    rows = prepared[2]
    return [edge for k in range(*row_range(y - pad, y + pad, prepared)) for edge in rows[k]]


def inside(p, poly, prepared=None):
    """Even-odd point containment; callers keep p away from the boundary."""
    hit = False
    x, y = p
    for a, b in edges_at(poly, y, prepared):
        if (a[1] > y) != (b[1] > y):
            x_cross = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x_cross > x:
                hit = not hit
    return hit


def unique_parameters(values, length, tol):
    values = sorted(max(0.0, min(1.0, value)) for value in values)
    out = []
    for value in values:
        if not out or (value - out[-1]) * length > tol:
            out.append(value)
    if out:
        out[0], out[-1] = 0.0, 1.0
    return out


def box(points, pad=0.0):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def overlap(p, q):
    return p[0] <= q[2] and q[0] <= p[2] and p[1] <= q[3] and q[1] <= p[3]


class Grid(object):
    """Boxes in square cells: only boxes sharing a cell are compared (instead of every pair)."""

    def __init__(self, boxes, size):
        self.boxes, self.size, self.cells = boxes, size, {}
        for index, b in enumerate(boxes):
            for key in self.keys(b):
                self.cells.setdefault(key, []).append(index)

    def keys(self, b):
        s = self.size
        return [(x, y) for x in range(int(math.floor(b[0] / s)), int(math.floor(b[2] / s)) + 1)
                for y in range(int(math.floor(b[1] / s)), int(math.floor(b[3] / s)) + 1)]

    def near(self, b):
        """Indices of the boxes overlapping box b."""
        found = set()
        for key in self.keys(b):
            found.update(self.cells.get(key, ()))
        return [i for i in found if overlap(b, self.boxes[i])]


def segment_grid(segments, tol):
    lengths = [dist(a, b) for a, b in segments] or [1.0]
    # Mean length, but long lines do not fill thousands of cells.
    size = max(sum(lengths) / len(lengths), max(lengths) / 64.0, 10 * tol)
    return Grid([box(s, tol) for s in segments], size)


def split_segments(segments, tol):
    """Split at crossings, T junctions and collinear overlap endpoints."""
    cuts = [[0.0, 1.0] for segment in segments]
    grid = segment_grid(segments, tol)
    for i in range(len(segments)):
        a, b = segments[i]
        r = sub(b, a)
        lr = dist(a, b)
        for j in sorted(grid.near(grid.boxes[i])):
            if j <= i:
                continue
            c, d = segments[j]
            s = sub(d, c)
            ls = dist(c, d)
            den = cross(r, s)
            if abs(den) <= tol * lr * ls / max(lr, ls):
                if abs(cross(sub(c, a), r)) > tol * lr:
                    continue
                for point in (c, d):
                    t = parameter(point, a, b)
                    if -tol / lr <= t <= 1.0 + tol / lr:
                        cuts[i].append(t)
                for point in (a, b):
                    u = parameter(point, c, d)
                    if -tol / ls <= u <= 1.0 + tol / ls:
                        cuts[j].append(u)
            else:
                ac = sub(c, a)
                t = cross(ac, s) / den
                u = cross(ac, r) / den
                if (-tol / lr <= t <= 1.0 + tol / lr and
                        -tol / ls <= u <= 1.0 + tol / ls):
                    cuts[i].append(t)
                    cuts[j].append(u)
    pieces = []
    for index, (a, b) in enumerate(segments):
        ts = unique_parameters(cuts[index], dist(a, b), tol)
        for k in range(len(ts) - 1):
            p, q = along(a, b, ts[k]), along(a, b, ts[k + 1])
            if dist(p, q) > tol:
                pieces.append((p, q))
    return pieces


def canonical_edges(pieces, tol):
    """Share one node for coincident points and one edge for overlaps."""
    nodes = []
    cells = {}  # cell of size tol -> node ids: a point within tol is in its cell or a neighbour

    def node_id(point):
        x, y = int(math.floor(point[0] / tol)), int(math.floor(point[1] / tol))
        found = [i for dx in (-1, 0, 1) for dy in (-1, 0, 1) for i in cells.get((x + dx, y + dy), ())
                 if dist(point, nodes[i]) <= tol]
        if found:
            return min(found)  # the first node made, as a scan in order would find
        nodes.append(point)
        cells.setdefault((x, y), []).append(len(nodes) - 1)
        return len(nodes) - 1

    edges = {}
    for a, b in pieces:
        i, j = node_id(a), node_id(b)
        if i != j:
            key = (min(i, j), max(i, j))
            edges[key] = True
    return nodes, sorted(edges)


def faces(nodes, edges, tol):
    """Bounded faces of the planar line graph as CCW point lists, and the
    nodes left after trimming dangling ends."""
    adjacency = {}
    for i, j in edges:
        adjacency.setdefault(i, set()).add(j)
        adjacency.setdefault(j, set()).add(i)
    # Dangling ends enclose nothing.
    loose = [i for i in adjacency if len(adjacency[i]) < 2]
    while loose:
        i = loose.pop()
        for j in adjacency.pop(i, ()):
            adjacency[j].discard(i)
            if len(adjacency[j]) == 1:
                loose.append(j)
    order = {}
    for i, around in adjacency.items():
        order[i] = sorted(around, key=lambda j: math.atan2(nodes[j][1] - nodes[i][1],
                                                           nodes[j][0] - nodes[i][0]))
    seen = set()
    out = []
    for i in order:
        for j in order[i]:
            if (i, j) in seen:
                continue
            face = []
            u, v = i, j
            while (u, v) not in seen:
                seen.add((u, v))
                face.append(nodes[u])
                around = order[v]
                u, v = v, around[(around.index(u) - 1) % len(around)]
            if signed_area(face) > tol * tol:
                out.append(face)
    return out, set(adjacency)


def occupancy_sides(a, b, polygons, faces, grid, segments, tol):
    length = dist(a, b)
    if length <= 2 * tol:
        raise Broken(u"A segment too short relative to the document tolerance.")
    middle = along(a, b, 0.5)
    # The offset must stay inside the nearest open face of the linework;
    # only lines nearer than the edge length can make the step shorter.
    nearest = None
    for index in grid.near(box([middle], length)):
        c, d = segments[index]
        distance = point_segment_distance(middle, c, d)
        if distance > tol and (nearest is None or distance < nearest):
            nearest = distance
    # Lines nearer than tol are one line (canonical_edges), so the step is at least tol / 4; it is not
    # compared with tol itself: the neighbours sharing an end are length / 2 away, and a short smooth
    # segment (0.3 mm at tol 0.05) must not be an error.
    step = 0.25 * min(length, nearest if nearest is not None else length)
    normal = (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)
    left = (middle[0] + normal[0] * step, middle[1] + normal[1] * step)
    right = (middle[0] - normal[0] * step, middle[1] - normal[1] * step)
    return (any(inside(left, polygons[i], faces.strips[i]) for i in faces.near(box([left]))),
            any(inside(right, polygons[i], faces.strips[i]) for i in faces.near(box([right]))))


def face_grid(polygons, pad=0.0):
    """Grid of the faces: a point is tested only against the faces whose box holds it."""
    boxes = [box(poly, pad) for poly in polygons]
    grid = Grid(boxes, max(max(b[2] - b[0], b[3] - b[1]) for b in boxes) / 8.0)
    grid.strips = [strips(poly) for poly in polygons]
    return grid


def classify(nodes, edges, polygons, segments, tol, closed_nodes):
    outside, internal = [], []
    grid, faces = segment_grid(segments, tol), face_grid(polygons)
    for i, j in edges:
        if i not in closed_nodes or j not in closed_nodes:
            # A dangling piece bounds nothing, so it is never an outside edge.
            internal.append((i, j))
            continue
        in_left, in_right = occupancy_sides(nodes[i], nodes[j], polygons, faces, grid, segments, tol)
        if in_left != in_right:
            outside.append((i, j))
        elif in_left:
            internal.append((i, j))
        else:
            raise Broken(u"Could not determine the segment role.")
    return outside, internal


class Broken(ValueError):
    """The contour does not come together: a micro zigzag / spike can be the cause (FindZigzags hint)."""


def trace_boundary_loops(nodes, edges):
    adjacency = {}
    for i, j in edges:
        adjacency.setdefault(i, []).append(j)
        adjacency.setdefault(j, []).append(i)
    if not edges or any(len(neighbors) != 2 for neighbors in adjacency.values()):
        raise Broken(u"The outer contour has a gap or an ambiguous connection.")
    unseen = set(adjacency)
    loops = []
    while unseen:
        start = min(unseen)
        loop = [start]
        previous = None
        current = start
        while True:
            neighbors = adjacency[current]
            nxt = neighbors[0] if neighbors[0] != previous else neighbors[1]
            if nxt == start:
                break
            if nxt in loop:
                raise Broken(u"The outer contour touches itself.")
            loop.append(nxt)
            previous, current = current, nxt
        unseen.difference_update(loop)
        loops.append(loop)
    return loops


def prepare(segments, tol):
    """Return (nodes, one closed loop of node ids per panel, unique internal edges, faces)."""
    nodes, edges = canonical_edges(split_segments(segments, tol), tol)
    polygons, closed_nodes = faces(nodes, edges, tol)
    if not polygons:
        raise ValueError(u"The lines do not form any closed contour.")
    outside, internal = classify(nodes, edges, polygons, segments, tol, closed_nodes)
    # Every enclosed area is a face, so each outside loop is a separate panel.
    loops = trace_boundary_loops(nodes, outside)  # every node kept: no simplifying here
    return nodes, loops, internal, polygons


DUPLICATE_MM = 0.5  # copies closer than this are one cut line
CLEAN_MM = 0.05  # points closer than this are one node (lines meeting); longer noise is an error, FindZigzags fixes it


def unique_polylines(ids):
    """Polylines of the selection, keeping one of each near-duplicate group."""
    gap = DUPLICATE_MM * Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters,
                                                   sc.doc.ModelUnitSystem)
    curves = []
    for object_id in ids:
        curve = CrvToPolyline.polyline_copy(rs.coercecurve(object_id))
        ok, polyline = curve.TryGetPolyline() if curve is not None else (False, None)
        if not ok or polyline is None:
            raise ValueError(u"The selection contains a curve that could not be turned into a polyline.")
        curves.append((polyline.Count, curve, polyline))
    kept = []
    # ponytail: pairwise check, fine for hundreds of curves.
    for _, curve, polyline in sorted(curves, key=lambda item: item[0]):
        ends = (curve.PointAtStart, curve.PointAtEnd)
        if not any(abs(curve.GetLength() - other.GetLength()) <= 2 * gap and
                   min(ends[0].DistanceTo(other.PointAtStart) + ends[1].DistanceTo(other.PointAtEnd),
                       ends[0].DistanceTo(other.PointAtEnd) + ends[1].DistanceTo(other.PointAtStart)) <= gap and
                   Rhino.Geometry.Curve.GetDistancesBetweenCurves(curve, other, gap * 0.01)[1] <= gap
                   for other, _ in kept):
            kept.append((curve, polyline))
    return [list(polyline) for _, polyline in kept]


def get_plane_and_segments(ids, tol):
    chains = unique_polylines(ids)
    ok, plane = Rhino.Geometry.Plane.FitPlaneToPoints([p for chain in chains for p in chain])
    if ok != Rhino.Geometry.PlaneFitResult.Success:
        raise ValueError(u"Could not determine the plane of the shapes.")
    segments = []
    for chain in chains:
        flat = []
        for point in chain:
            vector = point - plane.Origin
            if abs(vector * plane.ZAxis) > tol:
                raise ValueError(u"The selected shapes do not lie in one plane.")
            flat.append((vector * plane.XAxis, vector * plane.YAxis))
        segments.extend((a, b) for a, b in zip(flat, flat[1:]) if a != b)  # as they are: no merging here
    return plane, segments


def point_covered(p, polygons, tol, faces=None):
    """True if p is inside a panel or on its boundary (faces: face_grid(polygons, tol), else every face is tried)."""
    for i in (range(len(polygons)) if faces is None else faces.near(box([p]))):
        prepared = None if faces is None else faces.strips[i]
        if inside(p, polygons[i], prepared):
            return True
        if any(point_segment_distance(p, a, b) <= tol for a, b in edges_at(polygons[i], p[1], prepared, tol)):
            return True
    return False


def curve_samples(curve):
    ok, polyline = curve.TryGetPolyline()
    if ok and polyline is not None:
        points = list(polyline)
        mids = [(points[i] + points[i + 1]) * 0.5 for i in range(len(points) - 1)]
        return points + mids
    params = curve.DivideByCount(20, True)
    return [curve.PointAt(t) for t in params] if params else []


def only_inside(ids, plane, polygons, tol):
    """Keep curves lying in the panel plane that are inside the panels at least in part
    (the part past the cut contour is trimmed later: off_contour, curves/TrimOutsidePanel.py).

    Texts and other annotations count by the centre of their bounding box.
    """
    keep = []
    faces = face_grid(polygons, tol)
    for object_id in ids:
        curve = rs.coercecurve(object_id)
        if curve is not None:
            points = curve_samples(curve)
        else:
            box = rs.coercegeometry(object_id).GetBoundingBox(True)
            points = [box.Center] if box.IsValid else []
        if (points and all(abs((p - plane.Origin) * plane.ZAxis) <= tol for p in points) and
                any(point_covered(((p - plane.Origin) * plane.XAxis, (p - plane.Origin) * plane.YAxis),
                                  polygons, tol, faces) for p in points)):
            keep.append(object_id)
    return keep


def as_curves(ids):
    """Texts become letter curves (markup/TextToCurves.py: the cutter needs curves); other objects stay."""
    out = []
    for object_id in ids:
        out.extend(TextToCurves.convert(object_id) or [object_id])
    return out


def off_contour(object_id, contours, plane, tol):
    """Replace a curve by its parts inside a cut contour and not along it (same layer, groups, attributes).

    A line lying under the contour would be a second line there; a part past the contour is
    off the panel (a D reinforcement reaching over the edge) — nothing to draw or cut there.
    Returns the new ids, [object_id] when the whole curve stays, [] when nothing is left
    (a curve with no part inside a panel is not touched).
    """
    curve = rs.coercecurve(object_id)
    if curve is None:
        return [object_id]
    found = TrimOutsidePanel.pieces(curve, contours, plane, tol)
    keep = [piece for piece, where in found if where == TrimOutsidePanel.IN]
    if len(keep) == len(found):
        return [object_id]
    if not keep and any(where == TrimOutsidePanel.OUT for _, where in found):
        return []  # only touches a panel from outside: left as it is
    return TrimOutsidePanel.replace(object_id, keep, tol)


MARKS = 4 | 512  # rs.filter.curve | rs.filter.annotation: lines and texts
NOTCH = "Notch"  # UserText of a notch (pattern/Notches.py): stays on its layer, never a panel line


def main():
    ids = rs.GetObjects(u"Step 1: select panel lines (curves, seam strips)", rs.filter.curve,
                        preselect=True, select=False)
    ids = [i for i in ids or [] if not rs.GetUserText(i, NOTCH)]  # notches are already on INK / INT
    # Already on int (layer names ignore case: INT is int): never panel lines, left as they are.
    on_int = [i for i in ids if rs.ObjectLayer(i).lower() == "int"]
    if on_int:
        ids = [i for i in ids if i not in on_int]
        print(u"Step 1: already on int, not panel lines, left as they are: {0}.".format(len(on_int)))
    if not ids:
        return
    tol = max(sc.doc.ModelAbsoluteTolerance,
              CLEAN_MM * Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, sc.doc.ModelUnitSystem))
    try:
        plane, segments = get_plane_and_segments(ids, tol)
        nodes, loops, internal, polygons = prepare(segments, tol)
    except ValueError as error:
        print(u"Cut layout not created: {0}{1}".format(error, (
            u" A micro zigzag / spike on a panel line breaks the contour: FindZigzags (Analysis) finds and fixes it; "
            u"nothing here changes your geometry.") if isinstance(error, Broken) else u""))
        return

    panel_ids = set(ids)
    picked_int = rs.GetObjects(
        u"Step 2: select lines for int (Enter - none; panel lines here - its inner lines go to int)",
        MARKS, preselect=False, select=False) or []
    # Inner panel edges follow the panel lines: int only when picked in step 2.
    edge_layer = "int" if panel_ids.intersection(picked_int) else "ink"
    to_int = only_inside([i for i in picked_int if i not in panel_ids], plane, polygons, tol)
    to_ink = rs.GetObjects(u"Step 3: select lines for ink (Enter - everything left in the panels)",
                           MARKS, preselect=False, select=False)
    if not to_ink:
        to_ink = rs.ObjectsByType(MARKS, select=False, state=1) or []
    to_int = [i for i in to_int if not rs.GetUserText(i, NOTCH)]
    taken = panel_ids.union(to_int)
    to_ink = only_inside([i for i in to_ink if i not in taken and not rs.GetUserText(i, NOTCH)], plane, polygons, tol)
    # Already on int (layer names ignore case: INT is int) — left as they are.
    kept_int = [i for i in to_ink if rs.ObjectLayer(i).lower() == "int"]
    to_ink = [i for i in to_ink if i not in kept_int]
    if kept_int:
        print(u"Already on int, left as they are: {0}.".format(len(kept_int)))

    if not rs.IsLayer("int"):
        rs.AddLayer("int")
    for name in ("cut", "ink"):
        if not rs.IsLayer(name):
            rs.AddLayer(name)

    def world(index):
        x, y = nodes[index]
        return plane.PointAt(x, y)

    inputs = [c for c in (rs.coercecurve(i) for i in ids) if c is not None]
    # A selected curve may be that far from its polyline copy the lines are rebuilt from.
    near = tol + CrvToPolyline.TOL_MM * Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, sc.doc.ModelUnitSystem)
    boxes = []
    for c in inputs:
        b = c.GetBoundingBox(True)
        b.Inflate(2 * near)
        boxes.append(b)
    all_polylines = all(c.TryGetPolyline()[0] for c in inputs)

    rebuilt = []  # lines put together from several curves, at least one not a polyline

    def along(c, curve):
        if c is None or abs(c.GetLength() - curve.GetLength()) > 10 * near:
            return False
        gap = Rhino.Geometry.Curve.GetDistancesBetweenCurves(c, curve, tol)  # (ok, max distance, ...)
        return gap[0] and gap[1] <= 2 * near

    def original(curve):
        """The selected curve this rebuilt polyline runs along, or the part of it, as it is (a NURBS stays a NURBS):
        geometry 1:1. A line put together from several selected curves stays the rebuilt polyline."""
        b = curve.GetBoundingBox(True)
        # A curve running along c (or its part) lies in c's box: the others are not tried.
        candidates = [c for c, cb in zip(inputs, boxes) if cb.Contains(b.Min) and cb.Contains(b.Max)]
        for c in candidates:
            if c.IsClosed == curve.IsClosed and along(c, curve):
                return c.DuplicateCurve()
        if not curve.IsClosed:
            for c in candidates:
                ok_a, a = c.ClosestPoint(curve.PointAtStart, near)
                ok_b, b = c.ClosestPoint(curve.PointAtEnd, near)
                if ok_a and ok_b and a != b:
                    for part in (c.Trim(min(a, b), max(a, b)), c.Trim(max(a, b), min(a, b)) if c.IsClosed else None):
                        if along(part, curve):
                            return part
        if not all_polylines:
            rebuilt.append(curve)
        return curve

    created = []
    try:
        # Each shared edge once; touching pieces are joined so arcs stay one curve.
        lines = [Rhino.Geometry.LineCurve(world(i), world(j)) for i, j in internal]
        for curve in Rhino.Geometry.Curve.JoinCurves(lines, tol) if lines else []:
            object_id = sc.doc.Objects.AddCurve(original(curve))
            if object_id == System.Guid.Empty:
                raise RuntimeError(u"Could not add an inner line.")
            rs.ObjectLayer(object_id, edge_layer)
            created.append(object_id)
        edge_count = len(created)
        for loop in loops:
            perimeter = [world(index) for index in loop]
            perimeter.append(perimeter[0])
            object_id = sc.doc.Objects.AddCurve(original(Rhino.Geometry.PolylineCurve(perimeter)))
            if object_id == System.Guid.Empty:
                raise RuntimeError(u"Could not add the outer polyline.")
            rs.ObjectLayer(object_id, "cut")
            created.append(object_id)
    except Exception as error:
        for object_id in created:
            rs.DeleteObject(object_id)
        print(u"Cut layout not created: {0}".format(error))
        return
    contours = [rs.coercecurve(i) for i in created[edge_count:]]
    trimmed = []

    def trim(ids_):
        out = []
        for i in as_curves(ids_):
            new = off_contour(i, contours, plane, near)
            if new != [i] and not rs.IsObject(i):
                trimmed.append(i)
            out.extend(new)
        return out

    to_int, to_ink = trim(to_int), trim(to_ink)
    for object_id in to_int:
        rs.ObjectLayer(object_id, "int")
    for object_id in to_ink:
        rs.ObjectLayer(object_id, "ink")
    created.extend(to_int + to_ink)
    # Keep editable sources without leaving their duplicate edges visible.
    rs.HideObjects(ids)
    rs.UnselectAllObjects()
    rs.SelectObjects(created)
    sc.doc.Views.Redraw()
    print(u"Done: panels (contours on cut): {3}, inner panel lines on {4}: {0}, "
          u"moved to int: {1}, to ink: {2}. "
          u"Source shapes hidden; result selected for Export Selected."
          .format(edge_count, len(to_int), len(to_ink), len(loops), edge_layer))
    if rebuilt:
        print(u"Lines put together from several selected curves, made as polylines ({0} mm from the curves): {1}."
              .format(CrvToPolyline.TOL_MM, len(rebuilt)))
    if trimmed:
        print(u"Lines trimmed at the cut contour (the part outside a panel / along the contour dropped): {0}.".format(len(trimmed)))


def _self_check():
    def rectangle(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    def pick(segments, tol):
        nodes, loops, internal, _ = prepare(segments, tol)
        return [[nodes[i] for i in loop] for loop in loops], internal

    def corners(loop):
        """Real corners of a loop (it keeps the nodes on its straight runs too)."""
        return sum(1 for k in range(len(loop))
                   if abs(cross(sub(loop[k], loop[k - 1]), sub(loop[(k + 1) % len(loop)], loop[k]))) > 1e-9)

    def closed(*polys):
        return [(poly[i], poly[(i + 1) % len(poly)]) for poly in polys
                for i in range(len(poly))]

    (loop,), internal = pick(closed(rectangle(0, 0, 10, 10),
                             rectangle(10, 0, 20, 10)), 1e-6)
    assert corners(loop) == 4 and len(internal) == 1
    assert abs(signed_area(loop)) == 200
    (loop,), internal = pick(closed(rectangle(0, 0, 10, 10),
                             rectangle(10, 0, 20, 5),
                             rectangle(10, 5, 20, 10)), 1e-6)
    assert corners(loop) == 4 and len(internal) == 3
    (loop,), internal = pick(closed(rectangle(0, 0, 10, 10),
                             rectangle(0, 0, 10, 10)), 1e-6)
    assert corners(loop) == 4 and not internal
    # Enclosed gap: its edges go to int with the shared edges.
    (loop,), internal = pick(closed(
        rectangle(0, 0, 30, 10), rectangle(0, 10, 10, 20),
        rectangle(20, 10, 30, 20), rectangle(0, 20, 30, 30)), 1e-6)
    assert corners(loop) == 4 and len(internal) == 8
    # Seam strips as loose lines, notched corners, duplicate panel edges.
    panel = closed(rectangle(0, 0, 10, 10))
    strips = [((0, 0), (0, -1)), ((0, -1), (10, -1)), ((10, -1), (10, 0)),
              ((10, 0), (11, 0)), ((11, 0), (11, 10)), ((11, 10), (10, 10))]
    (loop,), internal = pick(panel + panel + strips, 1e-6)
    assert corners(loop) == 6  # notch at (10, 0)
    assert abs(signed_area(loop)) == 120
    assert len(internal) == 2  # panel edges under the two strips
    # A dangling line inside the panel is internal.
    (loop,), internal = pick(panel + [((2, 2), (5, 5))], 1e-6)
    assert corners(loop) == 4 and len(internal) == 1
    # A line crossing the edge by a hair leaves a tiny stub outside: still fine.
    (loop,), internal = pick(panel + [((5, 5), (10.000003, 5))], 1e-6)
    assert corners(loop) == 4 and abs(signed_area(loop)) == 100
    frame, _ = faces(*(canonical_edges(split_segments(closed(
        rectangle(0, 0, 30, 10), rectangle(0, 10, 10, 20),
        rectangle(20, 10, 30, 20), rectangle(0, 20, 30, 30)), 1e-6), 1e-6) + (1e-6,)))
    assert point_covered((5, 15), frame, 1e-6)       # inside a panel
    assert point_covered((10, 15), frame, 1e-6)      # on a shared edge
    assert point_covered((15, 15), frame, 1e-6)      # enclosed gap counts as panel
    assert not point_covered((40, 5), frame, 1e-6)   # outside
    # A micro step (1.5 tolerances) at a corner of the cut line is not merged away: an error (FindZigzags fixes it).
    chain = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 1.5e-6), (0, 0)]
    try:
        pick(list(zip(chain, chain[1:])), 1e-6)
    except ValueError:
        pass
    else:
        raise AssertionError("a micro step was accepted")
    # A back-and-forth zigzag inside the node tolerance (steps of 0.02 at tol 0.05) is one node: one loop.
    zig = [(10, 10), (10.02, 10.02), (10.01, 10.0), (10.03, 10.01), (10.02, 10.0), (10, 10)]
    chain = [(0, 0), (10, 0)] + zig + [(0, 10), (0, 0)]
    segments = list(zip(chain, chain[1:])) + list(zip([(5, 0)] + chain[1:7], chain[1:7]))
    (loop,), _ = pick(segments, 0.05)
    assert corners(loop) == 4
    # A short smooth segment (0.3 at tol 0.05, t1.3dm) is no error: neighbours sharing its ends do not limit it.
    chain = [(0, 0), (100, 0), (100, 50), (50.3, 50.01), (50, 50), (0, 49), (0, 0)]
    (loop,), _ = pick(list(zip(chain, chain[1:])), 0.05)
    # Separate panels: one loop each.
    loops, internal = pick(closed(rectangle(0, 0, 10, 10), rectangle(20, 0, 30, 10)), 1e-6)
    assert len(loops) == 2 and not internal
    for bad in ([((0, 0), (10, 0)), ((10, 0), (10, 10))],
                closed(rectangle(0, 0, 10, 10), rectangle(10, 10, 20, 20))):
        try:
            prepare(bad, 1e-6)
        except ValueError:
            pass
        else:
            raise AssertionError("bad input was accepted")
    print("self-check ok")


if __name__ == "__main__":
    if Rhino is None:
        _self_check()
    else:
        main()
