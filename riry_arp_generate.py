"""Tag bones of an existing armature with Auto-Rig Pro roles and build an ARP rig.

Works for any body plan: bipeds, quadrupeds, extra arms or legs, tails,
tentacles. The rig is assembled limb by limb from Auto-Rig Pro's empty "free"
preset rather than from its human template.

* Each pose bone gets a role (Hips, Spine, Upper arm, Thigh, Tail, Chain...).
  Limbs are found from the hierarchy: a run of tagged bones that belong
  together (Thigh -> Shin -> Foot) is one limb, so four Thigh chains make four
  legs. Sides come from the bone name (.L, _l, Left...) or, failing that, from
  which side of the X axis the limb sits on.
* Generate ARP rig adds one ARP limb per tagged limb (duplicates for the extra
  ones), sets bone counts and options (3-bone legs, fingers, face, muzzle),
  parents each limb to the reference of its tagged parent bone, places every
  reference bone on the bone it stands for (untagged references follow the
  nearest placed one), runs Match to Rig, then moves the meshes' weights onto
  the ARP deform bones along each tagged bone and points the Armature
  modifiers at the new rig.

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

_FINGERS = ("THUMB", "INDEX", "MIDDLE", "RING", "PINKY")

# role id -> (label, limb kind, order inside the limb, ARP reference base name)
# Chain roles (any number of bones) have no single base name.
ROLES = {
    "ROOT": ("Hips / Root", "SPINE", 0, "root_ref"),
    "SPINE": ("Spine (any count)", "SPINE", 1, None),
    "NECK": ("Neck (any count)", "HEAD", 0, None),
    "HEAD": ("Head", "HEAD", 1, "head_ref"),
    "JAW": ("Jaw (face)", "HEAD", 2, "jaw_ref"),
    "MUZZLE": ("Muzzle / Snout (face)", "HEAD", 2, "muzzle_ref"),
    "EYE": ("Eye (face)", "HEAD", 2, "c_eye_ref"),
    "SHOULDER": ("Shoulder / Clavicle", "ARM", 0, "shoulder_ref"),
    "UPPER_ARM": ("Upper arm", "ARM", 1, "arm_ref"),
    "FOREARM": ("Forearm", "ARM", 2, "forearm_ref"),
    "HAND": ("Hand / Front paw", "ARM", 3, "hand_ref"),
    **{
        f"{finger}_META": (f"{finger.title()} metacarpal", "ARM", 4, f"{finger.lower()}1_base_ref")
        for finger in _FINGERS[1:]
    },
    **{
        f"{finger}_{index}": (f"{finger.title()} {index}", "ARM", 4 + index, f"{finger.lower()}{index}_ref")
        for finger in _FINGERS
        for index in (1, 2, 3)
    },
    "THIGH_UPPER": ("Upper thigh (3-bone leg)", "LEG", 0, "thigh_b_ref"),
    "THIGH": ("Thigh", "LEG", 1, "thigh_ref"),
    "SHIN": ("Shin / Calf", "LEG", 2, "leg_ref"),
    "FOOT": ("Foot / Paw", "LEG", 3, "foot_ref"),
    "TOES": ("Toes", "LEG", 4, "toes_ref"),
    "TAIL": ("Tail (any count)", "TAIL", 0, None),
    "EAR": ("Ear (any count)", "EAR", 0, None),
    "CHAIN": ("Chain: tentacle, extra limb... (any count)", "CHAIN", 0, None),
}
ROLE_LABELS = {role: value[0] for role, value in ROLES.items()}
CHAIN_ROLES = frozenset({"SPINE", "NECK", "TAIL", "EAR", "CHAIN"})
FACE_ROLES = frozenset({"JAW", "MUZZLE", "EYE"})
# Roles placed by position only; ARP keeps its own direction and length.
POINT_ROLES = frozenset({"EYE"})
SIDED_KINDS = frozenset({"ARM", "LEG", "EAR"})
_FINGER_OF = {role: role.split("_")[0] for role in ROLES if role.split("_")[0] in _FINGERS}

# Roles each limb must have, and how it is named in messages.
_LIMB_REQUIRED = {
    "SPINE": ("ROOT",),
    "HEAD": ("NECK", "HEAD"),
    "ARM": ("UPPER_ARM", "FOREARM", "HAND"),
    "LEG": ("THIGH", "SHIN", "FOOT"),
    "TAIL": (),
    "EAR": (),
    "CHAIN": (),
}
_LIMB_LABELS = {"SPINE": "spine", "HEAD": "head", "ARM": "arm", "LEG": "leg", "TAIL": "tail", "EAR": "ear", "CHAIN": "chain"}
_ARP_LIMB_PRESET = {"SPINE": "spine", "HEAD": "head", "TAIL": "tail", "CHAIN": "spline_ik", "EAR": "ears"}

FACE_ITEMS = (
    ("STANDARD", "Standard", "Auto-Rig Pro facial setup (eyes, eyelids, lips, jaw, tongue)"),
    ("MUZZLE", "Long muzzle", "Facial setup with a muzzle controller; tag a Muzzle / Snout bone to stretch the mouth along it"),
    ("NONE", "No face", "Head and neck only"),
)

# "Fill chain" walks down the hierarchy assigning the next role of these.
FILL_CHAINS = (
    ("SHOULDER", "UPPER_ARM", "FOREARM", "HAND"),
    ("THIGH_UPPER", "THIGH", "SHIN", "FOOT", "TOES"),
    ("NECK", "HEAD"),
    ("THUMB_1", "THUMB_2", "THUMB_3"),
    *((f"{finger}_META", f"{finger}_1", f"{finger}_2", f"{finger}_3") for finger in _FINGERS[1:]),
)
# Chain roles that "Fill chain" repeats down a single-child run of bones.
FILL_REPEAT_ROLES = frozenset({"SPINE", "TAIL", "EAR", "CHAIN"})

_SUFFIX = r"((?:_dupli_\d{3})?\.[lrx])$"
# Reference bones positioned from another reference rather than their ARP parent.
_ANCHOR_OVERRIDES = (
    (re.compile(r"^(?:foot_heel|foot_bank_01|foot_bank_02)_ref" + _SUFFIX), "foot_ref", False),
    (re.compile(r"^(?:eye_offset_ref|c_eye_ref_track|eyelid_[a-z0-9_]+?_ref)" + _SUFFIX), "c_eye_ref", False),
    (re.compile(r"^(?:lips|teeth|tong|nose|chin|cheek|jaw)[a-z0-9_]*?_ref" + _SUFFIX), "muzzle_ref", True),
)
_GROUND_REFS = re.compile(r"^(?:foot_heel|foot_bank_01|foot_bank_02)_ref" + _SUFFIX)
_FACE_REF_DUPLI = re.compile(r"(_dupli_\d{3})?\.[lrx]$")

_ARP_RIG_PRESET = "free"
_SIDE_NAMES = {".l": "left", ".r": "right", ".x": "middle"}
_MAX_LISTED_PROBLEMS = 8
_MIN_JOINT_BEND = 0.01  # radians


class RiryARPGenerateError(RuntimeError):
    """A problem the user can fix in the scene before generating."""


_ROLE_ENUM_ITEMS = [("NONE", "None", "Not part of the ARP rig")] + [
    (role, label, f"Becomes part of an Auto-Rig Pro {_LIMB_LABELS[kind]} limb")
    for role, (label, kind, _order, _base) in ROLES.items()
]


def bone_role(pose_bone):
    return getattr(pose_bone, ROLE_PROPERTY, "NONE")


def is_arp_rig(obj):
    return obj is not None and obj.type == "ARMATURE" and obj.data.bones.get("c_traj") is not None


def _arp_available():
    try:
        bpy.ops.arp.append_arp.get_rna_type()
        bpy.ops.arp.add_limb.get_rna_type()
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


def _suffix(dupli, side):
    return (f"_dupli_{dupli:03d}" if dupli else "") + side


def _mirror(matrix, point):
    local = matrix.inverted() @ point
    return matrix @ Vector((-local.x, local.y, local.z))


def _continues(parent_role, role):
    """Whether ``role`` carries on the limb that ``parent_role`` belongs to."""
    if ROLES[parent_role][1] != ROLES[role][1]:
        return False
    if role in CHAIN_ROLES and role == parent_role:
        return True
    if role in FACE_ROLES and (parent_role in FACE_ROLES or parent_role == "HEAD"):
        return True
    if role in _FINGER_OF:
        if parent_role == "HAND":
            return True
        return _FINGER_OF.get(parent_role) == _FINGER_OF[role] and ROLES[role][2] > ROLES[parent_role][2]
    if parent_role in _FINGER_OF:
        return False
    return ROLES[role][2] > ROLES[parent_role][2]


class _Limb:
    def __init__(self, kind, start):
        self.kind = kind
        self.start = start
        self.bones = {}  # role -> [bones]
        self.tips = {}  # chain role -> name of the last bone added
        self.side = ".x"
        self.dupli = 0
        self.parent_bone = None  # nearest tagged bone outside the limb
        self.mirrored_from = None
        self.targets = {}  # reference -> (head, tail, kind)
        self.sources = {}  # reference -> bone name

    @property
    def suffix(self):
        return _suffix(self.dupli, self.side)

    def chain(self, role):
        return sorted(self.bones.get(role, []), key=_depth)

    def one(self, role):
        members = self.bones.get(role, [])
        return members[0] if members else None

    def label(self):
        side = "" if self.side == ".x" else f"{_SIDE_NAMES[self.side]} "
        return f"{side}{_LIMB_LABELS[self.kind]} at '{self.start.name}'"


def _limb_side(limb, bones, centre, tolerance, problems):
    """Side of a sided limb from its bones' names, else from its position."""
    by_name = {side_from_name(bone.name) for bone in bones} - {None}
    if len(by_name) > 1:
        problems.append(f"The {_LIMB_LABELS[limb.kind]} at '{limb.start.name}' mixes left and right bone names")
        return None
    x = limb.start.head_local.x - centre
    by_position = None if abs(x) <= tolerance else (".l" if x > 0 else ".r")
    name_side = next(iter(by_name), None)
    if name_side and by_position and name_side != by_position:
        problems.append(
            f"'{limb.start.name}' is named {_SIDE_NAMES[name_side]} but sits on the "
            f"{_SIDE_NAMES[by_position]} (ARP left is +X, character facing -Y)"
        )
        return None
    side = name_side or by_position
    if side is None:
        problems.append(f"Can't tell which side '{limb.start.name}' is on: name it .L/.R or move it off the centre line")
    return side


def _find_limbs(armature):
    bones = armature.data.bones
    tagged = {
        pose_bone.name: bone_role(pose_bone)
        for pose_bone in armature.pose.bones
        if bone_role(pose_bone) != "NONE"
    }
    limb_of = {}
    limbs = []
    for name in sorted(tagged, key=lambda name: (_depth(bones[name]), name)):
        bone = bones[name]
        role = tagged[name]
        ancestor = bone.parent
        while ancestor is not None and ancestor.name not in tagged:
            ancestor = ancestor.parent
        limb = None
        if ancestor is not None and _continues(tagged[ancestor.name], role):
            limb = limb_of[ancestor.name]
            # A chain only grows from its tip; a branch starts a new limb.
            if role == tagged[ancestor.name] and limb.tips.get(role) != ancestor.name:
                limb = None
        if limb is None:
            limb = _Limb(ROLES[role][1], bone)
            limb.parent_bone = ancestor
            limbs.append(limb)
        limb_of[name] = limb
        limb.bones.setdefault(role, []).append(bone)
        if role in CHAIN_ROLES:
            limb.tips[role] = name
    return limbs, tagged, limb_of


def _face_suffix(head_limb, side):
    return _suffix(head_limb.dupli, side)


def _chain_references(limb, role, count):
    suffix = limb.suffix
    if role == "SPINE":
        return [f"spine_{index:02d}_ref{suffix}" for index in range(1, count + 1)]
    if role == "NECK":
        # ARP's neck chain is subneck_1 .. subneck_n-1, then neck_ref into the head.
        return [f"subneck_{index}_ref{suffix}" for index in range(1, count)] + [f"neck_ref{suffix}"]
    if role == "TAIL":
        return [f"tail_{index:02d}_ref{suffix}" for index in range(count)]
    if role == "EAR":
        return [f"ear_{index:02d}_ref{suffix}" for index in range(1, count + 1)]
    return [f"spline_{index:02d}_ref{suffix}" for index in range(1, count + 1)]


def _start_reference(limb):
    suffix = limb.suffix
    bones = (limb.mirrored_from or limb).bones
    if limb.kind == "SPINE":
        return None
    if limb.kind == "HEAD":
        return _chain_references(limb, "NECK", max(len(bones.get("NECK", [])), 1))[0]
    if limb.kind == "ARM":
        return "shoulder_ref" + suffix
    if limb.kind == "LEG":
        return ("thigh_b_ref" if "THIGH_UPPER" in bones else "thigh_ref") + suffix
    if limb.kind == "TAIL":
        return "tail_00_ref" + suffix
    if limb.kind == "EAR":
        return "ear_01_ref" + suffix
    return "spline_01_ref" + suffix


def _sort_key(matrix, limb):
    head = matrix @ limb.start.head_local
    # Front (-Y) to back, then top to bottom, then inside out.
    return (round(head.y, 6), round(-head.z, 6), round(abs(head.x), 6), limb.start.name)


def _mirror_bone(armature, bone, size):
    """The untagged bone mirroring ``bone`` across the armature's X axis, if any."""
    head = bone.head_local
    tail = bone.tail_local
    tolerance = max(1.0e-4 * size, 0.02 * (tail - head).length)
    mirrored_head = Vector((-head.x, head.y, head.z))
    mirrored_tail = Vector((-tail.x, tail.y, tail.z))
    for other in armature.data.bones:
        if other.name == bone.name:
            continue
        if (other.head_local - mirrored_head).length <= tolerance and (other.tail_local - mirrored_tail).length <= tolerance:
            return other
    return None


def build_plan(armature, face="STANDARD"):
    """Work out the ARP limbs and where every reference bone goes. Nothing is changed.

    Returns a dict with ``limbs`` (in the order they are added to ARP),
    ``targets`` (reference name -> (head, tail, kind) in world space),
    ``sources`` (reference name -> bone name whose weights it takes),
    ``parents`` (limb start reference -> parent reference), ``tagged``,
    ``problems`` and ``notes``. Generation is only allowed without problems.
    """
    problems = []
    notes = []
    matrix = armature.matrix_world
    size = max(max(armature.dimensions), 1.0e-6)
    tolerance = 1.0e-4 * size

    limbs, tagged, limb_of = _find_limbs(armature)

    spines = [limb for limb in limbs if limb.kind == "SPINE"]
    if len(spines) > 1:
        problems.append("ARP supports one spine; spines start at " + ", ".join(f"'{limb.start.name}'" for limb in spines))
    if not limbs:
        problems.append("No bones are tagged yet")

    # Sides: arms and legs from the armature centre, ears from their head.
    for limb in limbs:
        if limb.kind not in SIDED_KINDS:
            continue
        centre = 0.0
        if limb.kind == "EAR" and limb.parent_bone is not None:
            centre = limb.parent_bone.head_local.x
        members = [bone for chain in limb.bones.values() for bone in chain]
        limb.side = _limb_side(limb, members, centre, tolerance, problems) or ".l"

    for limb in limbs:
        for role in _LIMB_REQUIRED[limb.kind]:
            if role not in limb.bones:
                problems.append(f"The {limb.label()} has no bone tagged {ROLE_LABELS[role]}")
        for role, members in limb.bones.items():
            if role not in CHAIN_ROLES and len(members) > 1:
                names = ", ".join(f"'{bone.name}'" for bone in members)
                problems.append(f"{names} are all tagged {ROLE_LABELS[role]} in the same {_LIMB_LABELS[limb.kind]}")
        if limb.kind == "CHAIN" and len(limb.bones.get("CHAIN", [])) < 2:
            problems.append(f"The chain at '{limb.start.name}' needs at least 2 bones (ARP Spline IK)")
        if face == "NONE":
            for role in FACE_ROLES & set(limb.bones):
                problems.append(f"'{limb.one(role).name}' is tagged {ROLE_LABELS[role]}: pick a face style or clear the role")
        if face != "MUZZLE" and "MUZZLE" in limb.bones:
            problems.append(f"'{limb.one('MUZZLE').name}' is tagged Muzzle: set Face to Long muzzle or clear the role")

    # Mirror sided limbs that were only tagged on one side.
    for kind in SIDED_KINDS:
        present = {limb.side for limb in limbs if limb.kind == kind}
        if len(present) != 1:
            continue
        for limb in [limb for limb in limbs if limb.kind == kind]:
            twin = _Limb(kind, limb.start)
            twin.side = ".r" if limb.side == ".l" else ".l"
            twin.parent_bone = limb.parent_bone
            twin.mirrored_from = limb
            limbs.append(twin)

    for kind in ("ARM", "LEG", "EAR", "HEAD", "TAIL", "CHAIN"):
        for side in (".l", ".r", ".x"):
            group = [limb for limb in limbs if limb.kind == kind and limb.side == side]
            if kind in SIDED_KINDS:
                # Sort by position so left and right duplicates pair up.
                group.sort(key=lambda limb: _sort_key(matrix, limb.mirrored_from or limb))
            for dupli, limb in enumerate(group):
                limb.dupli = dupli

    if any(limb.kind == "EAR" for limb in limbs):
        lefts = sorted((limb for limb in limbs if limb.kind == "EAR" and limb.side == ".l"), key=lambda limb: limb.dupli)
        rights = sorted((limb for limb in limbs if limb.kind == "EAR" and limb.side == ".r"), key=lambda limb: limb.dupli)
        if len(lefts) != len(rights):
            problems.append("ARP adds ears in left/right pairs; tag the same number of ears on each side")
        for left, right in zip(lefts, rights):
            left_count = len((left.mirrored_from or left).bones.get("EAR", []))
            right_count = len((right.mirrored_from or right).bones.get("EAR", []))
            if left_count != right_count:
                problems.append(f"Paired ears have {left_count} and {right_count} bones; ARP needs the same count")

    targets = {}
    sources = {}
    parents = {}
    reference_of_bone = {}

    def add_target(limb, reference, bone, kind="SEGMENT"):
        targets[reference] = (matrix @ bone.head_local, matrix @ bone.tail_local, kind)
        sources[reference] = bone.name
        reference_of_bone[bone.name] = reference
        limb.targets[reference] = targets[reference]
        limb.sources[reference] = bone.name

    for limb in limbs:
        if limb.mirrored_from is not None:
            continue
        suffix = limb.suffix
        for role, members in limb.bones.items():
            if role in CHAIN_ROLES:
                for reference, bone in zip(_chain_references(limb, role, len(members)), limb.chain(role)):
                    add_target(limb, reference, bone)
                continue
            bone = members[0]
            if role == "EYE":
                centre = (limb.one("HEAD") or limb.start).head_local.x
                eye_side = side_from_name(bone.name) or (".l" if bone.head_local.x > centre else ".r")
                add_target(limb, ROLES[role][3] + _face_suffix(limb, eye_side), bone, "POINT")
            else:
                add_target(limb, ROLES[role][3] + suffix, bone)

    for limb in limbs:
        twin = limb.mirrored_from
        if twin is None:
            continue
        matched = 0
        for reference, (head, tail, kind) in twin.targets.items():
            mirrored_reference = reference[: -len(twin.suffix)] + limb.suffix
            targets[mirrored_reference] = (_mirror(matrix, head), _mirror(matrix, tail), kind)
            limb.targets[mirrored_reference] = targets[mirrored_reference]
            source = armature.data.bones[twin.sources[reference]]
            match = _mirror_bone(armature, source, size)
            if match is not None and match.name not in tagged:
                sources[mirrored_reference] = match.name
                limb.sources[mirrored_reference] = match.name
                reference_of_bone[match.name] = mirrored_reference
                matched += 1
        weights = f"weights from {matched} matching bones" if matched else "no matching bones, so no weights"
        notes.append(f"The {limb.label()} is mirrored from the {_SIDE_NAMES[twin.side]} side ({weights})")

    # An arm without a tagged shoulder gets a short one reaching toward its parent.
    for limb in limbs:
        if limb.kind != "ARM" or "SHOULDER" in (limb.mirrored_from or limb).bones:
            continue
        arm = limb.targets.get("arm_ref" + limb.suffix)
        if arm is None:
            continue
        head, tail = arm[0], arm[1]
        parent = limb.parent_bone
        if parent is not None:
            parent_head, parent_tail = matrix @ parent.head_local, matrix @ parent.tail_local
            towards = _closest_on_segment(head, parent_head, parent_tail)
            start = head + (towards - head) * 0.6
        else:
            start = head - (tail - head) * 0.3
        reference = "shoulder_ref" + limb.suffix
        targets[reference] = (start, head.copy(), "SEGMENT")
        limb.targets[reference] = targets[reference]

    for limb in limbs:
        start = _start_reference(limb)
        parent = limb.parent_bone
        if start is None or parent is None:
            continue
        parent_reference = reference_of_bone.get(parent.name)
        if parent_reference is not None and limb.mirrored_from is not None:
            source_limb = limb_of.get(parent.name)
            if source_limb is not None and source_limb.kind in SIDED_KINDS:
                # A mirrored hand's fingers etc. hang off the mirrored parent.
                parent_reference = parent_reference[: -len(source_limb.suffix)] + _suffix(source_limb.dupli, limb.side)
        if parent_reference is not None:
            parents[start] = parent_reference

    for limb in limbs:
        if limb.kind != "LEG":
            continue
        foot = limb.targets.get("foot_ref" + limb.suffix)
        if foot is None:
            continue
        toes = limb.targets.get("toes_ref" + limb.suffix)
        forward = (toes[1] if toes else foot[1]) - foot[0]
        if forward.y > 1.0e-4 * size:
            problems.append("The feet point toward +Y; ARP needs the character facing -Y (rotate it 180° and apply rotation)")
            break

    # ARP's IK needs a slight bend to know which way the elbows and knees fold.
    for limb in limbs:
        pairs = {"ARM": ("arm_ref", "forearm_ref", "elbow"), "LEG": ("thigh_ref", "leg_ref", "knee")}.get(limb.kind)
        if pairs is None or limb.mirrored_from is not None:
            continue
        first, second = limb.targets.get(pairs[0] + limb.suffix), limb.targets.get(pairs[1] + limb.suffix)
        if first is None or second is None:
            continue
        a, b = first[1] - first[0], second[1] - second[0]
        if a.length > 0 and b.length > 0 and a.angle(b) < _MIN_JOINT_BEND:
            notes.append(f"The {pairs[2]} of the {limb.label()} is perfectly straight; bend it slightly so IK folds the right way")

    return {
        "limbs": limbs,
        "targets": targets,
        "sources": sources,
        "parents": parents,
        "face": face,
        "tagged": len(tagged),
        "problems": problems,
        "notes": notes,
    }


def describe_limbs(plan):
    counts = {}
    for limb in plan["limbs"]:
        counts[limb.kind] = counts.get(limb.kind, 0) + 1
    parts = []
    for kind in ("SPINE", "HEAD", "ARM", "LEG", "TAIL", "EAR", "CHAIN"):
        count = counts.get(kind, 0)
        if count:
            label = _LIMB_LABELS[kind]
            parts.append(f"{count} {label}{'s' if count > 1 else ''}")
    return ", ".join(parts) if parts else "no limbs"


def _closest_on_segment(point, head, tail):
    direction = tail - head
    if direction.length_squared < 1.0e-18:
        return head.copy()
    factor = max(0.0, min(1.0, (point - head).dot(direction) / direction.length_squared))
    return head + direction * factor


def _similarity(head0, tail0, head1, tail1):
    """Map a bone from (head0, tail0) to (head1, tail1): move, turn, scale."""
    direction0 = tail0 - head0
    direction1 = tail1 - head1
    if direction0.length < 1.0e-9 or direction1.length < 1.0e-9:
        return (lambda point: point - head0 + head1), Matrix.Identity(3), 1.0
    scale = direction1.length / direction0.length
    rotation = direction0.rotation_difference(direction1).to_matrix()
    return (lambda point: head1 + rotation @ ((point - head0) * scale)), rotation, scale


def _stretch(head0, tail0, head1, tail1, across, reach0=None):
    """Like _similarity, but scale ``across`` the bone separately from along it.

    ``reach0`` is how far forward the old shape reaches; it lands on the new tail.
    """
    direction0 = tail0 - head0
    direction1 = tail1 - head1
    if direction0.length < 1.0e-9 or direction1.length < 1.0e-9:
        return _similarity(head0, tail0, head1, tail1)
    axis = direction0.normalized()
    along = direction1.length / max(reach0 or 0.0, direction0.length)
    rotation = direction0.rotation_difference(direction1).to_matrix()

    def mapping(point):
        offset = point - head0
        axial = axis * offset.dot(axis)
        return head1 + rotation @ (axial * along + (offset - axial) * across)

    return mapping, rotation, across


def _translation(head0, head1):
    return (lambda point: point - head0 + head1), Matrix.Identity(3), 1.0


def _face_head(name):
    match = _FACE_REF_DUPLI.search(name)
    return "head_ref" + ((match.group(1) or "") if match else "") + ".x"


def _anchor_name(name, transforms):
    for pattern, anchor, centred in _ANCHOR_OVERRIDES:
        match = pattern.match(name)
        if not match:
            continue
        suffix = match.group(1)
        if centred:
            suffix = suffix[:-2] + ".x"
        if anchor + suffix in transforms:
            return anchor + suffix
    return None


def position_references(rig, plan):
    """Parent and place ARP reference bones. The rig must be in Edit Mode."""
    edit_bones = rig.data.edit_bones
    wanted = set(plan["targets"]) | set(plan["parents"]) | set(plan["parents"].values())
    missing = [name for name in wanted if edit_bones.get(name) is None]
    if missing:
        raise RiryARPGenerateError("Auto-Rig Pro did not create reference bones: " + ", ".join(sorted(missing)))

    # ARP rigs edit with X-mirror on; it would copy each side onto the other.
    use_mirror_x = rig.data.use_mirror_x
    rig.data.use_mirror_x = False
    try:
        for child, parent in plan["parents"].items():
            bone = edit_bones[child]
            bone.use_connect = False
            bone.parent = edit_bones[parent]
        placed = _placement(rig, plan)
        references = sorted((bone for bone in edit_bones if "_ref" in bone.name), key=_depth)
        _apply_placement(references, placed, plan["targets"])
    finally:
        rig.data.use_mirror_x = use_mirror_x
    return len(placed)


def _placement(rig, plan):
    edit_bones = rig.data.edit_bones
    to_local = rig.matrix_world.inverted()
    references = sorted((bone for bone in edit_bones if "_ref" in bone.name), key=_depth)
    snapshot = {bone.name: (bone.head.copy(), bone.tail.copy(), bone.z_axis.copy()) for bone in references}
    targets = {name: (to_local @ head, to_local @ tail, kind) for name, (head, tail, kind) in plan["targets"].items()}

    transforms = {}
    for name, (head1, tail1, kind) in targets.items():
        head0, tail0, _z = snapshot[name]
        if kind == "POINT":
            transforms[name] = _translation(head0, head1)
        elif not name.startswith("muzzle_ref"):
            transforms[name] = _similarity(head0, tail0, head1, tail1)
    # A muzzle stretches the mouth along the snout but keeps the head's width,
    # and the front of the mouth lands on the snout tip.
    for name, (head1, tail1, _kind) in targets.items():
        if name.startswith("muzzle_ref"):
            head0, tail0, _z = snapshot[name]
            axis = (tail0 - head0).normalized() if (tail0 - head0).length > 1.0e-9 else Vector((0, -1, 0))
            reach0 = max(
                (
                    (point - head0).dot(axis)
                    for other, (other_head, other_tail, _other_z) in snapshot.items()
                    if other not in targets and _anchor_name(other, {name: True}) == name
                    for point in (other_head, other_tail)
                ),
                default=0.0,
            )
            across = transforms.get(_face_head(name), (None, None, 1.0))[2]
            transforms[name] = _stretch(head0, tail0, head1, tail1, across, reach0)

    for bone in references:
        if bone.name in transforms:
            continue
        anchor = _anchor_name(bone.name, transforms)
        if anchor is None:
            parent = bone.parent
            while parent is not None:
                if parent.name in transforms:
                    anchor = parent.name
                    break
                parent = parent.parent
        if anchor is None and _face_head(bone.name) in transforms:
            # ARP's face references hang off control bones, not other references.
            anchor = _face_head(bone.name)
        if anchor is not None:
            transforms[bone.name] = transforms[anchor]

    placed = {}
    for bone in references:
        if bone.name not in transforms:
            continue
        head0, tail0, z_axis0 = snapshot[bone.name]
        mapping, rotation, _scale = transforms[bone.name]
        target = targets.get(bone.name)
        if target is not None and target[2] == "SEGMENT":
            placed[bone.name] = (target[0], target[1], rotation @ z_axis0)
        else:
            placed[bone.name] = (mapping(head0), mapping(tail0), rotation @ z_axis0)

    for name, value in list(placed.items()):
        match = _GROUND_REFS.match(name)
        if not match:
            continue
        suffix = match.group(1)
        heights = [placed[reference][1].z for reference in ("foot_ref" + suffix, "toes_ref" + suffix) if reference in placed]
        if heights:
            ground = min(heights)
            head, tail, z_axis = value
            placed[name] = (Vector((head.x, head.y, ground)), Vector((tail.x, tail.y, ground)), z_axis)
    return placed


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
    return (point - _closest_on_segment(point, head, tail)).length


def _deform_segments(rig):
    matrix = rig.matrix_world
    return [
        (bone.name, matrix @ bone.head_local, matrix @ bone.tail_local)
        for bone in rig.data.bones
        if bone.use_deform
    ]


def weight_targets(armature, rig, plan, merge_untagged=True):
    """Map each source bone name to the ARP deform bones its weights go to.

    Returns (mapping, notes). A source bone's weights go to the deform bones
    lying along its placed reference bone; if none do, they go where its
    tagged parent's went (or, failing that, to the nearest deform bone).
    Untagged bones follow their nearest tagged ancestor when
    ``merge_untagged`` is set.
    """
    notes = []
    deform = _deform_segments(rig)
    if not deform:
        raise RiryARPGenerateError(f"'{rig.name}' has no deform bones")
    rig_bones = rig.data.bones
    matrix = rig.matrix_world
    bones = armature.data.bones
    reference_of = {bone_name: reference for reference, bone_name in plan["sources"].items()}
    mapping = {}
    for bone_name in sorted(reference_of, key=lambda name: _depth(bones[name])):
        reference = reference_of[bone_name]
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
            parent = bones[bone_name].parent
            while parent is not None and parent.name not in mapping:
                parent = parent.parent
            if parent is not None:
                along = mapping[parent.name]
                notes.append(f"'{bone_name}' has no ARP deform bone of its own; its weights joined '{parent.name}'")
            else:
                middle = (head + tail) * 0.5
                along = [min(deform, key=lambda segment: _distance_to_segment(middle, segment[1], segment[2]))]
                notes.append(f"'{bone_name}' weights went to the nearest ARP bone '{along[0][0]}'")
        mapping[bone_name] = along

    if merge_untagged:
        merged = 0
        for bone in bones:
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
    bone = edit_bones.get(name)
    if bone is None:
        raise RiryARPGenerateError(f"Auto-Rig Pro did not create '{name}'")
    for other in edit_bones:
        other.select = other.select_head = other.select_tail = False
    bone.select = bone.select_head = bone.select_tail = True
    edit_bones.active = bone


def _enter_reference_edit(rig):
    if rig.mode == "EDIT":
        return
    try:
        bpy.ops.arp.edit_ref()  # Only polls while the Reference bones are hidden.
    except RuntimeError:
        pass
    if rig.mode != "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")


def _set_limb_option(rig, reference, **options):
    _enter_reference_edit(rig)
    _select_reference(rig, reference)
    result = bpy.ops.arp.show_limb_params("EXEC_DEFAULT", load_settings_when_exec=False, **options)
    if result != {"FINISHED"}:
        raise RiryARPGenerateError(f"Auto-Rig Pro Limb Options failed for {reference}")
    _enter_reference_edit(rig)


def _move_rig_to(rig, location):
    top = rig
    while top.parent is not None:
        top = top.parent
    top.location += location - rig.matrix_world.translation
    bpy.context.view_layer.update()


def _add_limbs(rig, plan):
    for limb in plan["limbs"]:
        if limb.kind in ("ARM", "LEG"):
            preset = f"{limb.kind.lower()}{limb.side}"
        elif limb.kind == "EAR":
            if limb.side != ".l":
                continue  # ARP adds both ears of a pair at once.
            preset = "ears"
        else:
            preset = _ARP_LIMB_PRESET[limb.kind]
        if bpy.ops.arp.add_limb(limbs_presets=preset) != {"FINISHED"}:
            raise RiryARPGenerateError(f"Auto-Rig Pro could not add the {limb.label()}")


def _set_limb_options(rig, plan):
    face = plan["face"]
    for limb in plan["limbs"]:
        source = limb.mirrored_from or limb
        suffix = limb.suffix
        if limb.kind == "SPINE":
            count = 1 + len(source.bones.get("SPINE", []))
            _set_limb_option(rig, "root_ref" + suffix, limb_type="spine", side=suffix, spine_count=count)
        elif limb.kind == "HEAD":
            count = len(source.bones.get("NECK", []))
            if count > 1:
                _set_limb_option(rig, "neck_ref" + suffix, limb_type="neck", side=suffix, neck_count=count)
            _set_limb_option(
                rig, "head_ref" + suffix, limb_type="head", side=suffix,
                facial=face != "NONE", muzzle=face == "MUZZLE",
            )
        elif limb.kind == "ARM":
            fingers = {finger: any(_FINGER_OF.get(role) == finger for role in source.bones) for finger in _FINGERS}
            _set_limb_option(
                rig, "shoulder_ref" + suffix, limb_type="arm", side=suffix,
                finger_thumb=fingers["THUMB"], finger_index=fingers["INDEX"], finger_middle=fingers["MIDDLE"],
                finger_ring=fingers["RING"], finger_pinky=fingers["PINKY"],
            )
        elif limb.kind == "LEG" and "THIGH_UPPER" in source.bones:
            _set_limb_option(rig, "thigh_ref" + suffix, limb_type="leg", side=suffix, three_bones_leg=True)
        elif limb.kind == "TAIL":
            count = len(source.bones.get("TAIL", []))
            _set_limb_option(rig, "tail_00_ref" + suffix, limb_type="tail", side=suffix, tail_count=count, tail_side=".x")
        elif limb.kind == "CHAIN":
            count = len(source.bones.get("CHAIN", []))
            _set_limb_option(
                rig, "spline_01_ref" + suffix, limb_type="spline_ik", side=suffix, spline_count=count, spline_side=".x",
            )
        elif limb.kind == "EAR" and limb.side == ".l":
            count = len(source.bones.get("EAR", []))
            if count != 2:
                _set_limb_option(rig, "ear_01_ref" + suffix, limb_type="ear", side=suffix, ear_count=count)


def build_arp_rig(context, armature, plan):
    """Assemble the ARP rig limb by limb, place its references and Match to Rig."""
    for obj in context.view_layer.objects:
        obj.select_set(False)
    before = set(bpy.data.objects)
    if bpy.ops.arp.append_arp(rig_preset=_ARP_RIG_PRESET) != {"FINISHED"}:
        raise RiryARPGenerateError("Auto-Rig Pro could not append its empty rig")
    rig = context.view_layer.objects.active
    if rig is None or rig in before or not is_arp_rig(rig):
        raise RiryARPGenerateError("Auto-Rig Pro did not leave its new rig active")
    # Keep the character centred on the rig's own X axis, which ARP mirrors across.
    _move_rig_to(rig, armature.matrix_world.translation.copy())

    _add_limbs(rig, plan)
    _set_limb_options(rig, plan)
    _enter_reference_edit(rig)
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
        "Build an Auto-Rig Pro rig, limb by limb, on the tagged bones and move the meshes' weights onto it. "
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
        if armature.library is not None or armature.data.library is not None:
            self.report({"ERROR"}, "The armature is linked from a library; make it local first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        plan = build_plan(armature, scene.riry_arp_face)
        if plan["problems"]:
            for problem in plan["problems"]:
                self.report({"WARNING"}, problem)
            self.report({"ERROR"}, f"{len(plan['problems'])} problems with the bone roles; see the Generate ARP rig panel")
            return {"CANCELLED"}
        meshes = skinned_meshes(armature)

        snapshot = _snapshot_ids()
        try:
            rig = build_arp_rig(context, armature, plan)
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
            f"Built '{rig.name}' ({describe_limbs(plan)}): {len(plan['targets'])} references placed, "
            f"{moved} vertex groups moved on {len(meshes)} meshes; '{armature.name}' hidden",
        )
        return {"FINISHED"}


def _active_pose_bone(context):
    obj = context.active_object
    bone = context.active_bone
    if obj is None or obj.type != "ARMATURE" or bone is None:
        return None
    return obj.pose.bones.get(bone.name)


def _fillable(role):
    return role in FILL_REPEAT_ROLES or any(role in chain[:-1] for chain in FILL_CHAINS)


class RIRY_OT_arp_fill_chain(bpy.types.Operator):
    bl_idname = "riry.arp_fill_chain"
    bl_label = "Fill chain"
    bl_description = (
        "Give the active bone's children the next roles of its limb (Upper arm, then Forearm and Hand). "
        "Spine, Tail, Ear and Chain roles repeat down the bones until the chain branches"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        pose_bone = _active_pose_bone(context)
        return pose_bone is not None and _fillable(bone_role(pose_bone))

    def execute(self, context):
        obj = context.active_object
        pose_bone = _active_pose_bone(context)
        role = bone_role(pose_bone)
        bone = obj.data.bones[pose_bone.name]
        assigned = []
        if role in FILL_REPEAT_ROLES:
            while len(bone.children) == 1 and bone_role(obj.pose.bones[bone.children[0].name]) == "NONE":
                bone = bone.children[0]
                setattr(obj.pose.bones[bone.name], ROLE_PROPERTY, role)
                assigned.append(bone.name)
            message = f"{len(assigned)} more bones tagged {ROLE_LABELS[role]}"
        else:
            chain = next(chain for chain in FILL_CHAINS if role in chain[:-1])
            for next_role in chain[chain.index(role) + 1:]:
                children = list(bone.children)
                if not children:
                    break
                tail = bone.tail_local
                bone = min(children, key=lambda child: (child.head_local - tail).length)
                setattr(obj.pose.bones[bone.name], ROLE_PROPERTY, next_role)
                assigned.append(f"{bone.name} = {ROLE_LABELS[next_role]}")
            message = "; ".join(assigned)
        if not assigned:
            self.report({"WARNING"}, f"'{pose_bone.name}' has no untagged child chain to fill")
            return {"CANCELLED"}
        self.report({"INFO"}, message)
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

        plan = build_plan(obj, scene.riry_arp_face)
        box = layout.box()
        box.label(text=f"{plan['tagged']} bones tagged, {len(skinned_meshes(obj))} skinned meshes", icon="ARMATURE_DATA")
        box.label(text=f"Limbs: {describe_limbs(plan)}")
        for problem in plan["problems"][:_MAX_LISTED_PROBLEMS]:
            box.label(text=problem, icon="ERROR")
        if len(plan["problems"]) > _MAX_LISTED_PROBLEMS:
            box.label(text=f"... and {len(plan['problems']) - _MAX_LISTED_PROBLEMS} more")
        for note in plan["notes"]:
            box.label(text=note, icon="INFO")

        column = layout.column()
        column.prop(scene, "riry_arp_face")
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

_SCENE_PROPERTIES = ("riry_arp_face", "riry_arp_merge_untagged")


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    setattr(
        bpy.types.PoseBone,
        ROLE_PROPERTY,
        EnumProperty(
            name="ARP role",
            description="Which part of an Auto-Rig Pro limb this bone becomes",
            items=_ROLE_ENUM_ITEMS,
            default="NONE",
        ),
    )
    bpy.types.Scene.riry_arp_face = EnumProperty(
        name="Face",
        description="Auto-Rig Pro facial setup for every head",
        items=FACE_ITEMS,
        default="STANDARD",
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
