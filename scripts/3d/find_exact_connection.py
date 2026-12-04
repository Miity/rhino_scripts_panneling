# -*- coding: utf-8 -*-
"""
Senior Computational Designer Tool
Calculates the exact contact point on a curve from a selected point with a locked length.
Works directly in Rhino Document.
"""

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc

def get_length():
    """Typed length, or option Curve: the length of a picked curve."""
    gn = Rhino.Input.Custom.GetNumber()
    gn.SetCommandPrompt("Line length (L) in document units")
    if "find_exact_connection_length" in sc.sticky:
        gn.SetDefaultNumber(sc.sticky["find_exact_connection_length"])
    gn.SetLowerLimit(0.001, False)
    gn.AddOption("Curve")
    res = gn.Get()
    if res == Rhino.Input.GetResult.Number:
        return gn.Number()
    if res == Rhino.Input.GetResult.Option:
        crv = rs.GetObject("Select the curve whose length to use", filter=4, preselect=False)
        if not crv:
            return None
        length = rs.CurveLength(crv)
        print("Length from curve: {:.3f}".format(length))
        return length
    return None


HELP = ("ExactConnection: curve, point P1, then the length L. "
        "C (Curve) - pick a line / curve, L = its length.")


def find_exact_connection():
    print(HELP)
    # 1. Get the document tolerance (System Absolute Tolerance)
    tolerance = sc.doc.ModelAbsoluteTolerance
    
    # 2. Pick the target curve
    curve_id = rs.GetCurveObject("Select the target curve for the second connection", preselect=False)
    if not curve_id: 
        print("Error: no curve selected.")
        return
    curve_geom = rs.coercecurve(curve_id[0])
    
    # 3. Pick the first fixed point (P1)
    point_id = rs.GetObject("Select the first connection point (P1)", filter=1, preselect=False)
    if not point_id:
        # If no point is selected in the document, let the user just click it
        p1 = rs.GetPoint("No point selected. Click point P1 in space")
    else:
        p1 = rs.PointCoordinates(point_id)
        
    if not p1:
        print("Error: point P1 not defined.")
        return
        
    # 4. Enter the line length (L) - or pick a line and take its length
    length = get_length()
    if not length:
        print("Error: invalid length.")
        return
    sc.sticky["find_exact_connection_length"] = length  # the last length is offered next time

    # 5. Math via RhinoCommon
    p1_3d = Rhino.Geometry.Point3d(p1[0], p1[1], p1[2])
    sphere = Rhino.Geometry.Sphere(p1_3d, length)
    sphere_brep = sphere.ToBrep()
    
    if not sphere_brep:
        print("Error building the limiting sphere.")
        return
        
    # Intersection of the NURBS curve and the Brep sphere
    rc, _, intersection_points = Rhino.Geometry.Intersect.Intersection.CurveBrep(
        curve_geom, 
        sphere_brep, 
        tolerance
    )
    
    # 6. Generate geometry in the document
    if rc and intersection_points:
        sc.doc.Objects.UnselectAll()
        
        # Disable screen redraw to speed up building
        rs.EnableRedraw(False)
        
        created_lines = []
        for pt in intersection_points:
            # Add the intersection point to the Rhino doc
            pt_id = sc.doc.Objects.AddPoint(pt)
            # Build the fixed-length line
            line_geom = Rhino.Geometry.Line(p1_3d, pt)
            line_id = sc.doc.Objects.AddLine(line_geom)
            
            created_lines.append(line_id)
            # Highlight the created objects
            rs.SelectObject(line_id)
            rs.SelectObject(pt_id)
            
        rs.EnableRedraw(True)
        print("Success! Connection options found: {}. Created lines selected.".format(len(created_lines)))
    else:
        print("Geometry analysis error: the curve is outside the reach radius {} units from point P1.".format(length))

if __name__ == "__main__":
    find_exact_connection()