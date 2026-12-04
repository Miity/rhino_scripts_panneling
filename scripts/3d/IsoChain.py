# -*- coding: utf-8 -*-
"""Isocurves across a whole polysurface face by face (ExtractIsocurve that does not stop at the face edge).

Select the polysurface (e.g. a tube made of segments), then click on it — the isocurve through the click (preview
under the cursor, option Direction U / V / Both of the clicked face) goes on from both its ends: on each
neighbouring face the isocurve that continues it in the same direction, until an open edge of the polysurface or
back to the start (closed loop). One joined curve per direction, in the current layer. Click again for the next
one, Enter — done.
"""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from click_undo import CHANGED, UNDO, Steps, click_options  # option Undo: take back the last click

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


DIRECTIONS = ["U", "V", "Both"]
STICKY = "IsoChain_direction"


def face_at(brep, point):
    """(face, u, v) of the face nearest to the point."""
    best = None
    for face in brep.Faces:
        ok, u, v = face.ClosestPoint(point)
        if ok:
            d = face.PointAt(u, v).DistanceTo(point)
            if best is None or d < best[0]:
                best = (d, face, u, v)
    return best[1:] if best else (None, 0, 0)


def isos_at(brep, point, which):
    """Isocurves of the clicked face through the point: which 0 — U (along u), 1 — V, 2 — both."""
    face, u, v = face_at(brep, point)
    if face is None:
        return []
    found = []
    for iso_dir, constant in ((0, v), (1, u)):
        if which in (iso_dir, 2):
            pieces = list(face.TrimAwareIsoCurve(iso_dir, constant) or [])
            if pieces:  # the trimmed piece the point is on
                found.append(min(pieces, key=lambda c: c.PointAt(c.ClosestPoint(point)[1]).DistanceTo(point)))
    return found


def iso_chain(brep, point, which, tol):
    """Joined curves: the isocurves through the point continued across the faces of the brep."""
    result = []
    for iso in isos_at(brep, point, which):
        result.extend(Rhino.Geometry.Curve.JoinCurves([iso] + chain(brep, iso, tol), tol))
    return result


HELP = u"""Options:
  Undo — take back the last click
  Direction — U / V / Both: isocurve(s) of the clicked face through the click (preview under the cursor)"""  # printed at start


def main():
    print(HELP)
    brep_id = rs.GetObject("Select the polysurface", rs.filter.polysurface | rs.filter.surface, preselect=True)
    if not brep_id:
        return
    brep = rs.coercebrep(brep_id)
    tol = sc.doc.ModelAbsoluteTolerance
    color = Rhino.ApplicationSettings.AppearanceSettings.FeedbackColor
    rs.UnselectAllObjects()

    def draw(sender, e):
        for c in isos_at(brep, e.CurrentPoint, sc.sticky.get(STICKY, 0)):
            e.Display.DrawCurve(c, color, 2)

    steps, made = Steps(), []
    while True:
        gp = Rhino.Input.Custom.GetPoint()
        gp.SetCommandPrompt(u"Click on the polysurface for the isocurve (Enter — done)")
        gp.Constrain(brep, -1, -1, False)
        gp.DynamicDraw += draw
        try:
            got = click_options(gp, [("Direction", STICKY, DIRECTIONS)])
        finally:
            gp.DynamicDraw -= draw
            gp.Dispose()
        if got is None:
            break
        if got == UNDO:
            if steps.undo():
                made = [i for i in made if sc.doc.Objects.FindId(i) is not None]
            continue
        if got == CHANGED:
            continue
        steps.start()
        for c in iso_chain(brep, got, sc.sticky.get(STICKY, 0), tol):
            made.append(sc.doc.Objects.AddCurve(c))
            print("Isocurve across the faces, length {0:.1f}".format(c.GetLength()))
        sc.doc.Views.Redraw()
    rs.SelectObjects(made)


if __name__ == "__main__":
    main()
