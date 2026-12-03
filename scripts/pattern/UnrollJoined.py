# -*- coding: utf-8 -*-
"""Unroll Joined — SquishJoined with Unroll instead of Squish: every surface unrolled on its own, the flat pieces
laid out joined along their common sides. Select several surfaces and / or polysurfaces (every face is a piece), then
click where the layout goes (its centre).
The layout is SquishJoined's: neighbours (a side lying all along on a side of the other, within 1 mm), the biggest
piece stays, the others are turned and moved (mirrored if needed) so that the ends of each common side meet, the whole
layout looks like the 3D model seen from Top (Outside = Down: mirrored). Diff = Yes: a TextDot inside each side with
its length 2D − 3D (mm), layer Labels::SquishJoined.
Unroll is exact for developable surfaces (bent one way only); on a doubly curved one it only approximates or fails —
use SquishJoined there. A closed surface has to be split
first. The area 2D − 3D is printed. The pieces keep the layer of their 3D surface, one group; they
have no Squish link (SquishBack, SquishTo do not work on them).
"""
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc
from System.Collections.Generic import List
from Rhino.Geometry import AreaMassProperties, BrepTrimType, TextDot, Unroller

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import SquishJoined as SJ

STICKY = "UnrollJoined"
DEFAULTS = {"Down": False, "Diff": False}


def unroll(face, want):
    """(flat brep, 3D point -> 2D point) of one face (a one-face brep), None — Unroll failed. The map knows only the
    points of want: they are unrolled with the face, each as a TextDot carrying its number."""
    u = Unroller(face)
    u.ExplodeOutput = False
    dots = List[TextDot]()
    for n, p in enumerate(want):
        dots.Add(TextDot(str(n), p))
    u.AddFollowingGeometry(dots)
    flats, _, _, out = u.PerformUnroll()
    if flats is None or len(flats) != 1:
        return None
    at = dict((int(d.Text), d.Point) for d in out)
    if len(at) != len(want):
        return None
    return flats[0], lambda p: at[min(range(len(want)), key=lambda n: want[n].DistanceToSquared(p))]


def run(doc, ids, centre, diff=False, down=False):
    """SquishJoined.join of the unrolled faces; (piece ids, report lines) or a message"""
    areas = []

    def flatten(faces, want):
        flats, maps = [], []
        for n, f in enumerate(faces):
            if any(t.TrimType == BrepTrimType.Seam for t in f.Trims):  # a point on the seam has two flat places
                return u"Piece %d is a closed surface: split it first (or SquishJoined, SplitSeams=Yes)" % (n + 1)
            r = unroll(f, want[n])
            if r is None:
                return u"Unroll failed on piece %d (doubly curved? use SquishJoined)" % (n + 1)
            a3 = AreaMassProperties.Compute(f).Area
            areas.append((AreaMassProperties.Compute(r[0]).Area - a3) / a3)
            flats.append(r[0])
            maps.append(r[1])
        return flats, maps
    r = SJ.join(doc, ids, centre, flatten, diff, down, u"Unroll Joined", u"Unroll")
    if not isinstance(r, tuple):
        return r
    r[1].append(u"  Unroll: area 2D − 3D up to %.2f %%; Outside=%s" % (
        100 * max(abs(a) for a in areas), u"Down" if down else u"Up"))
    return r


def get_options():
    """(centre of the layout, options) or None; the options remembered in sc.sticky"""
    o = dict(DEFAULTS)
    o.update(sc.sticky.get(STICKY, {}))
    while True:
        gp = Rhino.Input.Custom.GetPoint()
        gp.SetCommandPrompt(u"Centre of the layout")
        toggles = {}
        for key, name, off, on in (("Down", "Outside", "Up", "Down"), ("Diff", "Diff", "No", "Yes")):
            toggles[key] = Rhino.Input.Custom.OptionToggle(o[key], off, on)
            gp.AddOptionToggle(name, toggles[key])
        r = gp.Get()
        if r == Rhino.Input.GetResult.Option:
            for key, t in toggles.items():
                o[key] = t.CurrentValue
            sc.sticky[STICKY] = dict(o)
            continue
        if r != Rhino.Input.GetResult.Point:
            return None
        return gp.Point(), o


HELP = (u"Unroll Joined — Outside: Up — like the model from Top, Down — mirrored; Diff: Yes — a TextDot inside each "
        u"side of the layout, its length 2D − 3D in mm (layer Labels::SquishJoined)")


def main():
    print(HELP)
    ids = rs.GetObjects(u"Select the surfaces / polysurfaces to unroll (pieces with common sides are joined)",
                        rs.filter.surface | rs.filter.polysurface, preselect=True)
    if not ids:
        return
    got = get_options()
    if got is None:
        return
    r = run(sc.doc, ids, got[0], got[1]["Diff"], got[1]["Down"])
    if not isinstance(r, tuple):
        print(r)
        return
    rs.UnselectAllObjects()
    rs.SelectObjects(r[0])
    for line in r[1]:
        print(line)
    sc.doc.Views.Redraw()


if __name__ == "__main__":
    main()
