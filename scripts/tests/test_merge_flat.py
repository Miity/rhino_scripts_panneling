# -*- coding: utf-8 -*-
"""Check of pattern/MergeFlat in Rhino 8:
DOTNET_ROLL_FORWARD=Major "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <this file>
The result is written to test_merge_flat.txt next to it."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
out = open(os.path.join(HERE, "test_merge_flat.txt"), "w")
try:
    import Rhino
    from Rhino.Geometry import AreaMassProperties, Brep, Circle, ArcCurve, Plane, Point3d, Polyline, PolylineCurve
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pattern"))
    sys.modules.pop("MergeFlat", None)
    import MergeFlat as M

    TOL = 0.001

    def poly(*pts):
        pl = Polyline()
        for x, y in pts + (pts[0],):
            pl.Add(x, y, 0)
        return PolylineCurve(pl)

    def rect(x0, y0, x1, y1):
        return poly((x0, y0), (x1, y0), (x1, y1), (x0, y1))

    def flat(*curves):
        return list(Brep.CreatePlanarBreps(list(curves), TOL))[0]

    def merge(*breps):
        return M.merge([f for b in breps for f in b.Faces], 5.0, TOL)

    def area(b):
        return AreaMassProperties.Compute(b).Area

    # 1. two rectangles, the seam bulges 2 mm on one side; corners 0.05 off; the gap is covered
    made, found, worst = merge(flat(rect(0, 0, 100, 100)),
                               flat(poly((100.05, 0), (200, 0), (200, 100), (100.05, 100), (102, 50))))
    assert len(made) == 1 and len(found) == 1 and abs(worst - 0.05) < 1e-6, (len(made), len(found), worst)
    assert abs(area(made[0]) - 20000) < 1, area(made[0])
    # 2. T-joint: one long side on two short ones
    made, found, worst = merge(flat(rect(0, 0, 100, 200)), flat(rect(100, 0, 200, 120)), flat(rect(100, 120, 200, 200)))
    assert len(made) == 1 and len(found) == 3 and abs(area(made[0]) - 40000) < 1, (len(made), len(found))
    # 3. a hole inside a piece stays
    hole = ArcCurve(Circle(Plane.WorldXY, Point3d(50, 50, 0), 10))
    made, found, worst = merge(flat(rect(0, 0, 100, 100), hole), flat(rect(100, 0, 200, 100)))
    assert len(made) == 1 and made[0].Loops.Count == 2
    # 4. too far apart → refused
    assert not isinstance(merge(flat(rect(0, 0, 100, 100)), flat(rect(110, 0, 200, 100))), tuple)
    # 5. a side that ends on an arc
    import math
    import Rhino.Geometry as rg
    half = rg.PolyCurve()
    half.Append(rg.Line(Point3d(100, 100, 0), Point3d(100, 0, 0)))
    half.Append(rg.Arc(Point3d(100, 0, 0), Point3d(150, 50, 0), Point3d(100, 100, 0)))
    made, found, worst = merge(flat(rect(0, 0, 99.9, 100)), flat(half))
    assert len(made) == 1 and abs(area(made[0]) - (10000 + math.pi * 1250)) < 20, area(made[0])
    # 6. run: layer, groups, originals hidden / deleted
    doc = Rhino.RhinoDoc.CreateHeadless(None)
    try:
        for delete in (False, True):
            g = doc.Groups.Add()
            at = doc.CreateDefaultAttributes()
            at.AddToGroup(g)
            ids = [doc.Objects.AddBrep(flat(rect(0, 0, 100, 100)), at), doc.Objects.AddBrep(flat(rect(100, 0, 190, 100)), at)]
            new, text = M.run(doc, ids, 5.0, delete)
            assert len(new) == 1, text
            assert list(doc.Objects.FindId(new[0]).Attributes.GetGroupList() or []) == ([g] if delete else [])
            old = [doc.Objects.FindId(i) for i in ids]
            assert all(o is None or o.IsDeleted for o in old) if delete else all(o.IsHidden for o in old)
    finally:
        doc.Dispose()
    # 7. the user's real layout, if the file is there
    path = os.path.expanduser("~/Desktop/t1.3dm")
    if os.path.exists(path):
        f = Rhino.FileIO.File3dm.Read(path)
        breps = [o.Geometry for o in f.Objects if isinstance(o.Geometry, Brep)]
        breps = [b for b in breps if area(b) < 600000]  # without an already merged surface
        out.write("t1: %d pieces\n" % len(breps))
        if len(breps) == 7:
            made, found, worst = merge(*breps)
            assert len(made) == 1 and len(found) == 6 and abs(area(made[0]) - 1612426.7) < 5, (len(found), area(made[0]))
            out.write("t1: seams %d corner gap %.3f area %.1f\n" % (len(found), worst, area(made[0])))
    out.write("OK\n")
except Exception:
    out.write(traceback.format_exc())
out.close()
