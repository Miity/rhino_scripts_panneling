# -*- coding: utf-8 -*-
"""Splits the selected objects where the construction plane of the active viewport crosses them.

Set the CPlane first (on an object or anywhere in space), then run. Surfaces, polysurfaces, curves and
meshes; both sides are kept, no cutting plane is added to the document. Pieces keep the layer, groups
and attributes of the original. Closed solids come out open at the cut (no caps).
"""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "curves"))
from TrimOutsidePanel import replace


def split(geometry, plane, tol):
    """Pieces of the geometry on both sides of the plane; [] — the plane does not cut it."""
    if isinstance(geometry, Rhino.Geometry.Curve):
        events = Rhino.Geometry.Intersect.Intersection.CurvePlane(geometry, plane, tol)
        params = []
        for event in events or []:
            params.append(event.ParameterA)
            if event.IsOverlap:  # a stretch lying in the plane: cut at both its ends
                params.append(event.OverlapA[1])
        lo, hi = geometry.Domain.T0, geometry.Domain.T1
        if not geometry.IsClosed:
            params = [t for t in params if lo + 1e-9 < t < hi - 1e-9]
        pieces = list(geometry.Split(sorted(params)) or []) if params else []
    elif isinstance(geometry, Rhino.Geometry.Mesh):
        pieces = list(geometry.Split(plane) or [])
    else:
        brep = Rhino.Geometry.Brep.TryConvertBrep(geometry)
        if brep is None:
            return []
        box = brep.GetBoundingBox(True)
        box.Inflate(box.Diagonal.Length * 0.1 + 100 * tol)  # the cutter must reach past the object
        surface = Rhino.Geometry.PlaneSurface.CreateThroughBox(plane, box)
        if surface is None:  # the plane misses the box
            return []
        pieces = list(brep.Split(surface.ToBrep(), tol) or [])
    return pieces if len(pieces) > 1 else []


def main():
    kinds = rs.filter.curve | rs.filter.surface | rs.filter.polysurface | rs.filter.mesh
    ids = rs.GetObjects("Select objects to split by the CPlane", kinds, preselect=True)
    if not ids:
        return
    view = sc.doc.Views.ActiveView
    plane = view.ActiveViewport.ConstructionPlane()
    tol = sc.doc.ModelAbsoluteTolerance

    rs.EnableRedraw(False)
    changed, result = 0, []
    for oid in ids:
        pieces = split(rs.coercerhinoobject(oid).Geometry, plane, tol)
        if pieces:
            result.extend(replace(oid, pieces, tol, join=False))
            changed += 1
        else:
            result.append(oid)
    rs.UnselectAllObjects()
    rs.SelectObjects(result)
    rs.EnableRedraw(True)
    print("CPlane of {0}: objects split: {1}, not crossed: {2}".format(
        view.ActiveViewport.Name, changed, len(ids) - changed))


if __name__ == "__main__":
    main()
