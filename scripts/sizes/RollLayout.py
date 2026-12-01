# -*- coding: utf-8 -*-
"""Panels laid out on the material, to see how it can be cut.
Select panels, tick the material widths (W2500 / W2000 / W1500, Other — any width in mm, 0 — none),
click the lower left corner: for every width a rectangle of that width and of the length needed,
with COPIES of the panels inside (the originals stay where they are). Several widths are drawn one
above another, left ends aligned, to compare them. The length lies along CPlane X, the width along Y.
The places are the ones counted by BBoxSize (BoundingBoxWithSize_Rhino8_CPlane.pack): rectangles
of the panels in rows, longest first, no gaps.
A copy keeps its layer and properties; each panel copy is one group. The rectangle and its caption
are one group on layer Material. A panel wider than the material is not copied (listed, and named
in the caption).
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
OTHER = "RollLayout_Other"  # sticky key of the typed width, mm
CAPTION_GAP = 20.0  # mm between the rectangle and its caption
STACK_GAP = 500.0  # mm between two materials, the caption of the upper one is in it


def chosen_widths(values):
    """Material widths in mm from the switches W2500 / W2000 / W1500 and the number Other."""
    widths = [roll for roll in B.ROLLS if values["W%d" % roll]]
    other = values["Other"]
    if other > 0 and other not in widths:
        widths.append(other)
    return widths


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


def add_material(length, width, plane, caption):
    """Material rectangle (document units) with its lower left corner at the plane origin + caption."""
    if not rs.IsLayer(LAYER):
        rs.AddLayer(LAYER)
    layer = sc.doc.Layers.FindByFullPath(LAYER, -1)
    rectangle = Rhino.Geometry.Rectangle3d(plane, length, width)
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
    """Material rectangle at origin with the panel copies in it. Returns the caption or None."""
    to_mm = Rhino.RhinoMath.UnitScale(sc.doc.ModelUnitSystem, Rhino.UnitSystem.Millimeters)
    sizes = [((box[2] - box[0]) * to_mm, (box[3] - box[1]) * to_mm) for _, box in panels]
    wide = B.pack(sizes, width_mm, rotate)[2]
    if wide:
        print(u"Wider than the material, not placed: %s" % u", ".join(
            u"%d) %d x %d mm" % (n, round(sizes[n - 1][0]), round(sizes[n - 1][1])) for n in wide))
    fitting = [i for i in range(len(panels)) if i + 1 not in wide]
    if not fitting:
        print(u"Rotolo %.2f m: no panel fits." % (width_mm / 1000.0))
        return None
    length, places, _ = B.pack([sizes[i] for i in fitting], width_mm, rotate)

    material = Rhino.Geometry.Plane(plane)
    material.Origin = origin
    for i, (x, y, turned) in zip(fitting, places):
        ids, box = panels[i]
        copy_part(ids, box, plane, material.PointAt(x / to_mm, y / to_mm), turned)
    caption = u"Rotolo %.2f m: %.2f m" % (width_mm / 1000.0, length / 1000.0)
    if wide:  # the length is not comparable without them
        caption += u"\nnon entra: %s" % u", ".join(u"%d)" % n for n in wide)
    add_material(length / to_mm, width_mm / to_mm, material, caption)
    return caption


def draw_all(panels, widths, rotate, plane, origin):
    """The layouts of all widths one above another along CPlane Y. Returns the captions."""
    to_doc = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, sc.doc.ModelUnitSystem)
    start = Rhino.Geometry.Plane(plane)
    start.Origin = origin
    captions = []
    offset = 0.0  # mm
    for width in widths:
        caption = draw(panels, width, rotate, plane, start.PointAt(0, offset * to_doc))
        if caption:
            captions.append(caption)
            offset += width + STACK_GAP
    return captions


HELP = ("ByContour — Yes: each outer closed curve is one panel with all that lies in it; No: one per group.\n"
        "Rotate — Yes: panels may turn by 90 degrees; No: X lies along the material, Y across it.\n"
        "W2500 / W2000 / W1500 — material widths in mm; every ticked one is drawn, one above another.\n"
        "Other — one more width in mm (0 — none).")


def main():
    print(HELP)
    picked = B.pick_objects("Pick panels to lay out on the material, Enter when done",
                            [("ByContour", "BBoxSize_ByContour", True),
                             ("Rotate", "BBoxSize_Rotate", False)]
                            + [("W%d" % roll, "RollLayout_W%d" % roll, True) for roll in B.ROLLS],
                            [("Other", OTHER, 0.0)])
    if not picked:
        return
    objs, values = picked
    widths = chosen_widths(values)
    if not widths:
        print("No material width: tick W2500 / W2000 / W1500 or give Other.")
        return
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
    origin = rs.GetPoint("Click the lower left corner of the material")
    if origin is None:
        return
    rs.EnableRedraw(False)
    try:
        captions = draw_all(panels, widths, values["Rotate"], plane, origin)
    finally:
        rs.EnableRedraw(True)
        sc.doc.Views.Redraw()
    for caption in captions:
        print(caption.replace(u"\n", u"  "))


if __name__ == "__main__":
    main()
