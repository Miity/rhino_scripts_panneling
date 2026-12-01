# -*- coding: utf-8 -*-
import os
import sys

import rhinoscriptsyntax as rs
import scriptcontext as sc
import Rhino
import System

"""BoundingBoxWithSize for Rhino 8
- Uses the current CPlane of the active viewport
- Python 3 compatible
- Safer redraw handling
- Creates bounding box / planar outline plus XYZ text dots
- Sizes are shown in whole millimetres
- ByContour=Yes: each outer closed curve is a panel, measured with everything inside it
- ByContour=No: each group is measured on its own; an ungrouped object is measured alone
- Text=Yes: a text object with the list of all sizes, the material in square metres and the
  length needed from rolls 2.50 / 2.00 / 1.50 m
"""

# panel order — from scripts/parts/Panels.py, text styles — from scripts/markup/PatternTextStyles.py
_SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _folder in ("parts", "markup"):
    sys.path.insert(0, os.path.join(_SCRIPTS, _folder))
for _m in ("Panels", "PatternTextStyles"):  # Rhino keeps modules from the first run for the session
    sys.modules.pop(_m, None)
from Panels import reading_order
import PatternTextStyles

STYLE = "BBoxSizeList"  # sticky key of the list's text style
ROLLS = (2500.0, 2000.0, 1500.0)  # material widths, mm
FIT = 0.5  # mm: a panel as wide as the roll still fits


def get_display_mode_by_name(mode_name):
    for mode in Rhino.Display.DisplayModeDescription.GetDisplayModes():
        if not mode.PipelineLocked and mode.LocalName == mode_name:
            return mode
    return None


def set_display_mode_all_viewports(obj_ids, mode_name="Ghosted"):
    if isinstance(obj_ids, System.Guid):
        obj_ids = [obj_ids]

    mode = get_display_mode_by_name(mode_name)
    if not mode:
        return

    view_ids = [view.ActiveViewportID for view in sc.doc.Views]
    for view_id in view_ids:
        for obj_id in obj_ids:
            obj_ref = sc.doc.Objects.Find(obj_id)
            if not obj_ref:
                continue
            attr = obj_ref.Attributes.Duplicate()
            attr.SetDisplayModeOverride(mode, view_id)
            sc.doc.Objects.ModifyAttributes(obj_id, attr, False)


def midpoint(pt_a, pt_b):
    return Rhino.Geometry.Point3d(
        (pt_a.X + pt_b.X) / 2.0,
        (pt_a.Y + pt_b.Y) / 2.0,
        (pt_a.Z + pt_b.Z) / 2.0,
    )


def split_by_group(obj_ids):
    """Selected objects as lists: one per group (the outermost), one per loose object."""
    parts = {}
    order = []
    for obj_id in obj_ids:
        groups = sc.doc.Objects.Find(obj_id).Attributes.GetGroupList()
        key = groups[len(groups) - 1] if groups else obj_id
        if key not in parts:
            parts[key] = []
            order.append(key)
        parts[key].append(obj_id)
    return [parts[key] for key in order]


def curve_points(curve, count):
    params = curve.DivideByCount(count, True) or []
    return [curve.PointAt(t) for t in params]


def is_inside(contour, point, plane, tol):
    containment = contour.Contains(point, plane, tol)
    return containment in (Rhino.Geometry.PointContainment.Inside,
                           Rhino.Geometry.PointContainment.Coincident)


def split_by_contour(items, plane, tol):
    """items: (id, geometry). One list per outer closed curve, with all that lies in it.

    Returns (parts, number of objects outside every contour).
    """
    closed = []
    rest = []
    for obj_id, geo in items:
        if isinstance(geo, Rhino.Geometry.Curve) and geo.IsClosed:
            size = geo.GetBoundingBox(plane).Diagonal
            closed.append((size.X * size.Y, obj_id, geo))
        else:
            rest.append((obj_id, geo))
    closed.sort(key=lambda c: c[0], reverse=True)

    panels = []  # (outer curve, ids)
    for _, obj_id, curve in closed:
        points = curve_points(curve, 32)
        for outer, ids in panels:
            # every point: a neighbour that only shares an edge stays its own panel
            if all(is_inside(outer, pt, plane, tol) for pt in points):
                ids.append(obj_id)
                break
        else:
            panels.append((curve, [obj_id]))

    outside = 0
    for obj_id, geo in rest:
        if isinstance(geo, Rhino.Geometry.Curve):
            middle = curve_points(geo, 2)
        elif isinstance(geo, Rhino.Geometry.TextDot):
            middle = [geo.Point]
        else:
            middle = [geo.GetBoundingBox(True).Center]
        # the middle first: a notch sticking out of the cut line has its ends outside
        ordered = middle[1:2] + middle[:1] + middle[2:]
        found = None
        for pt in ordered:
            for outer, ids in panels:
                if is_inside(outer, pt, plane, tol):
                    found = ids
                    break
            if found is not None:
                break
        if found is None:
            outside += 1
        else:
            found.append(obj_id)

    return [ids for _, ids in panels], outside


def shelves(pieces, roll):
    """pieces: [(across, along)] mm, all not wider than the roll. Length of roll used, mm.

    ponytail: rectangles in rows, longest first, no nesting into each other's free corners and
    no gap between them; a real nesting (OpenNest) on the contours would be the upgrade.
    """
    rows = []  # [free width, row length]
    for across, along in sorted(pieces, key=lambda p: (p[1], p[0]), reverse=True):
        for row in rows:
            if across <= row[0] + FIT:
                row[0] -= across
                break
        else:
            rows.append([roll - across, along])
    return sum(row[1] for row in rows)


def roll_length(sizes, roll, rotate):
    """(length in mm, []) or (None, numbers of the panels wider than the roll).

    sizes: [(width, height)]; the width lies across the roll. rotate: a panel may turn by 90 degrees.
    """
    turns = [list(sizes)]
    if rotate:  # as drawn, every long side across the roll, every long side along it: the shortest wins
        turns.append([(max(s), min(s)) for s in sizes])
        turns.append([(min(s), max(s)) for s in sizes])
    lengths = []
    for turn in turns:
        pieces = []
        for across, along in turn:
            if across > roll + FIT and rotate:
                across, along = along, across
            pieces.append((across, along))
        wide = [n for n, p in enumerate(pieces, 1) if p[0] > roll + FIT]
        if wide:
            if not rotate:
                return None, wide
            continue
        lengths.append(shelves(pieces, roll))
    if lengths:
        return min(lengths), []
    return None, [n for n, s in enumerate(sizes, 1) if min(s) > roll + FIT]


def list_text(sizes, rotate=False):
    """sizes: [(width, height)] in mm → numbered list; the material is the sum of the rectangles."""
    lines = []
    total = 0.0
    for number, (width, height) in enumerate(sizes, 1):
        area = width * height / 1e6
        total += area
        lines.append(u"{}) {} x {} mm = {:.2f} mq".format(number, int(round(width)), int(round(height)), area))
    lines.append(u"Totale ({}): {:.2f} mq".format(len(sizes), total))
    for roll in ROLLS:
        length, wide = roll_length(sizes, roll, rotate)
        if wide:
            need = u"non entra: {}".format(u", ".join(u"{})".format(n) for n in wide))
        else:
            need = u"{:.2f} m".format(length / 1000.0)
        lines.append(u"Rotolo {:.2f} m: {}".format(roll / 1000.0, need))
    return u"\n".join(lines)


def add_list(text, plane):
    """Text object with its top left corner at the plane origin."""
    style = PatternTextStyles.label_style(sc.doc, STYLE)
    entity = Rhino.Geometry.TextEntity.Create(text, plane, style, False, 0, 0)
    entity.TextHorizontalAlignment = Rhino.DocObjects.TextHorizontalAlignment.Left
    entity.TextVerticalAlignment = Rhino.DocObjects.TextVerticalAlignment.Top
    return sc.doc.Objects.AddText(entity)


def part_box(objs, plane):
    """(xmin, ymin, xmax, ymax) of the objects in plane coordinates."""
    points = [plane.RemapToPlaneSpace(pt)[1] for pt in rs.BoundingBox(objs, plane)]
    xs = [pt.X for pt in points]
    ys = [pt.Y for pt in points]
    return min(xs), min(ys), max(xs), max(ys)


def pick_objects():
    """Selected object ids and the switches ByContour, Text, Rotate; None on Esc."""
    key = "BBoxSize_ByContour"
    text_key = "BBoxSize_Text"
    by_contour = Rhino.Input.Custom.OptionToggle(sc.sticky.get(key, True), "No", "Yes")
    as_text = Rhino.Input.Custom.OptionToggle(sc.sticky.get(text_key, False), "No", "Yes")
    rotate_key = "BBoxSize_Rotate"
    rotate = Rhino.Input.Custom.OptionToggle(sc.sticky.get(rotate_key, False), "No", "Yes")

    go = Rhino.Input.Custom.GetObject()
    go.SetCommandPrompt("Pick objects for bounding box, Enter when done")
    go.AddOptionToggle("ByContour", by_contour)
    go.AddOptionToggle("Text", as_text)
    go.AddOptionToggle("Rotate", rotate)
    go.GroupSelect = True
    go.SubObjectSelect = False
    go.EnableClearObjectsOnEntry(False)
    go.EnableUnselectObjectsOnExit(False)
    go.DeselectAllBeforePostSelect = False

    while True:
        result = go.GetMultiple(1, 0)
        if result == Rhino.Input.GetResult.Option:
            go.EnablePreSelect(False, True)
            continue
        if go.CommandResult() != Rhino.Commands.Result.Success:
            return None
        if go.ObjectsWerePreselected:
            # wait for Enter, so that the option can be switched
            go.EnablePreSelect(False, True)
            continue
        break

    sc.sticky[key] = by_contour.CurrentValue
    sc.sticky[text_key] = as_text.CurrentValue
    sc.sticky[rotate_key] = rotate.CurrentValue
    ids = [ref.ObjectId for ref in go.Objects()]
    return ids, by_contour.CurrentValue, as_text.CurrentValue, rotate.CurrentValue


HELP = ("ByContour — Yes: each outer closed curve is one panel, measured with all that lies in it; "
        "No: each group is measured on its own, an ungrouped object alone.\n"
        "Text — Yes: boxes are numbered and a text list of sizes with the total material "
        "(sum of the rectangles, square metres) and the length of roll 2.50 / 2.00 / 1.50 m is put where you click.\n"
        "Rotate — for the roll length, Yes: panels may turn by 90 degrees; No: X lies across the roll, Y along it.")


def main():
    print(HELP)
    picked = pick_objects()
    if not picked:
        return
    objs, by_contour, as_text, rotate = picked

    view = sc.doc.Views.ActiveView
    if not view:
        print("No active view found.")
        return

    plane = view.ActiveViewport.ConstructionPlane()
    if by_contour:
        items = [(i, sc.doc.Objects.Find(i).Geometry) for i in objs]
        parts, outside = split_by_contour(items, plane, sc.doc.ModelAbsoluteTolerance)
        if not parts:
            print("No closed curves selected. Switch ByContour to No to measure by groups.")
            return
        if outside:
            print("{} object(s) outside every contour were not measured.".format(outside))
    else:
        parts = split_by_group(objs)

    if as_text:  # numbers go in reading order
        boxes = dict((i, part_box(part, plane)) for i, part in enumerate(parts))
        parts = [parts[i] for i in reading_order(boxes)]

    failed = 0
    sizes = []
    rs.EnableRedraw(False)
    try:
        for part in parts:
            size = add_size_box(part, plane, "{}) ".format(len(sizes) + 1) if as_text else "")
            if size:
                sizes.append(size)
            else:
                failed += 1
    finally:
        rs.EnableRedraw(True)
        sc.doc.Views.Redraw()

    if failed:
        print("Bounding box creation failed for {} of {}.".format(failed, len(parts)))

    if as_text and sizes:
        text = list_text(sizes, rotate)
        print(text)
        point = rs.GetPoint("Click where to put the list (Esc - no text object)")
        if point:
            place = Rhino.Geometry.Plane(plane)
            place.Origin = point
            add_list(text, place)
            sc.doc.Views.Redraw()


def add_size_box(objs, plane, number=""):
    """Box with size dots; (width, height) in mm for the list, None if nothing to measure."""
    bb = rs.BoundingBox(objs, plane)
    if not bb:
        return None

    to_mm = Rhino.RhinoMath.UnitScale(sc.doc.ModelUnitSystem, Rhino.UnitSystem.Millimeters)
    tol = sc.doc.ModelAbsoluteTolerance

    x_len = bb[1].DistanceTo(bb[0])
    y_len = bb[3].DistanceTo(bb[0])
    z_len = bb[4].DistanceTo(bb[0])

    has_x = x_len >= tol
    has_y = y_len >= tol
    has_z = z_len >= tol

    if int(has_x) + int(has_y) + int(has_z) < 2:
        return None

    is_volume = has_x and has_y and has_z
    if not has_x:
        area_or_volume = y_len * z_len
    elif not has_y:
        area_or_volume = x_len * z_len
    elif not has_z:
        area_or_volume = x_len * y_len
    else:
        area_or_volume = x_len * y_len * z_len

    x_mid = midpoint(bb[0], bb[1])
    y_mid = midpoint(bb[0], bb[3])
    z_mid = midpoint(bb[0], bb[4])

    x_text = "X {}".format(int(round(x_len * to_mm))) if has_x else ""
    y_text = "Y {}".format(int(round(y_len * to_mm))) if has_y else ""
    z_text = "Z {}".format(int(round(z_len * to_mm))) if has_z else ""

    flat = [v * to_mm for v, has in ((x_len, has_x), (y_len, has_y), (z_len, has_z)) if has]
    if number:
        if has_x:
            x_text = number + x_text
        else:
            y_text = number + y_text

    created = []
    if is_volume:
        box_id = rs.AddBox(bb)
        if box_id:
            created.append(box_id)
            rs.SurfaceIsocurveDensity(box_id, -1)
            set_display_mode_all_viewports(box_id, "Ghosted")
    else:
        if not has_x:
            poly_id = rs.AddPolyline([bb[0], bb[3], bb[7], bb[4], bb[0]])
        elif not has_y:
            poly_id = rs.AddPolyline([bb[0], bb[1], bb[5], bb[4], bb[0]])
        else:
            poly_id = rs.AddPolyline([bb[0], bb[1], bb[2], bb[3], bb[0]])
        if poly_id:
            created.append(poly_id)

    if has_x:
        dot_id = rs.AddTextDot(x_text, x_mid)
        if dot_id:
            created.append(dot_id)
    if has_y:
        dot_id = rs.AddTextDot(y_text, y_mid)
        if dot_id:
            created.append(dot_id)
    if has_z:
        dot_id = rs.AddTextDot(z_text, z_mid)
        if dot_id:
            created.append(dot_id)

    if created:
        group_name = rs.AddGroup()
        if group_name:
            rs.AddObjectsToGroup(created, group_name)
        rs.ObjectColor(created, System.Drawing.Color.Black)

    desc = "volume" if is_volume else "area"
    unit_prefix = "cubic " if is_volume else "sq. "
    mm_value = area_or_volume * to_mm ** (3 if is_volume else 2)
    av_text = " || {}: {} {}mm".format(desc, int(round(mm_value)), unit_prefix)

    if x_text:
        x_text = " | " + x_text
    if y_text:
        y_text = " | " + y_text
    if z_text:
        z_text = " | " + z_text

    print("Bounding box size:{}{}{}{}".format(x_text, y_text, z_text, av_text))
    return flat[0], flat[1]


if __name__ == "__main__":
    main()
