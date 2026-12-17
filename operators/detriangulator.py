from collections import defaultdict, deque

import bmesh
import bpy
from mathutils.kdtree import KDTree


def _score(edge, uv_layers):
    """Prefer flat, convex quads with parallel sides and square corners."""
    if not edge.is_contiguous or edge.seam or not edge.smooth:
        return None
    left, right = edge.link_faces
    if any(f.hide or not f.select or len(f.verts) != 3 for f in (left, right)):
        return None
    if left.material_index != right.material_index or left.smooth != right.smooth:
        return None
    flatness = left.normal.dot(right.normal)
    if flatness < 0.7071:  # More than 45 degrees of bend
        return None

    first, second = edge.link_loops
    for layer in uv_layers:
        if (first[layer].uv != second.link_loop_next[layer].uv or
                second[layer].uv != first.link_loop_next[layer].uv):
            return None

    # Walk the perimeter in winding order, skipping the diagonal twice.
    a, b = first.link_loop_next.vert, first.link_loop_prev.vert
    c, d = second.link_loop_next.vert, second.link_loop_prev.vert
    if b == d:
        return None
    sides = (b.co - a.co, c.co - b.co, d.co - c.co, a.co - d.co)
    for side in sides:
        side.normalize()
    normal = left.normal + right.normal
    skew = 0.0
    for i, side in enumerate(sides):
        previous = sides[i - 1]
        if previous.cross(side).dot(normal) <= 0:
            return None
        cosine = abs(previous.dot(side))
        if cosine > 0.94:  # Reject slivers and nearly straight corners.
            return None
        skew += cosine
    alignment = -sides[0].dot(sides[2]) - sides[1].dot(sides[3])
    return flatness + alignment - skew


def _mirror_hints(bm, scores, choices, axis):
    """Match quad footprints across the local origin, even with flipped diagonals."""
    ambiguous = [e for e in scores if any(len(choices[f]) > 1 for f in e.link_faces)]
    if not ambiguous:
        return [], {}
    verts = list(bm.verts)
    tree = KDTree(len(verts))
    for i, v in enumerate(verts):
        tree.insert(v.co, i)
    tree.balance()
    tolerance = max(v.co.length for v in verts) * 1e-5
    cache = {}

    def mirror(v):
        if v not in cache:
            point = v.co.copy()
            point[axis] *= -1
            hits = tree.find_range(point, tolerance)
            cache[v] = verts[hits[0][1]] if len(hits) == 1 else None
        return cache[v]

    preferred, partners = [], {}
    for edge in ambiguous:
        first, second = edge.link_loops
        corners = (first.link_loop_next.vert, first.link_loop_prev.vert,
                   second.link_loop_next.vert, second.link_loop_prev.vert)
        reflected = tuple(map(mirror, corners))
        if None in reflected or len(set(reflected)) != 4 or set(reflected) == set(corners):
            continue
        if bm.faces.get(reflected) is not None:
            preferred.append(edge)
            continue
        for diagonal in (reflected[::2], reflected[1::2]):
            other = bm.edges.get(diagonal)
            if other is None or not other.is_manifold:
                continue
            if {v for f in other.link_faces for v in f.verts} != set(reflected):
                continue
            if any(len(f.verts) != 3 for f in other.link_faces):
                continue
            if other in scores:
                partners[edge] = other
                partners[other] = edge
            # A different split on the other side identifies the quad perimeter.
            if diagonal == reflected[1::2]:
                preferred.append(edge)
            break
    return sorted(preferred, key=scores.get, reverse=True), partners


def _diagonals(bm, symmetry):
    layers = list(bm.loops.layers.uv.values())
    choices = defaultdict(set)
    scores = {}
    for edge in bm.edges:
        if edge.hide or not edge.is_manifold:
            continue
        score = _score(edge, layers)
        if score is not None:
            scores[edge] = score
            for face in edge.link_faces:
                choices[face].add(edge)

    # Peel strips from their ends, including where loops terminate at poles.
    # Seed closed strips by shape when no triangle has a unique partner.
    ranked = sorted(scores, key=scores.get, reverse=True)
    ends = deque(e for e in ranked if any(len(choices[f]) == 1 for f in e.link_faces))
    partners = {}
    if symmetry != "NONE":
        preferred, partners = _mirror_hints(bm, scores, choices, "XYZ".index(symmetry))
        ends.extendleft(reversed(preferred))
    ranked.reverse()
    result = []
    while ends or ranked:
        edge = ends.popleft() if ends else ranked.pop()
        if edge not in scores:
            continue
        result.append(edge)
        for face in edge.link_faces:
            for other in choices.pop(face):
                del scores[other]
                one, two = other.link_faces
                neighbor = two if one == face else one
                choices[neighbor].remove(other)
                if len(choices[neighbor]) == 1:
                    ends.append(next(iter(choices[neighbor])))
        if edge in partners:
            ends.appendleft(partners[edge])
    return result


class RIRY_OT_detriangulator(bpy.types.Operator):
    bl_idname = "riry.detriangulator"
    bl_label = "De-Triangulator"
    bl_description = "Dissolve likely quad diagonals between selected triangles"
    bl_options = {"REGISTER", "UNDO"}

    symmetry: bpy.props.EnumProperty(
        name="Symmetry",
        description="Reference matching topology across a local axis for ambiguous pairs",
        items=[("NONE", "Off", "Use local geometry only"),
               ("X", "X", "Mirror across X"), ("Y", "Y", "Mirror across Y"),
               ("Z", "Z", "Mirror across Z")],
        default="X",
    )

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        count = 0
        for obj in context.objects_in_mode_unique_data:
            mesh = obj.data
            bm = bmesh.from_edit_mesh(mesh)
            bm.normal_update()
            edges = _diagonals(bm, self.symmetry)
            if edges:
                bmesh.ops.dissolve_edges(bm, edges=edges, use_verts=False)
                count += len(edges)
                bmesh.update_edit_mesh(mesh)
        if not count:
            self.report({"INFO"}, "No suitable selected triangle pairs")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Dissolved {count} diagonals")
        return {"FINISHED"}
