# -*- coding: utf-8 -*-
"""Squish Add — a part added to the 3D model later, squished and put onto the layout that is already there.

Select the new 3D surfaces, the flat panel (surface or closed curve: a SquishJoined piece, a MergeFlat result, its
contour). The side the new part goes on is found by itself; no 3D neighbour — click near it (or option Click).
Only the new surfaces are squished (the options of SquishJoined, as last set there); the panel does not move or change.

Where exactly: a visible 3D surface with an edge common with the new one (within 1 mm) is the old neighbour. It is
squished in memory and tried on every side of the panel (clicked — on that one), inside it, in both
directions and all along it: where its outline lies best on the panel's, the new part follows it, on the other side of the common edge. So a short part on a
long side, and which end goes where, come from the 3D. No neighbour found — a click is asked for,
every edge of the new part is a candidate, the closest in length first, and its direction is not checked. Next goes through the other candidates.

The old 3D surfaces are only read. Several new surfaces are joined along their own common sides first (as SquishJoined).
The pieces keep the layer of their 3D surface and the Squish link; they join the panel's groups, except a group with
hidden objects (DupBorder of a group takes its hidden members too)."""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc
from Rhino.Geometry import AreaMassProperties, Brep, BoundingBox, Curve, Plane, Point3d, Transform, Vector3d

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "curves"))
for name in ("SquishJoined", "SplitCrvByAngle"):  # live Rhino keeps old module versions
    sys.modules.pop(name, None)
import SquishJoined as S
from SplitCrvByAngle import breaks, runs, segments

ANGLE = 30.0  # degrees: a sharper turn is a corner of the panel
STEP_MM = 2.0  # the neighbour is tried every STEP along the side (at most STEPS times), then finer
STEPS = 300
CAP_MM = 10.0  # a point of the neighbour further than this from the panel's outline counts as this far
SHORT = 0.98  # automatic: sides shorter than this part of the neighbour's edge are not tried


def panel_sides(outline, tol):
    """The sides of the closed outline, corner to corner"""
    segs = segments(outline, tol)
    sides = []
    for run in runs(segs, True, breaks(segs, True, ANGLE)):
        sides += list(Curve.JoinCurves(run, tol))
    return sides


def inner_sign(outline, crv, tol):
    """Which side of the line start → end of crv (SquishJoined.side) the inside of the outline is on"""
    mid = crv.PointAtNormalizedLength(0.5)
    tan = crv.TangentAt(crv.ClosestPoint(mid)[1])
    step = Vector3d(-tan.Y, tan.X, 0) * max(100 * tol, crv.GetLength() * 1e-3)
    left = outline.Contains(mid + step, Plane.WorldXY, tol) == Rhino.Geometry.PointContainment.Inside
    return 1 if left else -1


def put(q0, q1, centre, a, b, sign):
    """Transform taking the chord q0 q1 onto a b, the centre to the side sign of it (mirrored if needed)"""
    t = S.onto(q0, q1, a, b)
    if S.side(t * centre, a, b) != sign:
        t = Transform.Mirror(Plane(a, b - a, Vector3d.ZAxis)) * t
    return t


def stretch(crv, length, s):
    """(start, end) of a piece of crv that long, from s along it; longer than crv — centred on the chord"""
    if length >= crv.GetLength():
        return crv.PointAtStart, crv.PointAtEnd
    s = max(0.0, min(s, crv.GetLength() - length))
    return crv.PointAt(crv.LengthParameter(s)[1]), crv.PointAt(crv.LengthParameter(s + length)[1])


class Piece(object):
    """A squished face: flat brep, map 3D → 2D, sides in 3D, centre in 2D"""
    def __init__(self, face, opts, tol):
        self.sides = [e.DuplicateCurve() for e in face.Edges if e.GetLength() > 10 * tol]
        r = S.squish(face.Faces[0], S.params(opts))
        self.flat, self.to2d = r if r else (None, None)
        self.area = AreaMassProperties.Compute(face).Area
        self.centre = AreaMassProperties.Compute(self.flat).Centroid if r else None


def neighbours(doc, pieces, skip, opts, d, tol):
    """[(number of the new piece, 3D points of the common edge, old Piece, its edge)] — visible surfaces of the document
    with an edge along an edge of a new piece"""
    box = BoundingBox.Empty
    for p in pieces:
        for c in p.sides:
            box.Union(c.GetBoundingBox(True))
    box.Inflate(d)
    out = []
    es = Rhino.DocObjects.ObjectEnumeratorSettings()
    es.HiddenObjects = False
    es.VisibleFilter = True
    es.ObjectTypeFilter = (Rhino.DocObjects.ObjectType.Brep | Rhino.DocObjects.ObjectType.Surface
                           | Rhino.DocObjects.ObjectType.Extrusion)
    for obj in doc.Objects.GetObjectList(es):
        if obj.Id in skip or not BoundingBox.Intersection(box, obj.Geometry.GetBoundingBox(True)).IsValid:
            continue
        brep = Brep.TryConvertBrep(obj.Geometry)
        for f in (brep.Faces if brep else []):
            face = f.DuplicateFace(False)
            old, edges = None, [e.DuplicateCurve() for e in face.Edges if e.GetLength() > 10 * tol]
            for n, p in enumerate(pieces):
                for edge in edges:
                    for _, _, pts in S.common_sides([p.sides, [edge]], d):
                        old = old or Piece(face, opts, tol)
                        if old.flat:
                            out.append((n, pts, old, edge))
    return out


def fit_old(old, edge, outline, side, sign, click, k, tol):
    """[(score, Transform)] — the best place of the old piece along the side for each direction. Score (mm): the mean
    distance of its outline to the panel's, at most CAP_MM a point; click given — + a little for being far from it
    (decides between equally good places)."""
    q0, q1 = old.to2d(edge.PointAtStart), old.to2d(edge.PointAtEnd)
    length = edge.GetLength()
    rest = [old.to2d(p) for c in old.sides for p in S.along(c, 16)]
    room = side.GetLength() - length
    step = max(STEP_MM * k, room / STEPS)

    def score(s, first, cap):
        a, b = stretch(side, length, s)
        t = put(q0, q1, old.centre, a, b, sign) if first else put(q1, q0, old.centre, a, b, sign)
        ds = [min(cap, p.DistanceTo(outline.PointAt(outline.ClosestPoint(p)[1]))) for p in (t * q for q in rest)]
        far = 0.0
        if click is not None:
            far = click.DistanceTo(Point3d((a.X + b.X) / 2, (a.Y + b.Y) / 2, 0)) / side.GetLength()
        return sum(ds) / len(ds) / k + far * 1e-2, t

    out = []
    for first in (True, False):
        places = [m * step for m in range(int(room / step) + 1)] + [room] if room > tol else [0.0]
        wide = max(CAP_MM * k, 5 * step)
        best = min(places, key=lambda s: score(s, first, wide)[0])
        fine = step
        while room > tol and fine > 10 * tol:
            fine /= 4.0
            near = [min(room, max(0.0, best + m * fine)) for m in range(-4, 5)]
            best = min(near, key=lambda s: score(s, first, CAP_MM * k)[0])
        out.append(score(best, first, CAP_MM * k))
    return out


def candidates(doc, pieces, xf, skip, outline, click, opts):
    """[(score, Transform of the new pieces' layout, 2D points of the common edge, 3D edge length, length of the
    side, neighbour found)], the best first. click None — every side of the panel is tried (a neighbour is needed)."""
    tol = doc.ModelAbsoluteTolerance
    k = S.mm(doc)
    sides = panel_sides(outline, tol)
    if click is not None:
        sides = [min(sides, key=lambda c: c.PointAt(c.ClosestPoint(click)[1]).DistanceTo(click))]
    sides = [(c, inner_sign(outline, c, tol)) for c in sides]
    out = []
    for n, pts, old, edge in neighbours(doc, pieces, skip, opts, S.SIDE_MM * k, tol):
        length = sum(p.DistanceTo(q) for p, q in zip(pts, pts[1:]))
        for side, sign in sides:
            if click is None and side.GetLength() < SHORT * edge.GetLength():
                continue
            for score, t in fit_old(old, edge, outline, side, sign, click, k, tol):
                a, b = t * old.to2d(pts[0]), t * old.to2d(pts[-1])
                own = [xf[n] * pieces[n].to2d(p) for p in pts]
                inside = S.side(t * old.centre, a, b)
                move = put(own[0], own[-1], xf[n] * pieces[n].centre, a, b, -inside)
                out.append((score, move, [move * p for p in own], length, side.GetLength(), True))
    if not out and click is not None:
        side, sign = sides[0]
        for n, p in enumerate(pieces):
            for edge in p.sides:
                length = edge.GetLength()
                own = [xf[n] * p.to2d(q) for q in S.along(edge)]
                ok, u = side.ClosestPoint(click)
                at = side.GetLength(Rhino.Geometry.Interval(side.Domain.T0, u)) if u > side.Domain.T0 else 0.0
                a, b = stretch(side, length, 0.0 if at < side.GetLength() / 2 else side.GetLength())
                for x, y in ((a, b), (b, a)):
                    inside = sign if x is a else -sign
                    move = put(own[0], own[-1], xf[n] * p.centre, x, y, -inside)
                    flipped = move.Determinant < 0
                    out.append((abs(length - side.GetLength()) + (1e-3 * k if flipped else 0), move,
                                [move * q for q in own], length, side.GetLength(), False))
    return sorted(out, key=lambda c: c[0])


def outline_of(geometry, tol):
    """The closed outer outline of a flat surface / closed curve, or None"""
    if isinstance(geometry, Curve):
        crv = geometry.DuplicateCurve()
    else:
        brep = Brep.TryConvertBrep(geometry)
        if brep is None or brep.Faces.Count != 1:
            return None
        crv = brep.Faces[0].OuterLoop.To3dCurve()
    box = crv.GetBoundingBox(True)
    return crv if crv.IsClosed and box.Max.Z - box.Min.Z <= 10 * tol else None


NONE = u"no visible 3D neighbour with a common edge (within 1 mm)"


def prepare(doc, ids, panel_id, click, opts, placed=()):
    """click None — automatic; placed — pieces already put down (not neighbours). (flat breps in the first candidate's place, attributes, candidates) or a message. Nothing is added yet."""
    tol = doc.ModelAbsoluteTolerance
    outline = outline_of(doc.Objects.FindId(panel_id).Geometry, tol)
    if outline is None:
        return u"the panel must be one flat surface or a closed curve, parallel to world XY"
    z = outline.PointAtStart.Z
    outline.Translate(Vector3d(0, 0, -z))
    if click is not None:
        click = Point3d(click.X, click.Y, 0)
    pieces, attrs = [], []
    for i in ids:
        obj = doc.Objects.FindId(i)
        for f in Brep.TryConvertBrep(obj.Geometry).Faces:
            pieces.append(Piece(f.DuplicateFace(False), opts, tol))
            attrs.append(obj.Attributes)
    if not all(p.flat for p in pieces):
        return u"Squish failed (a closed surface needs SplitSeams=Yes in SquishJoined)"
    seams = S.common_sides([p.sides for p in pieces], S.SIDE_MM * S.mm(doc))
    xf, _ = S.layout([p.flat for p in pieces], [p.to2d for p in pieces], [p.area for p in pieces], seams)
    found = candidates(doc, pieces, xf, set(list(ids) + [panel_id] + list(placed)), outline, click, opts)
    if not found:
        return NONE if click is None else u"no edge to put on the side"
    up = Transform.Translation(Vector3d(0, 0, z))
    found = [(c[0], up * c[1]) + c[2:] + (max(p.DistanceTo(outline.PointAt(outline.ClosestPoint(p)[1])) for p in c[2]),)
             for c in found]
    for p, t in zip(pieces, xf):
        p.flat.Transform(found[0][1] * t)
    return [p.flat for p in pieces], attrs, found


def add(doc, panel_id, flats, attrs):
    """The pieces in the document: layer of their 3D surface, the panel's groups without hidden members"""
    groups = []
    for g in doc.Objects.FindId(panel_id).Attributes.GetGroupList() or []:
        if not any(o.IsHidden for o in doc.Groups.GroupMembers(g)):
            groups.append(g)
    if not groups and len(flats) > 1:
        groups = [doc.Groups.Add()]
    out = []
    for f, a in zip(flats, attrs):
        at = a.Duplicate()
        at.RemoveFromAllGroups()
        for g in groups:
            at.AddToGroup(g)
        out.append(doc.Objects.AddBrep(f, at))
    return out


def report(found, n, k):
    score, _, _, length, side, neighbour, gap = found[n]
    text = u"Squish Add: place %d of %d; common edge %.1f mm, side of the panel %.1f mm, gap along the edge up to " \
           u"%.2f mm" % (n + 1, len(found), length / k, side / k, gap / k)
    if not neighbour:
        text += u"\n  No 3D neighbour found (hidden?): check which edge and which end — Next"
    elif len(found) > 1 and n == 0 and found[1][0] - score < 0.25:
        text += u"\n  Another place fits about as well: check — Next / Click"
    if neighbour and score > 0.75 * CAP_MM:
        text += u"\n  WARNING: the old neighbour fits this panel badly — right panel? Next / Click"
    return text


HELP = u"""Select the new 3D surfaces (Enter), then the flat panel: the side is found by itself.
Click — point at the side instead; Next — the next possible place (other edge / end); Enter — done, Esc — nothing is added. Squish options — as last set in SquishJoined."""


def main():
    print(HELP)
    doc = sc.doc
    ids = rs.GetObjects(u"Select the new 3D surfaces, Enter — done", rs.filter.surface | rs.filter.polysurface,
                        preselect=True)
    if not ids:
        return
    ids = list(ids)
    rs.UnselectAllObjects()
    panel = rs.GetObject(u"Select the flat panel (surface or closed curve)", rs.filter.surface | rs.filter.polysurface | rs.filter.curve)
    if not panel:
        return
    if panel in ids:
        print(u"Squish Add: the panel is one of the new surfaces")
        return
    opts = dict(S.DEFAULTS)
    opts.update(sc.sticky.get(S.STICKY, {}))
    k = S.mm(doc)
    ask = u"Click near the side the new part goes on"
    r = prepare(doc, ids, panel, None, opts)
    if r == NONE:
        print(u"Squish Add: %s" % NONE)
        click = rs.GetPoint(ask)
        if not click:
            return
        r = prepare(doc, ids, panel, click, opts)
    if not isinstance(r, tuple):
        print(u"Squish Add: not done — %s" % r)
        return
    flats, attrs, found = r
    new = add(doc, panel, flats, attrs)
    n = 0
    while True:
        rs.UnselectAllObjects()
        rs.SelectObjects(new)
        doc.Views.Redraw()
        print(report(found, n, k))
        go = Rhino.Input.Custom.GetOption()
        go.SetCommandPrompt(u"Enter — done")
        go.AcceptNothing(True)
        i_next = go.AddOption("Next") if len(found) > 1 else -1
        go.AddOption("Click")
        got = go.Get()
        if got == Rhino.Input.GetResult.Nothing:
            return
        if got != Rhino.Input.GetResult.Option:
            for i in new:
                doc.Objects.Delete(i, True)
            doc.Views.Redraw()
            print(u"Squish Add: cancelled")
            return
        if go.OptionIndex() != i_next:
            click = rs.GetPoint(ask)
            r = prepare(doc, ids, panel, click, opts, new) if click else None
            if not isinstance(r, tuple):
                if r:
                    print(u"Squish Add: %s" % r)
                continue
            for i in new:
                doc.Objects.Delete(i, True)
            flats, attrs, found = r
            new = add(doc, panel, flats, attrs)
            n = 0
            continue
        m = (n + 1) % len(found)
        ok, back = found[n][1].TryGetInverse()
        new = [doc.Objects.Transform(i, found[m][1] * back, True) for i in new]
        n = m


if __name__ == "__main__":
    main()
