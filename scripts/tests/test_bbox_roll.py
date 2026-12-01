# -*- coding: utf-8 -*-
"""Check of the roll length in sizes/BoundingBoxWithSize_Rhino8_CPlane.py. No Rhino: python3 <this file>"""
import ast
import io
import os

path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "sizes", "BoundingBoxWithSize_Rhino8_CPlane.py")
tree = ast.parse(io.open(path, encoding="utf-8").read())
tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)
             and n.name in ("shelves", "pack", "roll_length", "list_text")]
M = {"ROLLS": (2500.0, 2000.0, 1500.0), "FIT": 0.5}
exec(compile(tree, path, "exec"), M)
length = M["roll_length"]

two = [(1000, 600), (1000, 500)]
assert length(two, 2000, False) == (600, [])        # side by side in one row
assert length(two, 1500, False) == (1100, [])       # one under the other
assert length([(1500, 700)], 1500, False) == (700, [])  # exactly the roll width
assert length([(1800, 400)], 1500, False) == (None, [1])
assert length([(1800, 400)], 1500, True) == (1800, [])  # turned
assert length([(1800, 1600)], 1500, True) == (None, [1])
assert length([(700, 2400)], 2500, True) == (700, [])   # lying across the roll is shorter
text = M["list_text"]([(1800, 400)])
assert u"Rotolo 2.50 m: 0.40 m" in text and u"Rotolo 1.50 m: non entra: 1)" in text, text

# places: inside the roll, inside the length, no two pieces overlap, turned pieces keep their size
sizes = [(1235, 678), (500, 400), (1000, 1000), (300, 1900), (900, 200)]
for roll in (2500, 2000, 1500):
    for rotate in (False, True):
        used, places, wide = M["pack"](sizes, roll, rotate)
        if wide:
            continue
        rects = [(x, y, x + (h if t else w), y + (w if t else h)) for (w, h), (x, y, t) in zip(sizes, places)]
        assert all(r[0] >= 0 and r[2] <= roll + 0.5 and r[1] >= 0 and r[3] <= used for r in rects), rects
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)
print("OK")
