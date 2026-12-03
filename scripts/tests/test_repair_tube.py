# -*- coding: utf-8 -*-
"""Check of the solver in curves/RepairTube.py. No Rhino: python3 <this file>"""
import ast
import io
import math
import os
import random

path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "curves", "RepairTube.py")
tree = ast.parse(io.open(path, encoding="utf-8").read())
tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("solve", "fit")
             or isinstance(n, ast.Assign) and n.targets[0].id in ("STEPS", "KNOT_MM", "SMOOTH_MM", "END_WEIGHT")]
M = {"math": math}
exec(compile(tree, path, "exec"), M)

# a tube: straight, bend R 300, straight, bend R 300, straight; with 2 mm zigzags
random.seed(1)
n, xs, ys, th = M["STEPS"], [0.0], [0.0], 1.0
for i in range(n):
    s = i * 2400.0 / n
    if 400 < s < 700 or 1700 < s < 2000:
        th -= 12 / 300.0
    xs.append(xs[-1] + 12 * math.cos(th))
    ys.append(ys[-1] + 12 * math.sin(th))
a, c = math.atan2(ys[-1], xs[-1]), math.hypot(xs[-1], ys[-1])
true = [(x * math.cos(a) + y * math.sin(a), y * math.cos(a) - x * math.sin(a)) for x, y in zip(xs, ys)]
noisy = [(x, y + (2 * (-1) ** i if 0 < i < n else 0)) for i, (x, y) in enumerate(true)]
got, _ = M["fit"]([p[0] for p in noisy], [p[1] for p in noisy], 100.0)


def to_line(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


off = [min(to_line(p, a, b) for a, b in zip(got, got[1:])) for p in true]
assert max(math.hypot(got[0][0], got[0][1]), math.hypot(got[-1][0] - c, got[-1][1])) < 1e-6  # ends exact
assert sum(off) / len(off) < 1.5, sum(off) / len(off)
turn = [(got[i + 1][0] - got[i][0]) * (got[i + 2][1] - got[i + 1][1])
        - (got[i + 1][1] - got[i][1]) * (got[i + 2][0] - got[i + 1][0]) for i in range(n - 1)]
assert max(turn) < 1e-6 * 144, max(turn)  # bends one way only
print("OK, mean %.2f mm" % (sum(off) / len(off)))
