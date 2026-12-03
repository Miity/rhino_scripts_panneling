# -*- coding: utf-8 -*-
"""Check of pattern/SquishAdd: the added part must land where SquishJoined of everything puts it. In Rhino 8:
DOTNET_ROLL_FORWARD=Major "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <this file>
The result is written to test_squish_add.txt next to it."""
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
out = open(os.path.join(HERE, "test_squish_add.txt"), "w")
try:
    import Rhino
    import scriptcontext as sc
    from Rhino.Geometry import Brep, Curve, Plane, Point3d, Polyline, Squisher, Transform, Vector3d
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pattern"))
    for m in ("SquishAdd", "SquishJoined", "MergeFlat"):
        sys.modules.pop(m, None)
    import SquishAdd as A
    import SquishJoined as S
    import MergeFlat as M

    def face(*pts):
        pl = Polyline()
        for p in pts + (pts[0],):
            pl.Add(Point3d(*p))
        return Brep.CreatePlanarBreps(pl.ToNurbsCurve(), 0.001)[0]

    def corners(b):
        return [v.Location for v in b.Vertices]

    def outl(b):
        return Curve.JoinCurves(b.DuplicateNakedEdgeCurves(True, False))[0]

    def off(b, true):
        """how far the outline of b is from the outline of true, both ways"""
        p, q = outl(b), outl(true)
        return max(x.PointAt(x.ClosestPoint(y.PointAt(t))[1]).DistanceTo(y.PointAt(t))
                   for x, y in ((p, q), (q, p)) for t in y.DivideByCount(100, True))

    # A lies flat, B goes up from its right side, the new part C goes down from its front side y = 0 (not symmetric)
    a = face((0, 0, 0), (1000, 0, 0), (1000, 620, 0), (80, 560, 0))
    b = face((1000, 0, 0), (1000, 620, 0), (1300, 600, 250), (1300, 40, 250))
    whole = face((0, 0, 0), (1000, 0, 0), (930, -220, -200), (150, -330, -300))
    part = face((200, 0, 0), (650, 0, 0), (600, -110, -100), (330, -220, -200))  # on a part of the side only

    def case(name, c, flip, merge, curve, hide, limit):
        doc = Rhino.RhinoDoc.CreateHeadless(None)
        doc.ModelUnitSystem = Rhino.UnitSystem.Millimeters
        doc.ModelAbsoluteTolerance = 0.001
        old_doc = sc.doc
        sc.doc = doc
        try:
            c = c.DuplicateBrep()
            if flip:
                c.Flip()
            ia, ib, ic = [doc.Objects.AddBrep(g) for g in (a, b, c)]
            new, lines = S.run(doc, [ia, ib, ic], Point3d(0, -5000, 0))
            fa, fb, fc = [doc.Objects.FindId(i).Geometry.DuplicateBrep() for i in new]
            doc.Objects.Delete(new[2], True)
            panel = new[0]
            if merge:
                r, text = M.run(doc, new[:2], 5.0, False)
                assert len(r) == 1, text
                panel = r[0]
            if curve:
                panel = doc.Objects.AddCurve(outl(doc.Objects.FindId(panel).Geometry))
            if hide:
                doc.Objects.Hide(ia, True)
                doc.Objects.Hide(ib, True)
            # click: near the side common with C (the middle of C's nearest edge, 15 mm off)
            mids = [e.PointAtNormalizedLength(0.5) for e in fc.Edges]
            p = outl(fa)
            mid = min(mids, key=lambda q: q.DistanceTo(p.PointAt(p.ClosestPoint(q)[1])))
            opts = dict(S.DEFAULTS)
            if hide:
                assert A.prepare(doc, [ic], panel, None, opts) == A.NONE
            else:  # automatic: the same place without a click
                start = time.time()
                r = A.prepare(doc, [ic], panel, None, opts)
                assert isinstance(r, tuple), r
                d = off(r[0][0], fc)
                out.write(u"%s, automatic: off %.3f, %.1f s, scores %s\n" % (
                    name, d, time.time() - start, " ".join("%.3f" % f[0] for f in r[2][:4])))
                assert d < limit, d
            r = A.prepare(doc, [ic], panel, mid + Vector3d(12, 9, 0), opts)
            assert isinstance(r, tuple), r
            flats, attrs, found = r
            ids = A.add(doc, panel, flats, attrs)
            d = off(flats[0], fc)
            out.write(u"%s: off %.3f gap %.3f scores %s\n" % (
                name, d, found[0][-1], " ".join("%.3f" % f[0] for f in found[:4])))
            assert Squisher.Is2dPatternSquished(doc.Objects.FindId(ids[0]).Geometry), "Squish link lost"
            if hide:  # no neighbour: one of the candidates is right
                best = 1e9
                for f in found:
                    g = flats[0].DuplicateBrep()
                    g.Transform(f[1] * found[0][1].TryGetInverse()[1])
                    best = min(best, off(g, fc))
                assert not found[0][5] and best < limit, best
            else:
                assert found[0][5] and d < limit, d
        finally:
            sc.doc = old_doc
            doc.Dispose()

    case("whole side", whole, False, False, False, False, 1.0)
    case("normal flipped", whole, True, False, False, False, 1.0)
    case("merged panel", whole, False, True, False, False, 1.0)
    case("merged curve, flipped", whole, True, True, True, False, 1.0)
    case("part of the side", part, False, False, False, False, 1.0)
    case("part of the side, merged curve", part, True, True, True, False, 1.0)
    case("no neighbour", whole, True, False, False, True, 1.5)
    out.write("OK\n")
except Exception:
    out.write(traceback.format_exc())
out.close()
