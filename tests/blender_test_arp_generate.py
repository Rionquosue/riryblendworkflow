"""Headless Blender tests for bone roles and the ARP rig generator.

Auto-Rig Pro is not needed: the reference placement and weight transfer are
tested against small stand-in armatures.

Run from the repository root:

    blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_arp_generate.py
"""

import importlib.util
import pathlib
import sys
import traceback

import bpy
from mathutils import Matrix, Vector


ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = "riry_blend_workflow"

spec = importlib.util.spec_from_file_location(
    PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
addon = importlib.util.module_from_spec(spec)
sys.modules[PACKAGE] = addon
spec.loader.exec_module(addon)
gen = sys.modules[PACKAGE + ".riry_arp_generate"]

# name, head, tail, parent, role (character faces -Y, left is +X)
_BODY = (
    ("Hips", (0, 0, 1.0), (0, 0, 1.1), None, "ROOT"),
    ("Spine", (0, 0, 1.1), (0, 0, 1.3), "Hips", "SPINE"),
    ("Chest", (0, 0, 1.3), (0, 0, 1.45), "Spine", "SPINE"),
    ("Neck", (0, 0, 1.45), (0, 0, 1.55), "Chest", "NECK"),
    ("Head", (0, 0, 1.55), (0, 0, 1.75), "Neck", "HEAD"),
    ("Shoulder.L", (0.05, 0, 1.42), (0.15, 0, 1.42), "Chest", "SHOULDER"),
    ("UpperArm.L", (0.15, 0, 1.42), (0.4, 0, 1.42), "Shoulder.L", "UPPER_ARM"),
    ("LowerArm.L", (0.4, 0, 1.42), (0.65, 0, 1.42), "UpperArm.L", "FOREARM"),
    ("Hand.L", (0.65, 0, 1.42), (0.73, 0, 1.42), "LowerArm.L", "HAND"),
    ("Thigh.L", (0.1, 0, 1.0), (0.1, 0, 0.55), "Hips", "THIGH"),
    ("Shin.L", (0.1, 0, 0.55), (0.1, 0, 0.1), "Thigh.L", "SHIN"),
    ("Foot.L", (0.1, 0, 0.1), (0.1, -0.1, 0.02), "Shin.L", "FOOT"),
    ("Toes.L", (0.1, -0.1, 0.02), (0.1, -0.16, 0.02), "Foot.L", "TOES"),
    ("Hair", (0, 0, 1.75), (0, 0.05, 1.85), "Head", "NONE"),
)


def _reset():
    for collection in (bpy.data.objects, bpy.data.armatures, bpy.data.meshes):
        for item in list(collection):
            collection.remove(item)


def _armature(name, bones, location=(0, 0, 0)):
    data = bpy.data.armatures.new(name + "Data")
    obj = bpy.data.objects.new(name, data)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for bone_name, head, tail, parent, *_rest in bones:
        bone = data.edit_bones.new(bone_name)
        bone.head, bone.tail = head, tail
        if parent:
            bone.parent = data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def _body(mirror=True, location=(0, 0, 0)):
    bones = list(_BODY)
    if mirror:
        for name, head, tail, parent, role in _BODY:
            if name.endswith(".L"):
                flip = lambda p: (-p[0], p[1], p[2])
                bones.append((name[:-2] + ".R", flip(head), flip(tail), parent[:-2] + ".R" if parent.endswith(".L") else parent, role))
    obj = _armature("Body", bones, location)
    for name, *_points, role in bones:
        setattr(obj.pose.bones[name], gen.ROLE_PROPERTY, role)
    return obj


def _problems(obj, face="STANDARD"):
    return gen.build_plan(obj, face)["problems"]


def _tag(obj, roles):
    for name, role in roles.items():
        setattr(obj.pose.bones[name], gen.ROLE_PROPERTY, role)


def test_complete_body_has_no_problems():
    _reset()
    plan = gen.build_plan(_body())
    assert plan["problems"] == [], plan["problems"]
    assert gen.describe_limbs(plan) == "1 spine, 1 head, 2 arms, 2 legs"
    assert plan["sources"]["spine_01_ref.x"] == "Spine" and plan["sources"]["spine_02_ref.x"] == "Chest"
    assert plan["sources"]["arm_ref.r"] == "UpperArm.R" and plan["sources"]["leg_ref.l"] == "Shin.L"
    # Each limb hangs off the reference of its tagged parent bone.
    assert plan["parents"] == {
        "neck_ref.x": "spine_02_ref.x",
        "shoulder_ref.l": "spine_02_ref.x", "shoulder_ref.r": "spine_02_ref.x",
        "thigh_ref.l": "root_ref.x", "thigh_ref.r": "root_ref.x",
    }, plan["parents"]
    assert plan["tagged"] == 21


def test_missing_side_is_mirrored():
    _reset()
    plan = gen.build_plan(_body(mirror=False, location=(2, 0, 0)))
    assert plan["problems"] == [], plan["problems"]
    head, tail, _kind = plan["targets"]["arm_ref.r"]
    assert (head - Vector((2 - 0.15, 0, 1.42))).length < 1e-6, head
    assert "arm_ref.r" not in plan["sources"]
    assert any("mirrored" in note and "no matching bones" in note for note in plan["notes"]), plan["notes"]
    # The test arms are dead straight, which ARP's IK can't fold.
    assert any(note.startswith("The elbow") and "perfectly straight" in note for note in plan["notes"]), plan["notes"]


def test_problems_are_specific():
    _reset()
    obj = _body()
    setattr(obj.pose.bones["Head"], gen.ROLE_PROPERTY, "NONE")
    setattr(obj.pose.bones["Hand.R"], gen.ROLE_PROPERTY, "HAND")
    setattr(obj.pose.bones["LowerArm.R"], gen.ROLE_PROPERTY, "HAND")
    setattr(obj.pose.bones["Hair"], gen.ROLE_PROPERTY, "JAW")
    problems = _problems(obj, face="NONE")
    assert "The head at 'Neck' has no bone tagged Head" in problems, problems
    # Two Hands in a row: the second starts a new, incomplete arm.
    assert "The right arm at 'Shoulder.R' has no bone tagged Forearm" in problems, problems
    assert "The right arm at 'Hand.R' has no bone tagged Upper arm" in problems, problems
    assert any("'Hair'" in p and "face style" in p for p in problems), problems


def test_name_side_must_match_position():
    _reset()
    obj = _armature("Odd", [("Arm.L", (-0.2, 0, 1), (-0.4, 0, 1), None)])
    setattr(obj.pose.bones["Arm.L"], gen.ROLE_PROPERTY, "UPPER_ARM")
    assert any("named left but sits on the right" in p for p in _problems(obj))


def test_side_from_name_conventions():
    cases = {
        "Hand.L": ".l", "hand_l": ".l", "mixamorig:LeftHand": ".l", "L_Hand": ".l",
        "UpperArm.R": ".r", "thigh_r": ".r", "RightFoot": ".r",
        "Hips": None, "Ball": None, "Head": None,
    }
    for name, side in cases.items():
        assert gen.side_from_name(name) == side, (name, gen.side_from_name(name))


def test_backwards_character_is_refused():
    _reset()
    obj = _body()
    obj.rotation_euler = (0, 0, 3.14159265)
    bpy.context.view_layer.update()
    problems = _problems(obj)
    assert any("+Y" in p for p in problems), problems


def test_spine_and_neck_counts():
    _reset()
    bones = list(_BODY[:4]) + [
        ("Neck2", (0, 0, 1.5), (0, 0, 1.55), "Neck", "NECK"),
        ("Head", (0, 0, 1.55), (0, 0, 1.75), "Neck2", "HEAD"),
    ] + list(_BODY[5:13])
    bones[3] = ("Neck", (0, 0, 1.45), (0, 0, 1.5), "Chest", "NECK")
    obj = _armature("Body", bones)
    for name, *_points, role in bones:
        setattr(obj.pose.bones[name], gen.ROLE_PROPERTY, role)
    plan = gen.build_plan(obj)
    assert plan["problems"] == [], plan["problems"]
    assert plan["sources"]["subneck_1_ref.x"] == "Neck" and plan["sources"]["neck_ref.x"] == "Neck2"


def _fake_reference_rig():
    # A cut-down ARP reference layout, deliberately out of place and scale.
    bones = [
        ("root_ref.x", (0, 0, 2.0), (0, 0, 2.2), None),
        ("spine_01_ref.x", (0, 0, 2.2), (0, 0, 2.4), "root_ref.x"),
        ("thigh_ref.l", (0.2, 0, 2.0), (0.2, 0, 1.2), "root_ref.x"),
        ("leg_ref.l", (0.2, 0, 1.2), (0.2, 0, 0.3), "thigh_ref.l"),
        ("foot_ref.l", (0.2, 0, 0.3), (0.2, -0.2, 0.1), "leg_ref.l"),
        ("toes_ref.l", (0.2, -0.2, 0.1), (0.2, -0.3, 0.1), "foot_ref.l"),
        ("foot_heel_ref.l", (0.2, 0.05, 0.0), (0.2, 0.0, 0.0), "leg_ref.l"),
    ]
    rig = _armature("rig", bones, location=(0, 0, 0))
    bpy.ops.object.mode_set(mode="EDIT")
    for name in ("spine_01_ref.x", "leg_ref.l", "foot_ref.l", "toes_ref.l"):
        rig.data.edit_bones[name].use_connect = True
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def test_reference_bones_land_on_tagged_bones():
    _reset()
    body = _body(location=(1.0, 0, 0))
    plan = gen.build_plan(body)
    plan = dict(plan)
    plan["targets"] = {k: v for k, v in plan["targets"].items() if k in ("root_ref.x", "thigh_ref.l", "leg_ref.l", "foot_ref.l")}
    plan["parents"] = {}
    rig = _fake_reference_rig()
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    gen.position_references(rig, plan)
    bpy.ops.object.mode_set(mode="OBJECT")
    bones = rig.data.bones
    close = lambda a, b: (Vector(a) - Vector(b)).length < 1e-4
    assert close(bones["root_ref.x"].head_local, (1.0, 0, 1.0)), bones["root_ref.x"].head_local
    assert close(bones["leg_ref.l"].head_local, (1.1, 0, 0.55)) and close(bones["leg_ref.l"].tail_local, (1.1, 0, 0.1))
    assert close(bones["foot_ref.l"].tail_local, (1.1, -0.1, 0.02))
    # Untagged toes follow the foot (connected), the heel goes to the floor.
    assert close(bones["toes_ref.l"].head_local, bones["foot_ref.l"].tail_local)
    assert abs(bones["foot_heel_ref.l"].head_local.z - min(0.02, bones["toes_ref.l"].tail_local.z)) < 1e-4
    # Spine follows the root's move and scale (root 0.2 -> 0.1 long).
    assert close(bones["spine_01_ref.x"].tail_local, (1.0, 0, 1.2)), bones["spine_01_ref.x"].tail_local


def test_missing_reference_bone_is_an_error():
    _reset()
    plan = gen.build_plan(_body())
    rig = _fake_reference_rig()
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        gen.position_references(rig, plan)
    except gen.RiryARPGenerateError as error:
        assert "head_ref.x" in str(error)
    else:
        raise AssertionError("expected an error")
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def _skinned_mesh(armature):
    # Vertices along the left arm and the hair.
    points = [(0.2, 0, 1.42), (0.35, 0, 1.42), (0.5, 0, 1.42), (0.6, 0, 1.42), (0, 0.02, 1.8)]
    mesh = bpy.data.meshes.new("SkinData")
    mesh.from_pydata(points, [], [])
    obj = bpy.data.objects.new("Skin", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = armature
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    upper = obj.vertex_groups.new(name="UpperArm.L")
    upper.add([0, 1], 1.0, "REPLACE")
    upper.add([2], 0.4, "REPLACE")
    lower = obj.vertex_groups.new(name="LowerArm.L")
    lower.add([2], 0.6, "REPLACE")
    lower.add([3], 1.0, "REPLACE")
    obj.vertex_groups.new(name="Hair").add([4], 1.0, "REPLACE")
    obj.vertex_groups.new(name="Mask").add([0], 0.5, "REPLACE")
    return obj


def _fake_arp_rig(plan):
    # Reference bones where the plan put them, plus ARP-style deform bones.
    bones = [("c_traj", (0, 0, 0), (0, 0.1, 0), None)]
    for name, (head, tail, _kind) in plan["targets"].items():
        bones.append((name, tuple(head), tuple(tail), None))
    bones += [
        ("c_arm_twist_offset.l", (0.15, 0, 1.42), (0.25, 0, 1.42), None),
        ("arm_stretch.l", (0.25, 0, 1.42), (0.4, 0, 1.42), None),
        ("forearm_stretch.l", (0.4, 0, 1.42), (0.65, 0, 1.42), None),
        ("head.x", (0, 0, 1.55), (0, 0, 1.75), None),
    ]
    rig = _armature("rig", bones)
    for bone in rig.data.bones:
        bone.use_deform = bone.name in ("c_arm_twist_offset.l", "arm_stretch.l", "forearm_stretch.l", "head.x")
    return rig


def test_weights_move_to_arp_deform_bones():
    _reset()
    body = _body()
    plan = gen.build_plan(body)
    skin = _skinned_mesh(body)
    rig = _fake_arp_rig(plan)
    mapping, notes = gen.weight_targets(body, rig, plan, merge_untagged=True)
    assert sorted(s[0] for s in mapping["UpperArm.L"]) == ["arm_stretch.l", "c_arm_twist_offset.l"]
    assert [s[0] for s in mapping["Hair"]] == ["head.x"]
    gen.transfer_weights(body, rig, mapping, [skin])

    groups = {g.name for g in skin.vertex_groups}
    assert {"UpperArm.L", "LowerArm.L", "Hair"}.isdisjoint(groups), groups
    assert "Mask" in groups

    def weight(group, index):
        try:
            return skin.vertex_groups[group].weight(index)
        except RuntimeError:
            return 0.0

    assert weight("c_arm_twist_offset.l", 0) == 1.0
    assert weight("arm_stretch.l", 1) == 1.0
    assert abs(weight("arm_stretch.l", 2) - 0.4) < 1e-6 and abs(weight("forearm_stretch.l", 2) - 0.6) < 1e-6
    assert weight("head.x", 4) == 1.0
    assert skin.modifiers["Armature"].object == rig and skin.parent == rig
    for index in range(5):
        total = sum(g.weight for g in skin.data.vertices[index].groups if skin.vertex_groups[g.group].name != "Mask")
        assert abs(total - 1.0) < 1e-6, (index, total)


def test_untagged_weights_can_be_left_alone():
    _reset()
    body = _body()
    plan = gen.build_plan(body)
    skin = _skinned_mesh(body)
    rig = _fake_arp_rig(plan)
    mapping, _notes = gen.weight_targets(body, rig, plan, merge_untagged=False)
    gen.transfer_weights(body, rig, mapping, [skin])
    assert "Hair" in skin.vertex_groups


def test_fill_chain_and_clear():
    _reset()
    body = _body()
    for pose_bone in body.pose.bones:
        setattr(pose_bone, gen.ROLE_PROPERTY, "NONE")
    setattr(body.pose.bones["Thigh.L"], gen.ROLE_PROPERTY, "THIGH")
    body.data.bones.active = body.data.bones["Thigh.L"]
    bpy.ops.object.mode_set(mode="POSE")
    assert bpy.ops.riry.arp_fill_chain() == {"FINISHED"}
    roles = {name: gen.bone_role(body.pose.bones[name]) for name in ("Shin.L", "Foot.L", "Toes.L")}
    assert roles == {"Shin.L": "SHIN", "Foot.L": "FOOT", "Toes.L": "TOES"}, roles
    assert bpy.ops.riry.arp_clear_roles() == {"FINISHED"}
    assert all(gen.bone_role(pb) == "NONE" for pb in body.pose.bones)
    bpy.ops.object.mode_set(mode="OBJECT")


# name, head, tail, parent, role: a dog facing -Y.
_DOG = (
    ("Hips", (0, 0.3, 0.6), (0, 0.2, 0.6), None, "ROOT"),
    ("Back", (0, 0.2, 0.6), (0, -0.1, 0.62), "Hips", "SPINE"),
    ("Chest", (0, -0.1, 0.62), (0, -0.3, 0.64), "Back", "SPINE"),
    ("Neck", (0, -0.3, 0.64), (0, -0.4, 0.8), "Chest", "NECK"),
    ("Head", (0, -0.4, 0.8), (0, -0.45, 0.95), "Neck", "HEAD"),
    ("Snout", (0, -0.45, 0.85), (0, -0.65, 0.8), "Head", "MUZZLE"),
    ("Jaw", (0, -0.42, 0.8), (0, -0.6, 0.76), "Head", "JAW"),
    ("Ear1.L", (0.05, -0.42, 0.95), (0.08, -0.42, 1.0), "Head", "EAR"),
    ("Ear2.L", (0.08, -0.42, 1.0), (0.1, -0.42, 1.05), "Ear1.L", "EAR"),
    ("Tail1", (0, 0.3, 0.6), (0, 0.45, 0.62), "Hips", "TAIL"),
    ("Tail2", (0, 0.45, 0.62), (0, 0.6, 0.6), "Tail1", "TAIL"),
    ("Tail3", (0, 0.6, 0.6), (0, 0.72, 0.55), "Tail2", "TAIL"),
    ("FrontLeg.L", (0.1, -0.25, 0.55), (0.1, -0.24, 0.32), "Chest", "THIGH"),
    ("FrontShin.L", (0.1, -0.24, 0.32), (0.1, -0.26, 0.08), "FrontLeg.L", "SHIN"),
    ("FrontPaw.L", (0.1, -0.26, 0.08), (0.1, -0.32, 0.02), "FrontShin.L", "FOOT"),
    ("Hip.L", (0.1, 0.25, 0.6), (0.1, 0.2, 0.42), "Hips", "THIGH_UPPER"),
    ("HindLeg.L", (0.1, 0.2, 0.42), (0.1, 0.28, 0.25), "Hip.L", "THIGH"),
    ("HindShin.L", (0.1, 0.28, 0.25), (0.1, 0.26, 0.08), "HindLeg.L", "SHIN"),
    ("HindPaw.L", (0.1, 0.26, 0.08), (0.1, 0.2, 0.02), "HindShin.L", "FOOT"),
)


def _dog():
    bones = list(_DOG)
    for name, head, tail, parent, _role in _DOG:
        if name.endswith(".L"):
            flip = lambda p: (-p[0], p[1], p[2])
            bones.append((name[:-2] + ".R", flip(head), flip(tail), parent[:-2] + ".R" if parent.endswith(".L") else parent, "NONE"))
    obj = _armature("Dog", bones)
    _tag(obj, {name: role for name, *_points, role in bones})
    return obj


def test_quadruped_with_tail_ears_and_muzzle():
    _reset()
    dog = _dog()
    assert any("Long muzzle" in p for p in _problems(dog, "STANDARD"))
    plan = gen.build_plan(dog, "MUZZLE")
    assert plan["problems"] == [], plan["problems"]
    assert gen.describe_limbs(plan) == "1 spine, 1 head, 4 legs, 1 tail, 2 ears", gen.describe_limbs(plan)
    sources = plan["sources"]
    # Front legs come first (facing -Y); the hind legs are 3-bone duplicates.
    assert sources["thigh_ref.l"] == "FrontLeg.L" and sources["foot_ref.l"] == "FrontPaw.L"
    assert sources["thigh_b_ref_dupli_001.l"] == "Hip.L" and sources["foot_ref_dupli_001.l"] == "HindPaw.L"
    # Right side tagged nowhere: mirrored, with weights from the matching bones.
    assert sources["foot_ref_dupli_001.r"] == "HindPaw.R" and sources["ear_02_ref.r"] == "Ear2.R"
    assert [sources[f"tail_{i:02d}_ref.x"] for i in range(3)] == ["Tail1", "Tail2", "Tail3"]
    assert sources["muzzle_ref.x"] == "Snout" and sources["jaw_ref.x"] == "Jaw"
    parents = plan["parents"]
    assert parents["thigh_ref.l"] == "spine_02_ref.x" and parents["thigh_b_ref_dupli_001.r"] == "root_ref.x"
    assert parents["tail_00_ref.x"] == "root_ref.x" and parents["ear_01_ref.l"] == "head_ref.x"
    assert parents["neck_ref.x"] == "spine_02_ref.x"


def test_extra_arms_become_duplicate_limbs():
    _reset()
    bones = list(_BODY[:9])
    bones += [
        ("Shoulder2.L", (0.05, 0, 1.25), (0.15, 0, 1.25), "Chest", "SHOULDER"),
        ("UpperArm2.L", (0.15, 0, 1.25), (0.4, -0.01, 1.25), "Shoulder2.L", "UPPER_ARM"),
        ("LowerArm2.L", (0.4, -0.01, 1.25), (0.65, 0, 1.25), "UpperArm2.L", "FOREARM"),
        ("Hand2.L", (0.65, 0, 1.25), (0.73, 0, 1.25), "LowerArm2.L", "HAND"),
    ]
    obj = _armature("Four", bones)
    _tag(obj, {name: role for name, *_points, role in bones})
    plan = gen.build_plan(obj)
    assert plan["problems"] == [], plan["problems"]
    assert gen.describe_limbs(plan) == "1 spine, 1 head, 4 arms"
    assert plan["sources"]["hand_ref.l"] == "Hand.L" and plan["sources"]["hand_ref_dupli_001.l"] == "Hand2.L"
    assert "hand_ref_dupli_001.r" in plan["targets"]


def test_branching_chains_split_into_limbs():
    _reset()
    bones = [
        ("Base", (0, 0, 1), (0, 0, 0.9), None, "ROOT"),
        ("T1", (0, 0, 0.9), (0, -0.1, 0.8), "Base", "CHAIN"),
        ("T2", (0, -0.1, 0.8), (0, -0.2, 0.7), "T1", "CHAIN"),
        ("A1", (0, -0.2, 0.7), (0.1, -0.3, 0.6), "T2", "CHAIN"),
        ("A2", (0.1, -0.3, 0.6), (0.2, -0.4, 0.5), "A1", "CHAIN"),
        ("B1", (0, -0.2, 0.7), (-0.1, -0.3, 0.6), "T2", "CHAIN"),
        ("B2", (-0.1, -0.3, 0.6), (-0.2, -0.4, 0.5), "B1", "CHAIN"),
        ("Stub", (0, 0, 1), (0, 0.1, 1.1), "Base", "CHAIN"),
    ]
    obj = _armature("Squid", bones)
    _tag(obj, {name: role for name, *_points, role in bones})
    plan = gen.build_plan(obj)
    assert "The chain at 'Stub' needs at least 2 bones (ARP Spline IK)" in plan["problems"], plan["problems"]
    _tag(obj, {"Stub": "NONE"})
    plan = gen.build_plan(obj)
    assert plan["problems"] == [], plan["problems"]
    assert gen.describe_limbs(plan) == "1 spine, 2 chains"
    main_chain = [plan["sources"][f"spline_{i:02d}_ref.x"] for i in range(1, 5)]
    assert main_chain == ["T1", "T2", "A1", "A2"], main_chain
    assert plan["sources"]["spline_01_ref_dupli_001.x"] == "B1"
    assert plan["parents"]["spline_01_ref_dupli_001.x"] == "spline_02_ref.x"
    assert plan["parents"]["spline_01_ref.x"] == "root_ref.x"


def test_muzzle_stretches_along_the_snout_only():
    mapping, _rotation, across = gen._stretch(
        Vector((0, 0, 0)), Vector((0, -1, 0)), Vector((0, 0, 0)), Vector((0, -3, 0)), 0.5
    )
    assert (mapping(Vector((0, -1, 0))) - Vector((0, -3, 0))).length < 1e-6
    assert (mapping(Vector((1, -1, 0))) - Vector((0.5, -3, 0))).length < 1e-6
    assert across == 0.5
    # When the old mouth reaches past the old muzzle, its front lands on the new tip.
    mapping, _rotation, _across = gen._stretch(
        Vector((0, 0, 0)), Vector((0, -1, 0)), Vector((0, 0, 0)), Vector((0, -3, 0)), 1.0, reach0=1.5
    )
    assert (mapping(Vector((0, -1.5, 0))) - Vector((0, -3, 0))).length < 1e-6


def test_fill_chain_repeats_tail_roles():
    _reset()
    dog = _dog()
    _tag(dog, {"Tail2": "NONE", "Tail3": "NONE"})
    bpy.context.view_layer.objects.active = dog
    dog.data.bones.active = dog.data.bones["Tail1"]
    bpy.ops.object.mode_set(mode="POSE")
    assert bpy.ops.riry.arp_fill_chain() == {"FINISHED"}
    assert gen.bone_role(dog.pose.bones["Tail3"]) == "TAIL"
    bpy.ops.object.mode_set(mode="OBJECT")


def test_generate_needs_auto_rig_pro():
    _reset()
    body = _body()
    bpy.context.view_layer.objects.active = body
    assert not bpy.ops.riry.arp_generate_rig.poll()


class _FakeLayout:
    def __init__(self, calls):
        self.calls = calls

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name in ("box", "row", "column"):
                return self
            return None
        return record


def test_panel_lives_in_riry_tools_sidebar():
    panel_cls = gen.RIRY_PT_arp_generate
    assert panel_cls.bl_category == "Riry Tools" and panel_cls.bl_parent_id == "RIRY_PT_workflow"
    _reset()
    body = _body()
    bpy.context.view_layer.objects.active = body
    body.data.bones.active = body.data.bones["Hips"]
    calls = []
    panel = type("Panel", (), {"layout": _FakeLayout(calls)})()
    panel_cls.draw(panel, bpy.context)
    props = [args[1] for name, args, _kw in calls if name == "prop"]
    assert {gen.ROLE_PROPERTY, "riry_arp_face", "riry_arp_merge_untagged"} <= set(props), props
    ops = [args[0] for name, args, _kw in calls if name == "operator"]
    assert "riry.arp_generate_rig" in ops


def main():
    addon.register()
    tests = [(name, func) for name, func in globals().items() if name.startswith("test_")]
    failures = 0
    for name, func in tests:
        try:
            func()
        except Exception:
            failures += 1
            print(f"FAIL {name}")
            traceback.print_exc()
        else:
            print(f"ok   {name}")
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    addon.unregister()
    assert not hasattr(bpy.types.PoseBone, gen.ROLE_PROPERTY)
    print(f"{len(tests) - failures}/{len(tests)} passed")
    if failures:
        raise SystemExit(1)


main()
