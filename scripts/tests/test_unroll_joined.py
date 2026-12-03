#! python 2
# -*- coding: utf-8 -*-
"""Check of pattern/UnrollJoined (every surface unrolled on its own, pieces joined along common sides) in Rhino 8:
DOTNET_ROLL_FORWARD=Major "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <this file>
The result is written to test_unroll_joined.txt next to it."""
import io
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
log = []
try:
    import Rhino
    import scriptcontext as sc
    from Rhino.Geometry import (AreaMassProperties, Arc, Brep, Curve, LineCurve, Point3d, Surface, Vector3d)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pattern"))
    for name in ("SquishJoined", "UnrollJoined"):  # live Rhino keeps old module versions
        sys.modules.pop(name, None)
    import UnrollJoined as U

    doc = Rhino.RhinoDoc.CreateHeadless(None)
    doc.ModelUnitSystem = Rhino.UnitSystem.Millimeters
    old = sc.doc
    sc.doc = doc
    try:
        att = Rhino.DocObjects.ObjectAttributes()
        att.LayerIndex = doc.Layers.Add("Cover", Rhino.Display.Color4f.Black.AsSystemColor())
        # a half tube cut in two halves + two flat ends, as in test_squish_joined
        arcs = [Arc(Point3d(x, -800, 0), Point3d(x, 0, 600), Point3d(x, 800, 0)).ToNurbsCurve() for x in (0, 1000, 2000)]
        halves = [Surface.CreateExtrusion(a, Vector3d(1000, 0, 0)).ToBrep() for a in arcs[:2]]
        poly = Brep.JoinBreps(halves, 0.01)[0]
        ends = [Brep.CreatePlanarBreps(Curve.JoinCurves([a, LineCurve(a.PointAtEnd, a.PointAtStart)])[0], 0.01)[0]
                for a in (arcs[0], arcs[2])]
        ends[1].Flip()
        ids = []
        for name, b in (("poly", poly), ("end0", ends[0]), ("end2", ends[1])):
            att.Name = name
            ids.append(doc.Objects.AddBrep(b, att))
        r = U.run(doc, ids, Point3d(0, -5000, 0), True)
        assert isinstance(r, tuple), r
        new, lines = r
        log.extend(lines)
        objs = [doc.Objects.FindId(i) for i in new]
        dots = [o for o in objs if isinstance(o.Geometry, Rhino.Geometry.TextDot)]
        pieces = [o for o in objs if o not in dots][:4]
        pieces = [o for o in objs if isinstance(o.Geometry, Brep)]
        assert len(pieces) == 4 and len(dots) == 4 + 4 + 2 + 2, (len(pieces), len(dots))
        assert all(o.Attributes.LayerIndex == att.LayerIndex for o in pieces), "layer"
        assert all(len(o.Attributes.GetGroupList() or []) == 1 for o in objs), "one group"
        assert all(abs(o.Geometry.GetBoundingBox(True).Max.Z) < 0.01 for o in pieces), "flat"
        assert all(abs(float(d.Geometry.Text)) < 0.5 for d in dots), [d.Geometry.Text for d in dots]
        assert u"3 joined" in lines[0], lines[0]
        outl = [Curve.JoinCurves(o.Geometry.DuplicateNakedEdgeCurves(True, False))[0] for o in pieces]
        for a in range(4):
            for b in range(a + 1, 4):
                x = Curve.CreateBooleanIntersection(outl[a], outl[b], 0.01)
                ov = sum(AreaMassProperties.Compute(c).Area for c in x) if x else 0.0
                assert ov < 0.005 * AreaMassProperties.Compute(outl[a]).Area, "pieces %d, %d overlap %.0f" % (a, b, ov)
        tube = [o for o in pieces if o.Attributes.Name == "poly"]
        bb = tube[0].Geometry.GetBoundingBox(True)
        bb.Union(tube[1].Geometry.GetBoundingBox(True))
        assert abs(bb.Max.X - bb.Min.X - 2000) < 1, "not along X: %.0f" % (bb.Max.X - bb.Min.X)
        cx = lambda n: [AreaMassProperties.Compute(o.Geometry).Centroid.X for o in pieces if o.Attributes.Name == n][0]
        assert cx("end0") < bb.Min.X + 1 and cx("end2") > bb.Max.X - 1, "ends swapped / turned"
        # a closed surface: a message
        cyl = Rhino.Geometry.Cylinder(Rhino.Geometry.Circle(Rhino.Geometry.Plane.WorldXY, 300), 800).ToNurbsSurface()
        r = U.run(doc, [doc.Objects.AddSurface(cyl, att)], Point3d(0, -30000, 0))
        assert not isinstance(r, tuple) and u"closed" in r, r
        log.append(r)
        # a doubly curved surface: a message or an approximation with the area difference printed
        bowl = Arc(Point3d(-300, 0, 0), Point3d(0, 0, 200), Point3d(300, 0, 0)).ToNurbsCurve()
        sph = Rhino.Geometry.RevSurface.Create(bowl, Rhino.Geometry.Line(Point3d(0, 0, 0), Point3d(0, 0, 1)),
                                              0.0, 2.0).ToBrep()
        r = U.run(doc, [doc.Objects.AddBrep(sph, att)], Point3d(0, -40000, 0))
        log.extend(r[1] if isinstance(r, tuple) else [r])
        log.append(u"OK")
    finally:
        sc.doc = old
        doc.Dispose()
except Exception:
    log.append(traceback.format_exc().decode("utf-8", "replace") if str is bytes else traceback.format_exc())
with io.open(os.path.join(HERE, "test_unroll_joined.txt"), "w", encoding="utf-8") as f:
    f.write(u"\n".join(log) + u"\n")
