# -*- coding: utf-8 -*-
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
"""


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


def pick_objects():
    """Selected object ids and the ByContour switch, or (None, None) on Esc."""
    key = "BBoxSize_ByContour"
    by_contour = Rhino.Input.Custom.OptionToggle(sc.sticky.get(key, True), "No", "Yes")

    go = Rhino.Input.Custom.GetObject()
    go.SetCommandPrompt("Pick objects for bounding box, Enter when done")
    go.AddOptionToggle("ByContour", by_contour)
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
            return None, None
        if go.ObjectsWerePreselected:
            # wait for Enter, so that the option can be switched
            go.EnablePreSelect(False, True)
            continue
        break

    sc.sticky[key] = by_contour.CurrentValue
    return [ref.ObjectId for ref in go.Objects()], by_contour.CurrentValue


HELP = ("ByContour — Yes: each outer closed curve is one panel, measured with all that lies in it; "
        "No: each group is measured on its own, an ungrouped object alone.")


def main():
    print(HELP)
    objs, by_contour = pick_objects()
    if not objs:
        return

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

    failed = 0
    rs.EnableRedraw(False)
    try:
        for part in parts:
            if not add_size_box(part, plane):
                failed += 1
    finally:
        rs.EnableRedraw(True)
        sc.doc.Views.Redraw()

    if failed:
        print("Bounding box creation failed for {} of {}.".format(failed, len(parts)))


def add_size_box(objs, plane):
    bb = rs.BoundingBox(objs, plane)
    if not bb:
        return False

    to_mm = Rhino.RhinoMath.UnitScale(sc.doc.ModelUnitSystem, Rhino.UnitSystem.Millimeters)
    tol = sc.doc.ModelAbsoluteTolerance

    x_len = bb[1].DistanceTo(bb[0])
    y_len = bb[3].DistanceTo(bb[0])
    z_len = bb[4].DistanceTo(bb[0])

    has_x = x_len >= tol
    has_y = y_len >= tol
    has_z = z_len >= tol

    if int(has_x) + int(has_y) + int(has_z) < 2:
        return False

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
    return True


if __name__ == "__main__":
    main()
