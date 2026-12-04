# -*- coding: utf-8 -*-
"""Check of IsoChain.chain in Rhino 8 (needs RhinoCommon):
DOTNET_ROLL_FORWARD=Major "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <this file>
The result is written to test_iso_chain.txt next to it."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
out = open(os.path.join(HERE, "test_iso_chain.txt"), "w")
try:
    from Rhino.Geometry import Brep, Curve, Line, LineCurve, Point3d, RevSurface
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "3d"))
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "curves"))
    import IsoChain as M

    tol = 0.01
    # a tube of 4 segments along Z, R=50, each 100 long, joined into one polysurface
    axis = Line(Point3d(0, 0, 0), Point3d(0, 0, 1))
    parts = [RevSurface.Create(LineCurve(Point3d(50, 0, z), Point3d(50, 0, z + 100)), axis).ToBrep()
             for z in (0, 100, 200, 300)]
    tube = Brep.JoinBreps(parts, tol)[0]
    assert tube.Faces.Count == 4, tube.Faces.Count
    face = tube.Faces[1]
    iso = face.TrimAwareIsoCurve(1, face.Domain(0).Mid)[0]  # along the tube on the 2nd segment
    if abs(iso.PointAtStart.Z - iso.PointAtEnd.Z) < 1:
        iso = face.TrimAwareIsoCurve(0, face.Domain(1).Mid)[0]
    pieces = M.chain(tube, iso, tol)
    joined = Curve.JoinCurves([iso] + pieces, tol)
    assert len(pieces) == 3, len(pieces)
    assert len(joined) == 1 and abs(joined[0].GetLength() - 400) < 0.1, [c.GetLength() for c in joined]
    out.write("OK\n")
except Exception:
    out.write(traceback.format_exc())
