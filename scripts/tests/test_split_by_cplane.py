# -*- coding: utf-8 -*-
"""Check of 3d/SplitByCPlane.split / main in Rhino 8:
DOTNET_ROLL_FORWARD=Major "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <this file>
The result is written to test_split_by_cplane.txt next to it."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
out = open(os.path.join(HERE, "test_split_by_cplane.txt"), "w")
try:
    from Rhino.Geometry import (BoundingBox, Circle, Cylinder, Extrusion, Line, LineCurve, ArcCurve, Mesh,
                                MeshingParameters, Plane, Point3d, Sphere, Vector3d)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "3d"))
    import SplitByCPlane as M

    TOL = 0.001
    flat = Plane.WorldXY
    flat.Origin = Point3d(0, 0, 5)
    tilted = Plane(Point3d(0, 0, 5), Vector3d(0.3, 0.2, 1.0))

    box = BoundingBox(Point3d(0, 0, 0), Point3d(10, 10, 10)).ToBrep()
    for plane in (flat, tilted):
        pieces = M.split(box, plane, TOL)
        assert len(pieces) == 2, len(pieces)
    heights = sorted(p.GetBoundingBox(True).Max.Z for p in M.split(box, flat, TOL))
    assert abs(heights[0] - 5) < 0.01 and abs(heights[1] - 10) < 0.01, heights
    assert len(M.split(Sphere(Point3d(0, 0, 5), 3).ToBrep(), flat, TOL)) == 2
    tube = Extrusion.Create(Circle(5).ToNurbsCurve(), 10, False)
    assert len(M.split(tube, flat, TOL)) == 2
    face = box.Faces[0].DuplicateFace(False)  # a single surface, vertical or flat
    far = Plane.WorldXY
    far.Origin = Point3d(0, 0, 50)
    assert M.split(box, far, TOL) == [] and M.split(face, far, TOL) == []

    line = LineCurve(Line(Point3d(0, 0, 0), Point3d(0, 0, 10)))
    assert len(M.split(line, flat, TOL)) == 2
    assert M.split(line, far, TOL) == []
    circle = ArcCurve(Circle(Plane(Point3d(0, 0, 5), Vector3d.XAxis, Vector3d.ZAxis), 3))
    assert len(M.split(circle, flat, TOL)) == 2

    mesh = Mesh.CreateFromBrep(box, MeshingParameters.Default)
    joined = Mesh()
    for m in mesh:
        joined.Append(m)
    joined.Vertices.CombineIdentical(True, True)
    parts = M.split(joined, flat, TOL)
    assert len(parts) == 2, len(parts)

    # the whole command in a headless document: layer and group kept, pieces selected, the original gone
    import Rhino
    import rhinoscriptsyntax as rs
    import scriptcontext as sc
    old = sc.doc
    doc = Rhino.RhinoDoc.CreateHeadless(None)
    try:
        sc.doc = doc
        oid = doc.Objects.AddBrep(box)
        rs.AddGroup("g")
        rs.AddObjectToGroup(oid, "g")
        pieces = M.split(doc.Objects.FindId(oid).Geometry, flat, TOL)
        new = M.replace(oid, pieces, TOL, join=False)
        assert len(new) == 2 and doc.Objects.FindId(oid) is None
        assert all(rs.ObjectGroups(i) == ["g"] for i in new)
    finally:
        sc.doc = old
        doc.Dispose()
    out.write("OK\n")
except Exception:
    out.write(traceback.format_exc())
out.close()
