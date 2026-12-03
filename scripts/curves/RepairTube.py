# -*- coding: utf-8 -*-
"""Repair Tube — measured (Proliner) open curves of bent tubes rebuilt without zigzags, to loft and flatten them.
A new curve is built that a tube could have, as near to the measured one as it can be:
  1. the curve is put on the plane through its ends that fits it best;
  2. Symmetric = Yes: its two halves are averaged (mirror about the middle of the ends);
  3. the tube is described by its curvature along the length (not by points), so a zigzag would have to be in the bend
     itself; OneWay = Yes: the curvature keeps one sign (the tube bends one way only);
  4. least squares: near the measured points + curvature changing smoothly (Smooth) + the ends kept.
Smooth — bigger: rounder bends, farther from the measured curve. The ends stay exactly, so curves that met still meet.
The new curves go to the current layer, in the groups of their originals; DeleteInput = No keeps the originals.
No external modules (Rhino has no numpy): the solver is below.
"""
import math

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc
import System
from Rhino.Geometry import Curve, CurveKnotStyle, Point3d, Vector3d

STICKY = "RepairTube"
DEFAULTS = {"Smooth": 300.0, "Symmetric": True, "OneWay": True, "DeleteInput": False}
STEPS = 200  # points compared along the curve
KNOT_MM = 32.0  # a curvature value every so often along the tube (30..80 values)
POINTS = 40  # spans of the new curve: the same for every curve, the loft gets an even net
SMOOTH_MM = 3.6e4  # weight of the curvature's change at Smooth = 1
END_WEIGHT = 50.0
WARN_MM = 5.0  # off the plane / not symmetric: said when more than this


def solve(a, b):
    """x of a x = b (a — symmetric, positive), Gauss"""
    n = len(b)
    m = [list(a[i]) + [b[i]] for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        ri = m[i]
        for r in range(i + 1, n):
            f = m[r][i] / ri[i]
            if f:
                rr = m[r]
                for c in range(i, n + 1):
                    rr[c] -= f * ri[c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (m[i][n] - sum(m[i][c] * x[c] for c in range(i + 1, n))) / m[i][i]
    return x


def fit(u, v, smooth, one_way=True):
    """Points (x, y) of the repaired curve and its length. u, v — STEPS + 1 measured points evenly along the length,
    first (0, 0), last (chord, 0), bulge up, in mm"""
    chord, n = u[-1], STEPS
    length = sum(math.hypot(u[i + 1] - u[i], v[i + 1] - v[i]) for i in range(n))
    nk = max(30, min(80, int(length / KNOT_MM)))
    w = 1.0 / math.sqrt(n)
    ds = length / (nk - 1)
    wk = SMOOTH_MM * smooth / (math.sqrt(nk) * ds * ds)
    # value of the curvature at the steps = its two neighbour knots
    hat = []
    for i in range(n + 1):
        f = i * (nk - 1) / float(n)
        j = min(int(f), nk - 2)
        hat.append((j, f - j))
    # cumulative integral of every knot's hat (per unit of step length), at the middle of each step
    run, mids = [0.0] * nk, []
    for i in range(n):
        step = [0.0] * nk
        for e in (i, i + 1):
            j, f = hat[e]
            step[j] += (1 - f) / 2
            step[j + 1] += f / 2
        mids.append([r + s / 2 for r, s in zip(run, step)])
        run = [r + s for r, s in zip(run, step)]
    np = nk + 2  # curvatures, length, start angle

    def curve(p):
        h = p[nk] / n
        xs, ys, ths = [0.0], [0.0], []
        for m in mids:
            t = p[nk + 1] - h * sum(a * b for a, b in zip(m, p))
            ths.append(t)
            xs.append(xs[-1] + h * math.cos(t))
            ys.append(ys[-1] + h * math.sin(t))
        return xs, ys, ths

    def cost(p):
        xs, ys, _ = curve(p)
        c = w * w * sum((a - b) ** 2 + (d - e) ** 2 for a, b, d, e in zip(xs, u, ys, v))
        c += wk * wk * sum((p[i] - 2 * p[i + 1] + p[i + 2]) ** 2 for i in range(nk - 2))
        return c + END_WEIGHT ** 2 * ((xs[-1] - chord) ** 2 + ys[-1] ** 2)

    def normal(p):
        """JtJ, Jt r"""
        xs, ys, ths = curve(p)
        h = p[nk] / n
        a = [[0.0] * np for _ in range(np)]
        g = [0.0] * np

        def add(row, r, ww):
            ww *= ww
            for i in range(np):
                ri = row[i] * ww
                if ri:
                    g[i] += ri * r
                    ai = a[i]
                    for j in range(i, np):
                        ai[j] += ri * row[j]
        dx, dy = [0.0] * np, [0.0] * np
        for i in range(n):
            s, c = math.sin(ths[i]), math.cos(ths[i])
            dt = [-h * q for q in mids[i]] + [(ths[i] - p[nk + 1]) / p[nk], 1.0]
            for j in range(np):
                dx[j] -= h * s * dt[j]
                dy[j] += h * c * dt[j]
            dx[nk] += c / n
            dy[nk] += s / n
            add(dx, xs[i + 1] - u[i + 1], w)
            add(dy, ys[i + 1] - v[i + 1], w)
        add(dx, xs[-1] - chord, END_WEIGHT)
        add(dy, ys[-1], END_WEIGHT)
        for i in range(nk - 2):
            row = [0.0] * np
            row[i], row[i + 1], row[i + 2] = 1.0, -2.0, 1.0
            add(row, p[i] - 2 * p[i + 1] + p[i + 2], wk)
        for i in range(np):
            for j in range(i):
                a[i][j] = a[j][i]
        return a, g

    sag = max(max(v), 1e-3)
    p = [2 * sag / (chord * chord / 4 + sag * sag)] * nk + [length, 2 * math.atan(2 * sag / chord)]
    best, mu = cost(p), 1e-3
    for _ in range(200):  # 40 are too few: the curve stayed 10 mm off instead of 4
        a, g = normal(p)
        # at the limit (curvature 0) and pushed beyond it — left out of this step
        free = [i for i in range(np) if not (one_way and i < nk and p[i] <= 0 and g[i] > 0)]
        done = True
        for _ in range(12):
            # a curvature the step would take below 0 goes to 0, the others are solved again around it
            move, step = {}, list(free)
            while True:
                m = [[a[i][j] + (mu * a[i][i] + 1e-12 if i == j else 0.0) for j in step] for i in step]
                d = solve(m, [-g[i] - sum(a[i][j] * mj for j, mj in move.items()) for i in step])
                low = [i for i, di in zip(step, d) if one_way and i < nk and p[i] + di < 0]
                if not low:
                    break
                move.update((i, -p[i]) for i in low)
                step = [i for i in step if i not in move]
            q = list(p)
            for i, di in list(move.items()) + list(zip(step, d)):
                q[i] = max(0.0, p[i] + di) if one_way and i < nk else p[i] + di
            c = cost(q) if q[nk] > chord * 0.5 else best + 1
            if c < best:
                done = best - c < 1e-6 * best
                p, best, mu = q, c, max(mu / 5, 1e-9)
                break
            mu *= 5
        if done:
            break
    xs, ys, _ = curve(p)
    # the ends exactly: turn + scale of the whole (they are off by microns)
    e = math.hypot(xs[-1], ys[-1])
    cs, sn, k = xs[-1] / e, ys[-1] / e, chord / e
    return [(k * (x * cs + y * sn), k * (y * cs - x * sn)) for x, y in zip(xs, ys)], p[nk]


def even_points(crv, n):
    return [crv.PointAt(t) for t in crv.DivideByCount(n, True)]


def repair(crv, k, smooth, symmetric, one_way):
    """(new curve, {OffPlane, Asymmetry} in mm) or a message; k — model units in 1 mm"""
    if crv.IsClosed:
        return u"closed curve"
    pts = even_points(crv, STEPS)
    chord = pts[-1].DistanceTo(pts[0])
    if chord < 10 * k:
        return u"its ends are closer than 10 mm"
    x = pts[-1] - pts[0]
    x.Unitize()
    e1 = Vector3d(0, 0, 0)
    e1.PerpendicularTo(x)
    e1.Unitize()
    e2 = Vector3d.CrossProduct(x, e1)
    loc = [((p - pts[0]) * x, (p - pts[0]) * e1, (p - pts[0]) * e2) for p in pts]
    ang = 0.5 * math.atan2(2 * sum(b * c for _, b, c in loc), sum(b * b - c * c for _, b, c in loc))
    ca, sa = math.cos(ang), math.sin(ang)
    u = [a / k for a, _, _ in loc]
    v = [(b * ca + c * sa) / k for _, b, c in loc]
    off = max(abs(c * ca - b * sa) / k for _, b, c in loc)
    y = e1 * ca + e2 * sa
    if sum(v) < 0:
        v = [-q for q in v]
        y = -y
    c = u[-1]
    ru, rv = [c - q for q in reversed(u)], list(reversed(v))
    asym = max(math.hypot(a - b, d - e) for a, b, d, e in zip(u, ru, v, rv))
    if symmetric:
        u = [(a + b) / 2 for a, b in zip(u, ru)]
        v = [(a + b) / 2 for a, b in zip(v, rv)]
    flat, _ = fit(u, v, smooth, one_way)
    new = Rhino.Geometry.Polyline([pts[0] + x * (a * k) + y * (b * k) for a, b in flat]).ToNurbsCurve()
    q = even_points(new, POINTS)
    q[0], q[-1] = pts[0], pts[-1]
    t0 = new.PointAt(new.Domain.ParameterAt(0.5 / STEPS)) - pts[0]
    t1 = pts[-1] - new.PointAt(new.Domain.ParameterAt(1 - 0.5 / STEPS))
    t0.Unitize()
    t1.Unitize()
    out = Curve.CreateInterpolatedCurve(q, 3, CurveKnotStyle.Uniform, t0 * (new.GetLength() / POINTS),
                                        t1 * (new.GetLength() / POINTS))
    if out is None:
        return u"no curve through the points"
    return out, {"OffPlane": off, "Asymmetry": asym}


def deviation(old, new, n=500):
    """(largest, mean) distance of the points of old to new"""
    d = [new.PointAt(new.ClosestPoint(p)[1]).DistanceTo(p) for p in even_points(old, n)]
    return max(d), sum(d) / len(d)


def reversals(crv, n=500):
    """how many times the curve changes the way it bends (flatter than R 20 m is straight)"""
    flat, last, out = 1 / 20000.0 / mm(sc.doc), None, 0
    for t in crv.DivideByCount(n, True):
        v = crv.CurvatureAt(t)
        if v.Length < flat:
            continue
        if last is not None and v * last < 0:
            out += 1
        last = v
    return out


def mm(doc):
    return Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, doc.ModelUnitSystem)


def run(doc, ids, opts=None):
    """(new ids, report lines)"""
    o = dict(DEFAULTS)
    o.update(opts or {})
    k = mm(doc)
    out, lines = [], []
    for n, i in enumerate(ids):
        obj = doc.Objects.FindId(i)
        old = obj.Geometry
        r = repair(old, k, o["Smooth"], o["Symmetric"], o["OneWay"])
        if not isinstance(r, tuple):
            lines.append(u"Curve %d: skipped — %s" % (n + 1, r))
            continue
        new, info = r
        big, mean = deviation(old, new)
        lines.append(u"Curve %d: moved up to %.1f mm, %.1f mm on average; length %.1f -> %.1f mm; changes of bending "
                     u"direction %d -> %d" % (n + 1, big / k, mean / k, old.GetLength() / k, new.GetLength() / k,
                                              reversals(old), reversals(new)))
        if info["OffPlane"] > WARN_MM:
            lines.append(u"  WARNING: the curve is up to %.1f mm off its plane — the new one is flat" %
                         info["OffPlane"])
        if o["Symmetric"] and info["Asymmetry"] > WARN_MM:
            lines.append(u"  WARNING: the halves differ by up to %.1f mm — if the tube is not symmetric, "
                         u"Symmetric=No" % info["Asymmetry"])
        at = obj.Attributes.Duplicate()
        at.LayerIndex = doc.Layers.CurrentLayerIndex
        added = doc.Objects.AddCurve(new, at)
        if added == System.Guid.Empty:
            lines.append(u"  not added to the document")
            continue
        out.append(added)
        if o["DeleteInput"] and not doc.Objects.Delete(i, True):
            lines.append(u"  the measured curve could not be deleted (locked?)")
    return out, lines


HELP = (u"Repair Tube — Smooth: bigger — rounder bends, farther from the measured curve (default 300; 10 — close to it, lumpy); "
        u"Symmetric: Yes — the two halves are averaged; OneWay: Yes — the tube bends one way only; "
        u"DeleteInput: Yes — the measured curve is deleted; the new one goes to the current layer")


def get_options():
    """options or None (Esc); remembered in sc.sticky"""
    o = dict(DEFAULTS)
    o.update(sc.sticky.get(STICKY, {}))
    while True:
        go = Rhino.Input.Custom.GetOption()
        go.SetCommandPrompt(u"Repair options, Enter — repair")
        go.AcceptNothing(True)
        num = Rhino.Input.Custom.OptionDouble(o["Smooth"], 0.1, 1e5)
        go.AddOptionDouble("Smooth", num)
        toggles = {}
        for key in ("Symmetric", "OneWay", "DeleteInput"):
            toggles[key] = Rhino.Input.Custom.OptionToggle(o[key], "No", "Yes")
            go.AddOptionToggle(key, toggles[key])
        r = go.Get()
        if r == Rhino.Input.GetResult.Option:
            o["Smooth"] = num.CurrentValue
            for key, t in toggles.items():
                o[key] = t.CurrentValue
            sc.sticky[STICKY] = dict(o)
            continue
        return o if r == Rhino.Input.GetResult.Nothing else None


def main():
    print(HELP)
    ids = rs.GetObjects(u"Select the measured tube curves (open)", rs.filter.curve, preselect=True)
    if not ids:
        return
    o = get_options()
    if o is None:
        return
    Rhino.RhinoApp.SetCommandPrompt(u"Repairing...")
    new, lines = run(sc.doc, ids, o)
    rs.UnselectAllObjects()
    if new:
        rs.SelectObjects(new)
    for line in lines:
        print(line)
    sc.doc.Views.Redraw()


if __name__ == "__main__":
    main()
