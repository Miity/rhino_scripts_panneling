# -*- coding: utf-8 -*-
"""Merge Flat — flat surfaces laid side by side (e.g. by SquishJoined) → one flat surface by their outer line.

Every face is a piece, cut into sides at its corners (and where a corner of another piece touches it). Sides of two
pieces whose ends and middles meet within Gap are a seam and drop out; the sides left are the outer line. Ends that
meet there within Gap are moved to their midpoint; the rest of the outer line is not changed. Gaps / overlaps along
the seams are covered. Holes inside the pieces stay. The result has the layer and attributes of the biggest
piece; the originals are hidden (the result is in no group: DupBorder would take them with it) or deleted (its groups stay). Any of it fails — nothing is changed. Undo — Rhino's own (one step)."""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc
from Rhino.Geometry import AreaMassProperties, Brep, Curve
from Rhino.Geometry.Intersect import Intersection

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "curves"))
sys.modules.pop("SplitCrvByAngle", None)  # live Rhino keeps old module versions
from SplitCrvByAngle import breaks, runs, segments

STICKY = "MergeFlat"
GAP_MM = 5.0   # pieces this close along a side are joined there
ANGLE = 30.0   # degrees: a sharper turn is a corner of a piece


def pieces_to_sides(outlines, gap, tol):
    """[(piece number, side)]: every closed outline cut at its corners and where another piece's corner touches it"""
    sides = []
    for n, crv in enumerate(outlines):
        segs = segments(crv, tol)
        for run in runs(segs, True, breaks(segs, True, ANGLE)):
            joined = Curve.JoinCurves(run, tol)
            sides += [(n, c) for c in joined]
    corners = [(n, p) for n, c in sides if not c.IsClosed for p in (c.PointAtStart, c.PointAtEnd)]
    out = []
    for n, c in sides:
        ts = []
        for m, p in corners:
            ok, t = c.ClosestPoint(p, gap)
            if m != n and ok and min(c.PointAt(t).DistanceTo(q) for q in (c.PointAtStart, c.PointAtEnd)) > gap:
                if all(c.PointAt(t).DistanceTo(c.PointAt(u)) > gap for u in ts):
                    ts.append(t)
        out += [(n, p) for p in (c.Split(sorted(ts)) if ts else [c])]
    return out


def apart(a, b):
    """How far two sides are from each other: the biggest distance at their ends and along them"""
    if b.PointAtStart.DistanceTo(a.PointAtStart) + b.PointAtEnd.DistanceTo(a.PointAtEnd) > \
            b.PointAtEnd.DistanceTo(a.PointAtStart) + b.PointAtStart.DistanceTo(a.PointAtEnd):
        b = b.DuplicateCurve()
        b.Reverse()
    far = max(a.PointAtStart.DistanceTo(b.PointAtStart), a.PointAtEnd.DistanceTo(b.PointAtEnd))
    for k in range(1, 20):
        p = a.PointAtNormalizedLength(k / 20.0)
        far = max(far, p.DistanceTo(b.PointAt(b.ClosestPoint(p)[1])))
    return far


def seams(sides, gap):
    """[(distance, i, j)] of the sides that lie on each other, closest first, every side once"""
    found, used = [], set()
    for i, (n, a) in enumerate(sides):
        for j in range(i + 1, len(sides)):
            m, b = sides[j]
            if m == n or min(a.PointAtStart.DistanceTo(p) for p in (b.PointAtStart, b.PointAtEnd)) > gap:
                continue
            d = apart(a, b)
            if d <= gap:
                found.append((d, i, j))
    out = []
    for d, i, j in sorted(found):
        if i not in used and j not in used:
            used.update((i, j))
            out.append((d, i, j))
    return out


def set_end(crv, end, p):
    """crv with its start (0) / end (1) at p; an arc cannot be pulled — it becomes a NURBS curve"""
    if (crv.SetEndPoint(p) if end else crv.SetStartPoint(p)):
        return crv
    crv = crv.ToNurbsCurve()
    if end:
        crv.SetEndPoint(p)
    else:
        crv.SetStartPoint(p)
    return crv


def close(sides, gap, tol):
    """(closed loops of the outer sides, biggest distance between ends that were joined) or an error string"""
    loops = [c for c in sides if c.IsClosed]
    sides = [c.DuplicateCurve() for c in sides if not c.IsClosed]
    ends = [(k, e, c.PointAtEnd if e else c.PointAtStart) for k, c in enumerate(sides) for e in (0, 1)]
    pairs = sorted((ends[a][2].DistanceTo(ends[b][2]), a, b) for a in range(len(ends)) for b in range(a + 1, len(ends))
                   if ends[a][0] != ends[b][0])
    done, worst = set(), 0.0
    for d, a, b in pairs:
        if d > gap:
            break
        if a in done or b in done:
            continue
        done.update((a, b))
        worst = max(worst, d)
        if d > 0:
            middle = ends[a][2] + (ends[b][2] - ends[a][2]) * 0.5
            for k, e, _ in (ends[a], ends[b]):
                sides[k] = set_end(sides[k], e, middle)
    if len(done) < len(ends):
        return u"the outer line has open ends: pieces are further apart than Gap?"
    loops += list(Curve.JoinCurves(sides, tol) if sides else [])
    if not all(c.IsClosed for c in loops):
        return u"the outer line did not close"
    for c in loops:
        hits = Intersection.CurveSelf(c, tol)
        if hits is not None and hits.Count:
            return u"the outer line crosses itself: try a bigger Gap"
    return loops, worst


def tidy(crv, tol):
    """A clean polyline if everything is straight (no vertices left on a straight line where pieces met)"""
    ok, pl = crv.TryGetPolyline()
    if not ok:
        return crv
    pl.ReduceSegments(tol)
    return Rhino.Geometry.PolylineCurve(pl)


def merge(faces, gap, tol):
    """(flat breps, seams [(distance, i, j)], biggest distance between outer ends) or an error string"""
    if not all(f.IsPlanar(10 * tol) for f in faces):
        return u"a surface is not flat"
    sides = pieces_to_sides([f.OuterLoop.To3dCurve() for f in faces], gap, tol)
    found = seams(sides, gap)
    if not found:
        return u"no common sides: the pieces are further apart than Gap?"
    gone = set(k for _, i, j in found for k in (i, j))
    res = close([c for k, (_, c) in enumerate(sides) if k not in gone], gap, tol)
    if not isinstance(res, tuple):
        return res
    loops, worst = res
    loops = [tidy(c, tol) for c in loops]
    loops += [l.To3dCurve() for f in faces for l in f.Loops
              if l.LoopType == Rhino.Geometry.BrepLoopType.Inner]
    breps = list(Brep.CreatePlanarBreps(loops, tol) or [])
    if not breps:
        return u"no flat surface from the outer line: the pieces are not in one plane?"
    return breps, found, worst


def run(doc, ids, gap, delete=False):
    """Merges the surfaces ids; (new ids, message). new ids [] — nothing was changed."""
    tol = doc.ModelAbsoluteTolerance
    k = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, doc.ModelUnitSystem)
    breps = [Brep.TryConvertBrep(doc.Objects.FindId(i).Geometry) for i in ids]
    faces = [f for b in breps for f in b.Faces]
    if len(faces) < 2:
        return [], u"Merge Flat: select at least two surfaces"
    res = merge(faces, gap, tol)
    if not isinstance(res, tuple):
        return [], u"Merge Flat: not done — %s" % res
    made, found, worst = res
    areas = [AreaMassProperties.Compute(b).Area for b in breps]
    attrs = doc.Objects.FindId(ids[areas.index(max(areas))]).Attributes.Duplicate()
    if not delete:  # hidden originals keep their group: DupBorder of a group takes its hidden members too
        attrs.RemoveFromAllGroups()
    undo = doc.BeginUndoRecord(u"Merge Flat")
    try:
        new = [doc.Objects.AddBrep(b, attrs) for b in made]
        for i in ids:
            if delete:
                doc.Objects.Delete(i, True)
            else:
                doc.Objects.Hide(i, True)
    finally:
        doc.EndUndoRecord(undo)
    total = sum(AreaMassProperties.Compute(b).Area for b in made)
    text = u"Merge Flat: %d pieces → %d surface%s, %d seams; gap along a seam up to %.2f mm, at outer corners up to " \
           u"%.2f mm; area %+.2f %%; originals %s" % (
               len(faces), len(made), u"" if len(made) == 1 else u"s", len(found), max(f[0] for f in found) / k,
               worst / k, (total / sum(areas) - 1) * 100, u"deleted" if delete else u"hidden (Show brings them back)")
    if len(made) > 1:
        text += u"\n  WARNING: not one surface — some pieces do not meet within Gap"
    return new, text


HELP = u"""Select flat surfaces laid side by side, Enter: one surface by their outer line.
Gap — pieces this close (mm) along a side are joined there; Originals — Hide or Delete the selected surfaces."""


def select():
    """(ids, gap mm, delete) or None. Preselected objects still show the options."""
    gap = Rhino.Input.Custom.OptionDouble(sc.sticky.get(STICKY + "_gap", GAP_MM), 0.01, 100.0)
    delete = Rhino.Input.Custom.OptionToggle(sc.sticky.get(STICKY + "_delete", False), "Hide", "Delete")
    go = Rhino.Input.Custom.GetObject()
    go.SetCommandPrompt(u"Select the flat surfaces to merge, Enter — done")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.Surface | Rhino.DocObjects.ObjectType.PolysrfFilter
    go.SubObjectSelect = False
    go.GroupSelect = True
    go.AddOptionDouble("Gap", gap)
    go.AddOptionToggle("Originals", delete)
    go.EnableClearObjectsOnEntry(False)
    go.EnableUnselectObjectsOnExit(False)
    go.DeselectAllBeforePostSelect = False
    while True:
        got = go.GetMultiple(1, 0)
        if got == Rhino.Input.GetResult.Option:
            go.EnablePreSelect(False, True)
            go.AlreadySelectedObjectSelect = True
            continue
        if got != Rhino.Input.GetResult.Object:
            return None
        if go.ObjectsWerePreselected:  # once more, so that the options can be set; Enter goes on
            go.EnablePreSelect(False, True)
            go.AlreadySelectedObjectSelect = True
            continue
        break
    sc.sticky[STICKY + "_gap"] = gap.CurrentValue
    sc.sticky[STICKY + "_delete"] = delete.CurrentValue
    ids = []
    for ref in go.Objects():
        if ref.ObjectId not in ids:
            ids.append(ref.ObjectId)
    return ids, gap.CurrentValue, delete.CurrentValue


def main():
    print(HELP)
    got = select()
    if not got:
        return
    ids, gap, delete = got
    k = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, sc.doc.ModelUnitSystem)
    new, text = run(sc.doc, ids, gap * k, delete)
    if new:
        rs.UnselectAllObjects()
        rs.SelectObjects(new)
    sc.doc.Views.Redraw()
    print(text)


if __name__ == "__main__":
    main()
