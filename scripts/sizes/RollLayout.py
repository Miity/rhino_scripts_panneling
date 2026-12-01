# -*- coding: utf-8 -*-
"""Panels laid out on the material, to see how it can be cut.
Select panels, pick the material width (2500 / 2000 / 1500 mm or type any width), click the lower
left corner: a rectangle of that width and of the length needed, with COPIES of the panels inside
(the originals stay where they are). The width lies along CPlane X, the length along Y.
The places are the ones counted by BBoxSize (BoundingBoxWithSize_Rhino8_CPlane.pack): rectangles
of the panels in rows, longest first, no gaps.
A copy keeps its layer and properties; each panel copy is one group. The rectangle and its caption
are one group on layer Material. A panel wider than the material is not copied (listed).
"""
import math
import os
import sys

import rhinoscriptsyntax as rs
import scriptcontext as sc
import Rhino

# panels, sizes and the places on the roll — from BoundingBoxWithSize_Rhino8_CPlane.py next to this file
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.modules.pop("BoundingBoxWithSize_Rhino8_CPlane", None)  # Rhino keeps modules for the session
import BoundingBoxWithSize_Rhino8_CPlane as B

LAYER = "Material"
WIDTH = "RollLayout_Width"  # sticky key of the material width, mm
CAPTION_GAP = 20.0  # mm between the rectangle and its caption


def ask_width():
    """Material width in mm: click an option or type a number; None on Esc."""
    gn = Rhino.Input.Custom.GetNumber()
    gn.SetCommandPrompt("Material width, mm (type any width)")
    gn.SetDefaultNumber(sc.sticky.get(WIDTH, B.ROLLS[0]))
    gn.SetLowerLimit(0.0, True)
    presets = dict((gn.AddOption("W%d" % roll), roll) for roll in B.ROLLS)
    result = gn.Get()
    if result == Rhino.Input.GetResult.Option:
        width = presets[gn.OptionIndex()]
    elif result == Rhino.Input.GetResult.Number:
        width = gn.Number()
    else:
        return None
    sc.sticky[WIDTH] = width
    return width


def measure(parts, plane):
    """[(ids, box in plane coordinates)] in reading order; parts without two dimensions are left out."""
    tol = sc.doc.ModelAbsoluteTolerance
    boxes = {}
    for i, part in enumerate(parts):
        box = B.part_box(part, plane)
        if box[2] - box[0] >= tol and box[3] - box[1] >= tol:
            boxes[i] = box
    return [(parts[i], boxes[i]) for i in B.reading_order(boxes)]


def copy_part(ids, box, plane, target, turned):
    """Copy of a panel with the lower left corner of its box at target (turned: by 90 degrees)."""
    xmin, ymin, xmax, ymax = box
    if turned:  # after the turn the old top left corner is the lower left one
        source = Rhino.Geometry.Plane(plane.PointAt(xmin, ymax), plane.XAxis, plane.YAxis)
        goal = Rhino.Geometry.Plane(target, plane.YAxis, -plane.XAxis)
    else:
        source = Rhino.Geometry.Plane(plane.PointAt(xmin, ymin), plane.XAxis, plane.YAxis)
        goal = Rhino.Geometry.Plane(target, plane.XAxis, plane.YAxis)
    xform = Rhino.Geometry.Transform.PlaneToPlane(source, goal)
    new_ids = []
    for obj_id in ids:
        new_id = sc.doc.Objects.Transform(obj_id, xform, False)  # False: the original stays
        attrs = sc.doc.Objects.FindId(new_id).Attributes.Duplicate()
        attrs.RemoveFromAllGroups()
        sc.doc.Objects.ModifyAttributes(new_id, attrs, True)
        new_ids.append(new_id)
    group = sc.doc.Groups.Add()
    for new_id in new_ids:
        sc.doc.Groups.AddToGroup(group, new_id)
    return new_ids


def add_material(width, length, plane, caption):
    """Material rectangle (document units) with its lower left corner at the plane origin + caption."""
    if not rs.IsLayer(LAYER):
        rs.AddLayer(LAYER)
    layer = sc.doc.Layers.FindByFullPath(LAYER, -1)
    rectangle = Rhino.Geometry.Rectangle3d(plane, width, length)
    rect_id = sc.doc.Objects.AddCurve(rectangle.ToNurbsCurve())
    to_doc = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, sc.doc.ModelUnitSystem)
    below = Rhino.Geometry.Plane(plane)
    below.Origin = plane.PointAt(0, -CAPTION_GAP * to_doc)
    ids = [rect_id, B.add_list(caption, below)]
    for obj_id in ids:
        attrs = sc.doc.Objects.FindId(obj_id).Attributes.Duplicate()
        attrs.LayerIndex = layer
        sc.doc.Objects.ModifyAttributes(obj_id, attrs, True)
    group = sc.doc.Groups.Add()
    for obj_id in ids:
        sc.doc.Groups.AddToGroup(group, obj_id)
    return rect_id


def draw(panels, width_mm, rotate, plane, origin):
    """Material rectangle at origin with the panel copies in it. Returns the report line or None."""
    to_mm = Rhino.RhinoMath.UnitScale(sc.doc.ModelUnitSystem, Rhino.UnitSystem.Millimeters)
    sizes = [((box[2] - box[0]) * to_mm, (box[3] - box[1]) * to_mm) for _, box in panels]
    wide = B.pack(sizes, width_mm, rotate)[2]
    if wide:
        print(u"Wider than the material, not placed: %s" % u", ".join(
            u"%d) %d x %d mm" % (n, round(sizes[n - 1][0]), round(sizes[n - 1][1])) for n in wide))
    fitting = [i for i in range(len(panels)) if i + 1 not in wide]
    if not fitting:
        return None
    length, places, _ = B.pack([sizes[i] for i in fitting], width_mm, rotate)

    material = Rhino.Geometry.Plane(plane)
    material.Origin = origin
    for i, (x, y, turned) in zip(fitting, places):
        ids, box = panels[i]
        copy_part(ids, box, plane, material.PointAt(x / to_mm, y / to_mm), turned)
    caption = u"Rotolo %.2f m: %.2f m" % (width_mm / 1000.0, length / 1000.0)
    add_material(width_mm / to_mm, length / to_mm, material, caption)
    return u"%s  (panels: %d of %d)" % (caption, len(fitting), len(panels))


HELP = ("ByContour — Yes: each outer closed curve is one panel with all that lies in it; No: one per group.\n"
        "Rotate — Yes: panels may turn by 90 degrees; No: X lies across the material, Y along it.\n"
        "W2500 / W2000 / W1500 — material width in mm, or type any other width.")


def main():
    print(HELP)
    picked = B.pick_objects("Pick panels to lay out on the material, Enter when done",
                            [("ByContour", "BBoxSize_ByContour", True),
                             ("Rotate", "BBoxSize_Rotate", False)])
    if not picked:
        return
    objs, values = picked
    view = sc.doc.Views.ActiveView
    if not view:
        print("No active view found.")
        return
    plane = view.ActiveViewport.ConstructionPlane()
    parts = B.split_parts(objs, plane, values["ByContour"])
    if not parts:
        return
    panels = measure(parts, plane)
    if not panels:
        print("Nothing to lay out.")
        return
    width = ask_width()
    if width is None:
        return
    origin = rs.GetPoint("Click the lower left corner of the material")
    if origin is None:
        return
    rs.EnableRedraw(False)
    try:
        report = draw(panels, width, values["Rotate"], plane, origin)
    finally:
        rs.EnableRedraw(True)
        sc.doc.Views.Redraw()
    if report:
        print(report)


if __name__ == "__main__":
    main()
