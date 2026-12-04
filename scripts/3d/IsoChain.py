# -*- coding: utf-8 -*-
"""Continues an isocurve across a polysurface face by face.

ExtractIsocurve on one face of a polysurface (e.g. one segment of a tube), then run: select that curve and
the polysurface. From each end of the curve the isocurve of the neighbouring face that goes on in the same
direction is taken, and so on until an open edge of the polysurface or back to the start (closed loop).
Everything is joined with the selected curve into one curve (its layer, groups and attributes kept).
"""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "curves"))
from TrimOutsidePanel import replace

MIN_DOT = 0.7  # the next isocurve must go on within ~45 degrees of the previous one


def ends(curve):
    """The two ends of a curve as (point, direction pointing out of the curve)."""
    return [(curve.PointAtStart, -curve.TangentAtStart), (curve.PointAtEnd, curve.TangentAtEnd)]


def next_piece(brep, point, direction, skip, tol):
    """(face index, isocurve) leaving the point along the direction on a face other than skip; None — none."""
    best, best_dot = None, MIN_DOT
    for face in brep.Faces:
        if face.FaceIndex == skip:
            continue
        ok, u, v = face.ClosestPoint(point)
        if not ok or face.PointAt(u, v).DistanceTo(point) > 10 * tol:
            continue
        for iso_dir, constant in ((0, v), (1, u)):
            for piece in face.TrimAwareIsoCurve(iso_dir, constant) or []:
                for end, out in ends(piece):
                    if end.DistanceTo(point) > 10 * tol or piece.GetLength() < 10 * tol:
                        continue
                    dot = -out * direction  # out of the piece at this end = into it backwards
                    if dot > best_dot:
                        best, best_dot = (face.FaceIndex, piece), dot
    return best


def find_face(brep, curve, tol):
    """Index of the face the curve lies on (its middle within tolerance), or None."""
    middle = curve.PointAtNormalizedLength(0.5)
    for face in brep.Faces:
        ok, u, v = face.ClosestPoint(middle)
        if ok and face.PointAt(u, v).DistanceTo(middle) < 10 * tol:
            return face.FaceIndex
    return None


def chain(brep, curve, tol):
    """Isocurves continuing the curve on the faces of the brep from both its ends."""
    start = find_face(brep, curve, tol)
    if start is None or curve.IsClosed:
        return []
    found = []
    first_ends = ends(curve)
    for point, direction in first_ends:
        face = start
        for _ in range(brep.Faces.Count):
            step = next_piece(brep, point, direction, face, tol)
            if step is None:
                break
            face, piece = step
            found.append(piece)
            point, direction = [e for e in ends(piece) if e[0].DistanceTo(point) > 10 * tol][0]
            if any(point.DistanceTo(p) < 10 * tol for p, _ in first_ends):
                return found  # back at the start: closed loop, the other end has nothing left
    return found


def main():
    curve_id = rs.GetObject("Select the extracted isocurve", rs.filter.curve, preselect=True)
    if not curve_id:
        return
    brep_id = rs.GetObject("Select the polysurface", rs.filter.polysurface | rs.filter.surface)
    if not brep_id:
        return
    tol = sc.doc.ModelAbsoluteTolerance
    curve, brep = rs.coercecurve(curve_id), rs.coercebrep(brep_id)
    if find_face(brep, curve, tol) is None:
        print("The curve does not lie on the polysurface")
        return
    pieces = chain(brep, curve, tol)
    if not pieces:
        print("Nothing to continue: the curve already ends on open edges")
        return
    new_ids = replace(curve_id, [curve] + pieces, tol)
    rs.UnselectAllObjects()
    rs.SelectObjects(new_ids)
    print("Isocurve continued on {0} faces, length {1:.1f}".format(
        len(pieces), sum(rs.CurveLength(i) for i in new_ids)))


if __name__ == "__main__":
    main()
