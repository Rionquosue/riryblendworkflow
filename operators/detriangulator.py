from collections import defaultdict, deque

import bmesh
import bpy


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


def _diagonals(bm):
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
    return result


class RIRY_OT_detriangulator(bpy.types.Operator):
    bl_idname = "riry.detriangulator"
    bl_label = "De-Triangulator"
    bl_description = "Dissolve likely quad diagonals between selected triangles"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        count = 0
        for obj in context.objects_in_mode_unique_data:
            mesh = obj.data
            bm = bmesh.from_edit_mesh(mesh)
            bm.normal_update()
            edges = _diagonals(bm)
            if edges:
                bmesh.ops.dissolve_edges(bm, edges=edges, use_verts=False)
                count += len(edges)
                bmesh.update_edit_mesh(mesh)
        if not count:
            self.report({"INFO"}, "No suitable selected triangle pairs")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Dissolved {count} diagonals")
        return {"FINISHED"}
