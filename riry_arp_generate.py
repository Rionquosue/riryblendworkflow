"""Tag bones of an existing armature with Auto-Rig Pro roles and build an ARP rig.

* Each pose bone gets a role (Hips, Spine, Upper arm, Thumb 2, ...). Sides come
  from the bone name (.L, _l, Left...) or, failing that, from which side of the
  armature's X axis the bone sits on.
* Generate ARP rig appends Auto-Rig Pro's human armature, sets the spine and
  neck counts, places every reference bone on the tagged bone it stands for
  (untagged references follow their nearest placed parent), runs Match to Rig,
  then moves the meshes' weights from the tagged bones onto the ARP deform
  bones that lie along them, and points the Armature modifiers at the new rig.

The scene is checked before anything is created; if Auto-Rig Pro fails part
way, everything it added is removed again. The original armature is hidden,
not deleted.

Everything is driven from the 3D View sidebar (N panel) > Riry Tools.
"""

import re

import bpy
from bpy.props import BoolProperty, EnumProperty
from mathutils import Matrix, Vector


ROLE_PROPERTY = "riry_arp_role"

# (role id, label, ARP reference bone base name). Chain roles have no base name.
_CENTER_ROLES = (
    ("ROOT", "Hips / Root", "root_ref"),
    ("SPINE", "Spine (any count)", None),
    ("NECK", "Neck (any count)", None),
    ("HEAD", "Head", "head_ref"),
    ("JAW", "Jaw (face)", "jaw_ref"),
)
_FINGERS = ("THUMB", "INDEX", "MIDDLE", "RING", "PINKY")
_SIDED_ROLES = (
    ("SHOULDER", "Shoulder / Clavicle", "shoulder_ref"),
    ("UPPER_ARM", "Upper arm", "arm_ref"),
    ("FOREARM", "Forearm", "forearm_ref"),
    ("HAND", "Hand", "hand_ref"),
    *(
        (f"{finger}_META", f"{finger.title()} metacarpal", f"{finger.lower()}1_base_ref")
        for finger in _FINGERS[1:]
    ),
    *(
        (f"{finger}_{index}", f"{finger.title()} {index}", f"{finger.lower()}{index}_ref")
        for finger in _FINGERS
        for index in (1, 2, 3)
    ),
    ("THIGH", "Thigh", "thigh_ref"),
    ("SHIN", "Shin / Calf", "leg_ref"),
    ("FOOT", "Foot", "foot_ref"),
    ("TOES", "Toes", "toes_ref"),
    ("EYE", "Eye (face)", "c_eye_ref"),
)
ROLE_LABELS = {role: label for role, label, _base in _CENTER_ROLES + _SIDED_ROLES}
ROLE_REFERENCE = {role: base for role, _label, base in _CENTER_ROLES + _SIDED_ROLES}
SIDED_ROLES = frozenset(role for role, _label, _base in _SIDED_ROLES)
CHAIN_ROLES = frozenset({"SPINE", "NECK"})
FACE_ROLES = frozenset({"JAW", "EYE"})
# Roles placed by position only; ARP keeps its own direction and length.
POINT_ROLES = frozenset({"EYE"})
REQUIRED_ROLES = ("ROOT", "NECK", "HEAD", "UPPER_ARM", "FOREARM", "HAND", "THIGH", "SHIN", "FOOT")

# "Fill chain" walks down the hierarchy assigning the next role of these.
FILL_CHAINS = (
    ("SHOULDER", "UPPER_ARM", "FOREARM", "HAND"),
    ("THIGH", "SHIN", "FOOT", "TOES"),
    ("NECK", "HEAD"),
    ("THUMB_1", "THUMB_2", "THUMB_3"),
    *((f"{finger}_META", f"{finger}_1", f"{finger}_2", f"{finger}_3") for finger in _FINGERS[1:]),
)

# Reference bones positioned from another reference rather than their ARP parent.
_ANCHOR_OVERRIDES = (
    (re.compile(r"^(foot_heel|foot_bank_01|foot_bank_02)_ref(\.[lr])$"), "foot_ref"),
    (re.compile(r"^(eye_offset_ref|c_eye_ref_track|eyelid_.*_ref)(\.[lr])$"), "c_eye_ref"),
)
_GROUND_REFS = re.compile(r"^(foot_heel|foot_bank_01|foot_bank_02)_ref(\.[lr])$")

_ARP_RIG_PRESET = "human"
_ARP_DEFAULT_SPINE_COUNT = 3
_ARP_DEFAULT_NECK_COUNT = 1
_SIDE_NAMES = {".l": "left", ".r": "right"}
_MAX_LISTED_PROBLEMS = 8
_MIN_JOINT_BEND = 0.01  # radians


class RiryARPGenerateError(RuntimeError):
    """A problem the user can fix in the scene before generating."""


_ROLE_ENUM_ITEMS = [("NONE", "None", "Not part of the ARP rig")] + [
    (role, label, f"Becomes the Auto-Rig Pro {label.lower()} reference")
    for role, label, _base in _CENTER_ROLES + _SIDED_ROLES
]


def bone_role(pose_bone):
    return getattr(pose_bone, ROLE_PROPERTY, "NONE")


def is_arp_rig(obj):
    return obj is not None and obj.type == "ARMATURE" and obj.data.bones.get("c_traj") is not None


def _arp_available():
    try:
        bpy.ops.arp.append_arp.get_rna_type()
        bpy.ops.arp.match_to_rig.get_rna_type()
        return True
    except (AttributeError, KeyError):
        return False


def side_from_name(name):
    """Return '.l', '.r' or None from common naming conventions."""
    base = name.rsplit(":", 1)[-1].lower()
    for side, short, word in ((".l", "l", "left"), (".r", "r", "right")):
        if word in base:
            return side
        if re.search(rf"(?:^|[._\- ]){short}$", base) or re.match(rf"{short}[._\- ]", base):
            return side
    return None


def _depth(bone):
    depth = 0
    while bone.parent is not None:
        bone = bone.parent
        depth += 1
    return depth


def _chain_reference_names(role, count):
    if role == "SPINE":
        return [f"spine_{index:02d}_ref.x" for index in range(1, count + 1)]
    # ARP's neck chain is subneck_1 .. subneck_n-1, then neck_ref.x into the head.
    return [f"subneck_{index}_ref.x" for index in range(1, count)] + ["neck_ref.x"]


def _mirror(matrix, point):
    local = matrix.inverted() @ point
    return matrix @ Vector((-local.x, local.y, local.z))


def build_plan(armature, add_face=True):
    """Work out where every ARP reference bone goes. Nothing is changed.

    Returns a dict with ``targets`` (reference name -> (head, tail, kind) in
    world space), ``sources`` (reference name -> tagged bone name),
    ``spine_count``, ``neck_count``, ``tagged`` (count), ``problems`` and
    ``notes``. Generation is only allowed when ``problems`` is empty.
    """
    problems = []
    notes = []
    matrix = armature.matrix_world
    bones = armature.data.bones
    size = max(max(armature.dimensions), 1.0e-6)
    centre_tolerance = 1.0e-4 * size

    groups = {}
    tagged = 0
    for pose_bone in armature.pose.bones:
        role = bone_role(pose_bone)
        if role == "NONE":
            continue
        tagged += 1
        bone = bones[pose_bone.name]
        side = ".x"
        if role in SIDED_ROLES:
            x = bone.head_local.x
            by_position = None if abs(x) <= centre_tolerance else (".l" if x > 0 else ".r")
            by_name = side_from_name(bone.name)
            if by_name and by_position and by_name != by_position:
                problems.append(
                    f"'{bone.name}' is named {_SIDE_NAMES[by_name]} but sits on the "
                    f"{_SIDE_NAMES[by_position]} (ARP left is +X, character facing -Y)"
                )
                continue
            side = by_name or by_position
            if side is None:
                problems.append(f"Can't tell which side '{bone.name}' is on: name it .L/.R or move it off the centre line")
                continue
        if role in FACE_ROLES and not add_face:
            problems.append(f"'{bone.name}' is tagged {ROLE_LABELS[role]}: enable Add face or clear the role")
            continue
        groups.setdefault((role, side), []).append(bone)

    for (role, side), members in groups.items():
        if role not in CHAIN_ROLES and len(members) > 1:
            names = ", ".join(f"'{bone.name}'" for bone in members)
            where = "" if side == ".x" else f" ({_SIDE_NAMES[side]})"
            problems.append(f"{names} are all tagged {ROLE_LABELS[role]}{where}; only one bone may be")

    for role in REQUIRED_ROLES:
        if role in SIDED_ROLES:
            if (role, ".l") not in groups and (role, ".r") not in groups:
                problems.append(f"No bone is tagged {ROLE_LABELS[role]}")
        elif (role, ".x") not in groups:
            problems.append(f"No bone is tagged {ROLE_LABELS[role]}")

    targets = {}
    sources = {}

    def add_target(reference, bone, kind):
        targets[reference] = (matrix @ bone.head_local, matrix @ bone.tail_local, kind)
        sources[reference] = bone.name

    counts = {}
    for role in CHAIN_ROLES:
        members = sorted(groups.get((role, ".x"), []), key=_depth)
        for previous, current in zip(members, members[1:]):
            if _depth(previous) == _depth(current):
                problems.append(
                    f"'{previous.name}' and '{current.name}' are both tagged {ROLE_LABELS[role]} "
                    "at the same hierarchy level; tag one chain"
                )
        counts[role] = len(members)
        for reference, bone in zip(_chain_reference_names(role, len(members)), members):
            add_target(reference, bone, "SEGMENT")

    for (role, side), members in groups.items():
        if role in CHAIN_ROLES or len(members) != 1:
            continue
        kind = "POINT" if role in POINT_ROLES else "SEGMENT"
        add_target(ROLE_REFERENCE[role] + side, members[0], kind)

    for role in SIDED_ROLES:
        for side, other in ((".l", ".r"), (".r", ".l")):
            if (role, side) in groups or (role, other) not in groups:
                continue
            reference = ROLE_REFERENCE[role] + other
            if reference not in targets:
                continue
            head, tail, kind = targets[reference]
            targets[ROLE_REFERENCE[role] + side] = (_mirror(matrix, head), _mirror(matrix, tail), kind)
            notes.append(f"{ROLE_LABELS[role]} ({_SIDE_NAMES[side]}) mirrored from the {_SIDE_NAMES[other]} side")

    for side in (".l", ".r"):
        foot = targets.get("foot_ref" + side)
        if foot is None:
            continue
        toes = targets.get("toes_ref" + side)
        forward = (toes[1] if toes else foot[1]) - foot[0]
        if forward.y > 1.0e-4 * size:
            problems.append("The feet point toward +Y; ARP needs the character facing -Y (rotate it 180° and apply rotation)")
            break

    # ARP's IK needs a slight bend to know which way the elbows and knees fold.
    for upper, lower, joint in (("arm_ref", "forearm_ref", "elbow"), ("thigh_ref", "leg_ref", "knee")):
        for side in (".l", ".r"):
            first, second = targets.get(upper + side), targets.get(lower + side)
            if first is None or second is None:
                continue
            a, b = first[1] - first[0], second[1] - second[0]
            if a.length > 0 and b.length > 0 and a.angle(b) < _MIN_JOINT_BEND:
                notes.append(f"The {_SIDE_NAMES[side]} {joint} is perfectly straight; bend it slightly so IK folds the right way")

    return {
        "targets": targets,
        "sources": sources,
        "spine_count": 1 + counts.get("SPINE", 0),
        "neck_count": max(counts.get("NECK", 0), 1),
        "tagged": tagged,
        "problems": problems,
        "notes": notes,
    }


def _similarity(head0, tail0, head1, tail1):
    """Map a bone from (head0, tail0) to (head1, tail1): move, turn, scale."""
    direction0 = tail0 - head0
    direction1 = tail1 - head1
    if direction0.length < 1.0e-9 or direction1.length < 1.0e-9:
        return (lambda point: point - head0 + head1), Matrix.Identity(3)
    scale = direction1.length / direction0.length
    rotation = direction0.rotation_difference(direction1).to_matrix()
    return (lambda point: head1 + rotation @ ((point - head0) * scale)), rotation


def _translation(head0, head1):
    return (lambda point: point - head0 + head1), Matrix.Identity(3)


def _anchor_name(name):
    for pattern, anchor in _ANCHOR_OVERRIDES:
        match = pattern.match(name)
        if match:
            return anchor + match.group(2)
    return None


def position_references(rig, plan):
    """Place ARP reference bones. The rig must be in Edit Mode."""
    edit_bones = rig.data.edit_bones
    missing = [name for name in plan["targets"] if edit_bones.get(name) is None]
    if missing:
        raise RiryARPGenerateError("Auto-Rig Pro did not create reference bones: " + ", ".join(sorted(missing)))

    to_local = rig.matrix_world.inverted()
    references = sorted((bone for bone in edit_bones if "_ref" in bone.name), key=_depth)
    snapshot = {bone.name: (bone.head.copy(), bone.tail.copy(), bone.z_axis.copy()) for bone in references}

    transforms = {}
    for name, (head, tail, kind) in plan["targets"].items():
        head0, tail0, _z = snapshot[name]
        head1, tail1 = to_local @ head, to_local @ tail
        if kind == "POINT":
            transforms[name] = _translation(head0, head1)
        else:
            transforms[name] = _similarity(head0, tail0, head1, tail1)

    for bone in references:
        if bone.name in transforms:
            continue
        anchor = _anchor_name(bone.name)
        if anchor not in transforms:
            anchor = None
            parent = bone.parent
            while parent is not None:
                if parent.name in transforms:
                    anchor = parent.name
                    break
                parent = parent.parent
        if anchor is None and "head_ref.x" in transforms:
            # ARP's face references hang off control bones, not other references.
            anchor = "head_ref.x"
        if anchor is not None:
            transforms[bone.name] = transforms[anchor]

    placed = {}
    for bone in references:
        if bone.name not in transforms:
            continue
        head0, tail0, z_axis0 = snapshot[bone.name]
        mapping, rotation = transforms[bone.name]
        if bone.name in plan["targets"] and plan["targets"][bone.name][2] == "SEGMENT":
            head, tail, _kind = plan["targets"][bone.name]
            placed[bone.name] = (to_local @ head, to_local @ tail, rotation @ z_axis0)
        else:
            placed[bone.name] = (mapping(head0), mapping(tail0), rotation @ z_axis0)

    for side in (".l", ".r"):
        feet = [placed.get("foot_ref" + side), placed.get("toes_ref" + side)]
        heights = [value[1].z for value in feet if value is not None]
        if not heights:
            continue
        ground = min(heights)
        for name, (head, tail, z_axis) in list(placed.items()):
            if _GROUND_REFS.match(name) and name.endswith(side):
                placed[name] = (Vector((head.x, head.y, ground)), Vector((tail.x, tail.y, ground)), z_axis)

    # ARP rigs edit with X-mirror on; it would copy each side onto the other.
    use_mirror_x = rig.data.use_mirror_x
    rig.data.use_mirror_x = False
    try:
        _apply_placement(references, placed, plan["targets"])
    finally:
        rig.data.use_mirror_x = use_mirror_x
    return len(placed)


def _apply_placement(references, placed, targets):
    for bone in references:
        if bone.name in placed:
            bone.head, bone.tail, _z = placed[bone.name]
    # Connected bones share a joint: a placed child decides it, else the parent does.
    for bone in references:
        if bone.use_connect and bone.parent is not None:
            if bone.name in targets:
                bone.parent.tail = bone.head.copy()
            else:
                bone.head = bone.parent.tail.copy()
    for bone in references:
        if bone.name in placed:
            bone.align_roll(placed[bone.name][2])


def _distance_to_segment(point, head, tail):
    direction = tail - head
    length_squared = direction.length_squared
    if length_squared < 1.0e-18:
        return (point - head).length
    factor = max(0.0, min(1.0, (point - head).dot(direction) / length_squared))
    return (point - (head + direction * factor)).length


def _deform_segments(rig):
    matrix = rig.matrix_world
    return [
        (bone.name, matrix @ bone.head_local, matrix @ bone.tail_local)
        for bone in rig.data.bones
        if bone.use_deform
    ]


def weight_targets(armature, rig, plan, merge_untagged=True):
    """Map each source bone name to the ARP deform bones its weights go to.

    Returns (mapping, notes). A tagged bone's weights go to the deform bones
    lying along its placed reference bone; untagged bones follow their nearest
    tagged ancestor when ``merge_untagged`` is set.
    """
    notes = []
    deform = _deform_segments(rig)
    if not deform:
        raise RiryARPGenerateError(f"'{rig.name}' has no deform bones")
    rig_bones = rig.data.bones
    matrix = rig.matrix_world
    mapping = {}
    for reference, bone_name in plan["sources"].items():
        reference_bone = rig_bones.get(reference)
        if reference_bone is None:
            raise RiryARPGenerateError(f"Reference bone '{reference}' is missing after Match to Rig")
        head = matrix @ reference_bone.head_local
        tail = matrix @ reference_bone.tail_local
        tolerance = max(1.0e-4, 0.02 * (tail - head).length)
        along = [
            segment
            for segment in deform
            if _distance_to_segment(segment[1], head, tail) <= tolerance
            and _distance_to_segment(segment[2], head, tail) <= tolerance
        ]
        if not along:
            middle = (head + tail) * 0.5
            nearest = min(deform, key=lambda segment: _distance_to_segment(middle, segment[1], segment[2]))
            along = [nearest]
            notes.append(f"'{bone_name}' weights went to the nearest ARP bone '{nearest[0]}'")
        mapping[bone_name] = along

    if merge_untagged:
        merged = 0
        for bone in armature.data.bones:
            if bone.name in mapping:
                continue
            parent = bone.parent
            while parent is not None and parent.name not in mapping:
                parent = parent.parent
            if parent is not None:
                mapping[bone.name] = mapping[parent.name]
                merged += 1
        if merged:
            notes.append(f"{merged} untagged bones merged into their tagged parent's ARP bones")
    return mapping, notes


def skinned_meshes(armature):
    return [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and any(modifier.type == "ARMATURE" and modifier.object == armature for modifier in obj.modifiers)
    ]


def _compute_mesh_weights(obj, mapping):
    """Return (source group names, {target group: {vertex: weight}}) without changing anything."""
    groups = obj.vertex_groups
    index_to_name = {group.index: group.name for group in groups}
    sources = {name for name in index_to_name.values() if name in mapping}
    target_names = {segment[0] for name in sources for segment in mapping[name]}
    result = {name: {} for name in target_names}

    # A mesh may already have a group named like an ARP bone; keep its weights.
    kept = {index for index, name in index_to_name.items() if name in target_names and name not in sources}
    matrix = obj.matrix_world
    for vertex in obj.data.vertices:
        position = None
        for element in vertex.groups:
            name = index_to_name.get(element.group)
            if element.group in kept:
                bucket = result[name]
                bucket[vertex.index] = bucket.get(vertex.index, 0.0) + element.weight
            if name not in sources or element.weight <= 0.0:
                continue
            segments = mapping[name]
            if len(segments) == 1:
                target = segments[0][0]
            else:
                if position is None:
                    position = matrix @ vertex.co
                target = min(segments, key=lambda segment: _distance_to_segment(position, segment[1], segment[2]))[0]
            bucket = result[target]
            bucket[vertex.index] = bucket.get(vertex.index, 0.0) + element.weight
    return sources, result


def transfer_weights(armature, rig, mapping, meshes):
    """Move weights onto the ARP bones and retarget the meshes. Returns groups moved."""
    computed = [(obj, *_compute_mesh_weights(obj, mapping)) for obj in meshes]
    moved = 0
    for obj, sources, targets in computed:
        for name in sources | set(targets):
            group = obj.vertex_groups.get(name)
            if group is not None:
                obj.vertex_groups.remove(group)
        for name, weights in targets.items():
            group = obj.vertex_groups.new(name=name)
            for vertex_index, weight in weights.items():
                group.add([vertex_index], min(weight, 1.0), "REPLACE")
        moved += len(sources)
        for modifier in obj.modifiers:
            if modifier.type == "ARMATURE" and modifier.object == armature:
                modifier.object = rig
        if obj.parent == armature:
            world = obj.matrix_world.copy()
            obj.parent = rig
            obj.parent_type = "OBJECT"
            obj.matrix_world = world
    return moved


_TRACKED_DATA = ("objects", "collections", "armatures", "meshes", "curves", "actions", "materials", "node_groups", "texts", "images")


def _snapshot_ids():
    return {attribute: set(getattr(bpy.data, attribute)) for attribute in _TRACKED_DATA}


def _remove_new_ids(snapshot):
    for attribute in _TRACKED_DATA:
        collection = getattr(bpy.data, attribute)
        for item in list(collection):
            if item not in snapshot[attribute]:
                try:
                    collection.remove(item)
                except (ReferenceError, RuntimeError):
                    pass


def _select_reference(rig, name):
    edit_bones = rig.data.edit_bones
    for bone in edit_bones:
        bone.select = bone.select_head = bone.select_tail = False
    bone = edit_bones[name]
    bone.select = bone.select_head = bone.select_tail = True
    edit_bones.active = bone


def _set_limb_option(rig, reference, **options):
    _select_reference(rig, reference)
    result = bpy.ops.arp.show_limb_params("EXEC_DEFAULT", load_settings_when_exec=False, **options)
    if result != {"FINISHED"}:
        raise RiryARPGenerateError(f"Auto-Rig Pro Limb Options failed for {reference}")
    if rig.mode != "EDIT":
        bpy.ops.arp.edit_ref()


def _move_rig_to(rig, location):
    top = rig
    while top.parent is not None:
        top = top.parent
    top.location += location - rig.matrix_world.translation
    bpy.context.view_layer.update()


def build_arp_rig(context, armature, plan, add_face):
    """Append the ARP human rig, place its references and Match to Rig."""
    for obj in context.view_layer.objects:
        obj.select_set(False)
    before = set(bpy.data.objects)
    if bpy.ops.arp.append_arp(rig_preset=_ARP_RIG_PRESET) != {"FINISHED"}:
        raise RiryARPGenerateError("Auto-Rig Pro could not append its human rig")
    rig = context.view_layer.objects.active
    if rig is None or rig in before or not is_arp_rig(rig):
        raise RiryARPGenerateError("Auto-Rig Pro did not leave its new rig active")
    # Keep the character centred on the rig's own X axis, which ARP mirrors across.
    _move_rig_to(rig, armature.matrix_world.translation.copy())

    bpy.ops.arp.edit_ref()
    if rig.mode != "EDIT":
        raise RiryARPGenerateError("Could not enter Auto-Rig Pro reference editing")
    if plan["spine_count"] != _ARP_DEFAULT_SPINE_COUNT:
        _set_limb_option(rig, "root_ref.x", limb_type="spine", side=".x", spine_count=plan["spine_count"])
    if plan["neck_count"] != _ARP_DEFAULT_NECK_COUNT:
        _set_limb_option(rig, "neck_ref.x", limb_type="neck", side=".x", neck_count=plan["neck_count"])
    if add_face:
        _set_limb_option(rig, "head_ref.x", limb_type="head", side=".x", facial=True)

    position_references(rig, plan)
    bpy.ops.object.mode_set(mode="POSE")
    if bpy.ops.arp.match_to_rig("EXEC_DEFAULT") != {"FINISHED"}:
        raise RiryARPGenerateError("Auto-Rig Pro Match to Rig failed")
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


class RIRY_OT_arp_generate_rig(bpy.types.Operator):
    bl_idname = "riry.arp_generate_rig"
    bl_label = "Generate ARP rig"
    bl_description = (
        "Build an Auto-Rig Pro rig on the tagged bones and move the meshes' weights onto it. "
        "The original armature is hidden, not deleted"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "ARMATURE" and not is_arp_rig(obj) and _arp_available()

    def execute(self, context):
        armature = context.active_object
        scene = context.scene
        add_face = scene.riry_arp_add_face
        if armature.library is not None or armature.data.library is not None:
            self.report({"ERROR"}, "The armature is linked from a library; make it local first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        plan = build_plan(armature, add_face)
        if plan["problems"]:
            for problem in plan["problems"]:
                self.report({"WARNING"}, problem)
            self.report({"ERROR"}, f"{len(plan['problems'])} problems with the bone roles; see the Generate ARP rig panel")
            return {"CANCELLED"}
        meshes = skinned_meshes(armature)

        snapshot = _snapshot_ids()
        try:
            rig = build_arp_rig(context, armature, plan, add_face)
            mapping, notes = weight_targets(armature, rig, plan, scene.riry_arp_merge_untagged)
            moved = transfer_weights(armature, rig, mapping, meshes)
        except Exception as error:
            if context.object is not None and context.object.mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except RuntimeError:
                    pass
            _remove_new_ids(snapshot)
            context.view_layer.objects.active = armature
            self.report({"ERROR"}, f"ARP rig generation failed and was undone: {error}")
            return {"CANCELLED"}

        armature.hide_set(True)
        for obj in context.view_layer.objects:
            obj.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        for note in plan["notes"] + notes:
            self.report({"INFO"}, note)
        self.report(
            {"INFO"},
            f"Built '{rig.name}': {len(plan['targets'])} references placed, "
            f"{moved} vertex groups moved on {len(meshes)} meshes; '{armature.name}' hidden",
        )
        return {"FINISHED"}


def _active_pose_bone(context):
    obj = context.active_object
    bone = context.active_bone
    if obj is None or obj.type != "ARMATURE" or bone is None:
        return None
    return obj.pose.bones.get(bone.name)


class RIRY_OT_arp_fill_chain(bpy.types.Operator):
    bl_idname = "riry.arp_fill_chain"
    bl_label = "Fill chain"
    bl_description = (
        "Give the active bone's children the next roles of its limb "
        "(e.g. Upper arm, then Forearm and Hand)"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        pose_bone = _active_pose_bone(context)
        return pose_bone is not None and any(bone_role(pose_bone) in chain[:-1] for chain in FILL_CHAINS)

    def execute(self, context):
        obj = context.active_object
        pose_bone = _active_pose_bone(context)
        role = bone_role(pose_bone)
        chain = next(chain for chain in FILL_CHAINS if role in chain[:-1])
        bone = obj.data.bones[pose_bone.name]
        assigned = []
        for next_role in chain[chain.index(role) + 1:]:
            children = list(bone.children)
            if not children:
                break
            tail = bone.tail_local
            bone = min(children, key=lambda child: (child.head_local - tail).length)
            setattr(obj.pose.bones[bone.name], ROLE_PROPERTY, next_role)
            assigned.append(f"{bone.name} = {ROLE_LABELS[next_role]}")
        if not assigned:
            self.report({"WARNING"}, f"'{pose_bone.name}' has no child bones to fill")
            return {"CANCELLED"}
        self.report({"INFO"}, "; ".join(assigned))
        return {"FINISHED"}


class RIRY_OT_arp_clear_roles(bpy.types.Operator):
    bl_idname = "riry.arp_clear_roles"
    bl_label = "Clear roles"
    bl_description = "Remove the ARP role from every bone of the active armature"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "ARMATURE"

    def execute(self, context):
        cleared = 0
        for pose_bone in context.active_object.pose.bones:
            if bone_role(pose_bone) != "NONE":
                setattr(pose_bone, ROLE_PROPERTY, "NONE")
                cleared += 1
        self.report({"INFO"}, f"Cleared {cleared} bone roles")
        return {"FINISHED"}


class RIRY_PT_arp_generate(bpy.types.Panel):
    bl_label = "Generate ARP rig"
    bl_idname = "RIRY_PT_arp_generate"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        obj = context.active_object
        if obj is None or obj.type != "ARMATURE":
            layout.label(text="Select the armature to convert", icon="INFO")
            return
        if is_arp_rig(obj):
            layout.label(text="This is already an Auto-Rig Pro rig", icon="INFO")
            return

        box = layout.box()
        box.label(text="Bone role", icon="BONE_DATA")
        pose_bone = _active_pose_bone(context)
        if pose_bone is None:
            box.label(text="Select a bone in Pose or Edit Mode")
        else:
            box.prop(pose_bone, ROLE_PROPERTY, text=pose_bone.name)
        row = box.row(align=True)
        row.operator(RIRY_OT_arp_fill_chain.bl_idname, icon="LINKED")
        row.operator(RIRY_OT_arp_clear_roles.bl_idname, icon="X")

        plan = build_plan(obj, scene.riry_arp_add_face)
        box = layout.box()
        box.label(text=f"{plan['tagged']} bones tagged, {len(skinned_meshes(obj))} skinned meshes", icon="ARMATURE_DATA")
        for problem in plan["problems"][:_MAX_LISTED_PROBLEMS]:
            box.label(text=problem, icon="ERROR")
        if len(plan["problems"]) > _MAX_LISTED_PROBLEMS:
            box.label(text=f"... and {len(plan['problems']) - _MAX_LISTED_PROBLEMS} more")
        for note in plan["notes"]:
            box.label(text=note, icon="INFO")

        column = layout.column()
        column.prop(scene, "riry_arp_add_face")
        column.prop(scene, "riry_arp_merge_untagged")
        if not _arp_available():
            layout.label(text="Enable Auto-Rig Pro to generate", icon="ERROR")
        row = layout.row()
        row.enabled = not plan["problems"]
        row.scale_y = 1.3
        row.operator(RIRY_OT_arp_generate_rig.bl_idname, icon="OUTLINER_OB_ARMATURE")


CLASSES = (
    RIRY_OT_arp_generate_rig,
    RIRY_OT_arp_fill_chain,
    RIRY_OT_arp_clear_roles,
    RIRY_PT_arp_generate,
)

_SCENE_PROPERTIES = ("riry_arp_add_face", "riry_arp_merge_untagged")


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    setattr(
        bpy.types.PoseBone,
        ROLE_PROPERTY,
        EnumProperty(
            name="ARP role",
            description="Which Auto-Rig Pro reference bone this bone becomes",
            items=_ROLE_ENUM_ITEMS,
            default="NONE",
        ),
    )
    bpy.types.Scene.riry_arp_add_face = BoolProperty(
        name="Add face",
        description="Enable Auto-Rig Pro's facial setup (needed for the Jaw and Eye roles and the blank facial Actions)",
        default=True,
    )
    bpy.types.Scene.riry_arp_merge_untagged = BoolProperty(
        name="Merge untagged weights",
        description=(
            "Weights of bones without a role go to their nearest tagged parent's ARP bones. "
            "Off: those vertex groups are left as they are"
        ),
        default=True,
    )


def unregister():
    for name in _SCENE_PROPERTIES:
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    if hasattr(bpy.types.PoseBone, ROLE_PROPERTY):
        delattr(bpy.types.PoseBone, ROLE_PROPERTY)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
