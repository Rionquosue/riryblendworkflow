"""Run with blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_detriangulator.py."""

import math
import sys
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import operators
import ui


def build(coords, faces):
    bm.clear()
    verts = [bm.verts.new((*p, 0)) for p in coords]
    for face in faces:
        bm.faces.new([verts[i] for i in face]).select_set(True)
    bmesh.update_edit_mesh(mesh)


def check(quads):
    before = sum(len(f.verts) == 4 for f in bm.faces)
    status = bpy.ops.riry.detriangulator()
    assert status == ({"FINISHED"} if quads else {"CANCELLED"})
    assert sum(len(f.verts) == 4 for f in bm.faces) == before + quads


operators.register()
ui.register()
mesh = bpy.context.object.data
assert not bpy.ops.riry.detriangulator.poll()
bpy.ops.object.mode_set(mode="EDIT")
bm = bmesh.from_edit_mesh(mesh)

# Alternating triangulation across a rectangular grid.
coords = [(x, y) for y in range(5) for x in range(7)]
faces = []
for i in range(28):
    if i % 7 != 6:
        a, b, c, d = i, i + 1, i + 8, i + 7
        if i % 2:
            a, b, c, d = b, c, d, a
        faces.extend(((a, b, c), (c, d, a)))
build(coords, faces)
check(24)
assert len(bm.verts) == 35 and all(e.calc_length() == 1 for e in bm.edges)
check(0)

# Three quad strips meet at a valence-three pole. Preserve the three spokes.
ring = [(math.cos(i * math.pi / 3), math.sin(i * math.pi / 3)) for i in range(6)]
build(ring + [(0, 0)], [(6, 0, 2), (0, 1, 2), (6, 2, 4), (2, 3, 4), (6, 4, 0), (4, 5, 0)])
check(3)
assert all(any(v.co.length == 0 for v in f.verts) for f in bm.faces)

# A closed, curved strip has no boundary along the direction of travel.
bm.clear()
rings = [[bm.verts.new((math.cos(i * math.pi / 8), math.sin(i * math.pi / 8), z))
          for i in range(16)] for z in (0, 1)]
for i in range(16):
    a, b = rings[0][i - 1], rings[0][i]
    c, d = rings[1][i], rings[1][i - 1]
    bm.faces.new((a, b, c)).select_set(True)
    bm.faces.new((a, c, d)).select_set(True)
bmesh.update_edit_mesh(mesh)
check(16)
assert all(e.calc_length() <= 1 for e in bm.edges)

build([(0, 0), (1, 0), (1, 1), (0, 1)], [(0, 1, 2), (2, 3, 0)])
edge = next(e for e in bm.edges if e.is_manifold)
edge.seam = True
check(0)
edge.seam = False
edge.link_faces[0].select_set(False)
check(0)
edge.link_faces[0].select_set(True)
uv = bm.loops.layers.uv.verify()
edge.link_loops[0][uv].uv.x = 1
check(0)
assert len(bm.faces) == 2
# Two competing diagonals. Only the less square pair has a mirrored quad.
fan = [(2, 0)] + [(2 + math.cos(math.radians(a)), math.sin(math.radians(a)))
                  for a in (0, 45, 90, 150)]
tris = [(0, 1, 2), (0, 2, 3), (0, 3, 4)]
for axis in ("X", "Y", "NONE"):
    points = fan + [(-x, y) for x, y in fan]
    if axis == "Y":
        points = [(y, x) for x, y in points]
    build(points, tris + [(5, 9, 8, 7)])
    bm.verts.ensure_lookup_table()
    ref = next(f for f in bm.faces if len(f.verts) == 4)
    ref.select_set(False)
    assert bpy.ops.riry.detriangulator(symmetry=axis) == {"FINISHED"}
    assert ref.is_valid and not ref.select
    assert (bm.edges.get((bm.verts[0], bm.verts[3])) is None) == (axis != "NONE")
# Both sides triangulated, with opposite splits across the intended quad.
build(fan + [(-x, y) for x, y in fan], tris + [(5, 7, 6), (5, 9, 7), (7, 9, 8)])
bm.verts.ensure_lookup_table()
check(2)
assert bm.edges.get((bm.verts[0], bm.verts[3])) is None
assert bm.edges.get((bm.verts[7], bm.verts[9])) is None


bpy.ops.object.mode_set(mode="OBJECT")
ui.unregister()
operators.unregister()
