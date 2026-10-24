"""Headless Blender tests for the blank facial Action creator.

Run from the repository root:

    blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_blank_actions.py

The script registers the whole add-on from this checkout, builds a small rig
with ARP-style face controllers, and drives the real operator.
"""

import importlib.util
import pathlib
import sys
import traceback

import bpy


ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = "riry_blend_workflow"

FACE_BONES = {
    # name: rotation mode
    "c_jawbone.x": "QUATERNION",
    "c_lips_top.x": "XYZ",
    "c_eyelid_top.l": "AXIS_ANGLE",
    'c_tongue "01"': "YXZ",  # Quotes exercise data-path escaping.
}
OTHER_BONES = ("c_hand.l", "spine")


def _import_addon():
    spec = importlib.util.spec_from_file_location(
        PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


addon = _import_addon()
blank = sys.modules[PACKAGE + ".riry_make_blank_actions"]
shape_sets = sys.modules[PACKAGE + ".riry_facial_shape_sets"]
blendshapes = sys.modules[PACKAGE + ".blendshapes"]


# -----------------------------------------------------------------------------
# Fixtures / helpers
# -----------------------------------------------------------------------------

def _reset_file():
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for armature in list(bpy.data.armatures):
        bpy.data.armatures.remove(armature)


def _build_rig():
    _reset_file()
    scene = bpy.context.scene
    data = bpy.data.armatures.new("RigData")
    rig = bpy.data.objects.new("Rig", data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    face = data.collections.new("Face")
    for index, name in enumerate(tuple(FACE_BONES) + OTHER_BONES):
        bone = data.edit_bones.new(name)
        bone.head = (index, 0.0, 0.0)
        bone.tail = (index, 0.0, 1.0)
        if name in FACE_BONES:
            face.assign(bone)
    bpy.ops.object.mode_set(mode="OBJECT")

    for name, mode in FACE_BONES.items():
        pose_bone = rig.pose.bones[name]
        pose_bone.rotation_mode = mode
        # A deliberately non-neutral pose that must survive the operator.
        pose_bone.location = (0.1, 0.2, 0.3)
        pose_bone.rotation_quaternion = (0.9, 0.1, 0.2, 0.3)
        pose_bone.rotation_euler = (0.4, 0.5, 0.6)
        pose_bone.rotation_axis_angle = (0.7, 0.0, 1.0, 0.0)
        pose_bone.scale = (1.5, 1.5, 1.5)

    # An existing Action on a non-face bone that must stay assigned.
    idle = bpy.data.actions.new("Idle")
    idle.use_fake_user = True
    rig.animation_data_create().action = idle
    rig.pose.bones["c_hand.l"].keyframe_insert("location", frame=1)

    scene.frame_set(7)
    return rig


def _rig_state(rig):
    animation_data = rig.animation_data
    pose = {
        pose_bone.name: tuple(
            tuple(round(value, 6) for value in getattr(pose_bone, channel))
            for channel in blank._POSE_CHANNELS
        )
        for pose_bone in rig.pose.bones
    }
    return {
        "action": animation_data.action.name if animation_data and animation_data.action else None,
        "slot": (
            animation_data.action_slot.identifier
            if animation_data and animation_data.action_slot else None
        ),
        "frame": bpy.context.scene.frame_current,
        "pose": pose,
    }


def _run(action_set):
    try:
        return bpy.ops.riry.make_blank_actions(action_set=action_set)
    except RuntimeError:
        # In background mode an operator that reports ERROR raises here.
        return {"CANCELLED"}


def _set_actions(set_id):
    return [bpy.data.actions.get(name) for name in shape_sets.ACTION_SETS[set_id]]


def _assert_neutral_action(action, rig, frame):
    assert action is not None
    assert action.use_fake_user, action.name
    slot = action.slots[0]
    curves = blank._action_fcurves(action, slot)
    expected = blank._expected_curves([rig.pose.bones[name] for name in FACE_BONES])
    found = {(fc.data_path, fc.array_index): fc for fc in curves}
    assert set(found) == set(expected), (action.name, sorted(set(found) ^ set(expected)))
    for key, value in expected.items():
        points = found[key].keyframe_points
        assert len(points) == 1, key
        assert abs(points[0].co[0] - frame) < 1e-4, key
        assert abs(points[0].co[1] - value) < 1e-5, (key, points[0].co[1], value)


# -----------------------------------------------------------------------------
# Tests
# -----------------------------------------------------------------------------

def test_scene_property_defaults_to_condensed():
    assert getattr(bpy.context.scene, blank.UE_MODE_PROPERTY) == "CONDENSED"
    assert blank.UE_MODE_ACTION_SETS == {"CONDENSED": "UNIFIED", "FULL": "UNIFIED_FULL"}


def test_every_set_creates_verified_actions():
    rig = _build_rig()
    before = _rig_state(rig)
    for set_id, count in shape_sets.EXPECTED_COUNTS.items():
        if set_id == "UNIFIED_FULL":
            continue
        assert _run(set_id) == {"FINISHED"}, set_id
        actions = _set_actions(set_id)
        assert len(actions) == count
        for action in actions:
            _assert_neutral_action(action, rig, before["frame"])
    assert _rig_state(rig) == before


def test_full_after_condensed_creates_only_missing():
    rig = _build_rig()
    assert _run("UNIFIED") == {"FINISHED"}
    condensed = set(shape_sets.ACTION_SETS["UNIFIED"])
    full = shape_sets.ACTION_SETS["UNIFIED_FULL"]
    before_count = len(bpy.data.actions)
    before = _rig_state(rig)

    assert _run("UNIFIED_FULL") == {"FINISHED"}
    new = [name for name in full if name not in condensed]
    assert len(bpy.data.actions) == before_count + len(new)
    for action in _set_actions("UNIFIED_FULL"):
        _assert_neutral_action(action, rig, before["frame"])
    assert _rig_state(rig) == before


def test_full_mode_alone_creates_102():
    rig = _build_rig()
    before = _rig_state(rig)
    assert _run("UNIFIED_FULL") == {"FINISHED"}
    ue_actions = [a for a in bpy.data.actions if a.name.startswith("UE_")]
    assert len(ue_actions) == 102
    assert not any(a.name.startswith("UE_") and a.name.removeprefix("UE_vrc_ue_") in {
        "EyeClosed", "MouthSmile", "BrowDown", "LipPucker", "MouthOpen",
    } for a in bpy.data.actions)
    assert _rig_state(rig) == before


def test_rerun_skips_and_changes_nothing():
    rig = _build_rig()
    assert _run("UNIFIED_FULL") == {"FINISHED"}
    names = sorted(a.name for a in bpy.data.actions)
    before = _rig_state(rig)
    assert _run("UNIFIED_FULL") == {"FINISHED"}
    assert sorted(a.name for a in bpy.data.actions) == names
    assert _rig_state(rig) == before


def test_failure_mid_set_rolls_back_everything():
    rig = _build_rig()
    before_names = sorted(a.name for a in bpy.data.actions)
    before = _rig_state(rig)
    original = blank._key_neutral_controller
    calls = {"count": 0}

    def flaky(pose_bone, frame):
        calls["count"] += 1
        if calls["count"] == 40:
            raise RuntimeError("injected failure")
        original(pose_bone, frame)

    blank._key_neutral_controller = flaky
    try:
        assert _run("UNIFIED_FULL") == {"CANCELLED"}
    finally:
        blank._key_neutral_controller = original
    assert calls["count"] == 40
    assert sorted(a.name for a in bpy.data.actions) == before_names
    assert _rig_state(rig) == before


def test_verification_failure_rolls_back():
    rig = _build_rig()
    before_names = sorted(a.name for a in bpy.data.actions)
    before = _rig_state(rig)
    original = blank._expected_curves

    def demanding(controllers):
        expected = original(controllers)
        expected[('pose.bones["missing"].location', 0)] = 0.0
        return expected

    blank._expected_curves = demanding
    try:
        assert _run("VISEME") == {"CANCELLED"}
    finally:
        blank._expected_curves = original
    assert sorted(a.name for a in bpy.data.actions) == before_names
    assert _rig_state(rig) == before


def test_keying_preferences_do_not_skip_keys():
    # Python keyframe_insert ignores "Only Insert Available/Needed", but the
    # return-value check and verification guard against that changing.
    rig = _build_rig()
    edit = bpy.context.preferences.edit
    edit.use_keyframe_insert_available = True
    edit.use_keyframe_insert_needed = True
    try:
        assert _run("VISEME") == {"FINISHED"}
    finally:
        edit.use_keyframe_insert_available = False
        edit.use_keyframe_insert_needed = False
    for action in _set_actions("VISEME"):
        _assert_neutral_action(action, rig, bpy.context.scene.frame_current)


def test_visual_keying_never_leaves_non_neutral_actions():
    rig = _build_rig()
    constraint = rig.pose.bones["c_jawbone.x"].constraints.new("LIMIT_LOCATION")
    constraint.use_min_x = True
    constraint.min_x = 0.5
    edit = bpy.context.preferences.edit
    edit.use_visual_keying = True
    try:
        result = _run("VISEME")
    finally:
        edit.use_visual_keying = False
    if result == {"FINISHED"}:
        for action in _set_actions("VISEME"):
            _assert_neutral_action(action, rig, bpy.context.scene.frame_current)
    else:
        assert not any(a.name.startswith("VIS_") for a in bpy.data.actions)


def test_rig_without_animation_data_is_left_clean():
    rig = _build_rig()
    rig.animation_data_clear()
    assert _run("VISEME") == {"FINISHED"}
    assert rig.animation_data is None


def test_edit_mode_is_refused():
    rig = _build_rig()
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        assert _run("VISEME") == {"CANCELLED"}
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
    assert not any(a.name.startswith("VIS_") for a in bpy.data.actions)


def test_nla_tweak_mode_is_refused():
    rig = _build_rig()
    animation_data = rig.animation_data
    track = animation_data.nla_tracks.new()
    track.strips.new("Idle", 1, animation_data.action)
    animation_data.action = None
    animation_data.use_tweak_mode = True
    try:
        assert _run("VISEME") == {"CANCELLED"}
    finally:
        animation_data.use_tweak_mode = False
    assert not any(a.name.startswith("VIS_") for a in bpy.data.actions)


def test_no_armature_is_refused():
    _reset_file()
    assert _run("VISEME") == {"CANCELLED"}
    assert len(bpy.data.actions) == 0


def test_blendshape_generator_finds_full_actions():
    rig = _build_rig()
    assert _run("UNIFIED_FULL") == {"FINISHED"}
    found = {action.name for action in blendshapes._filtered_actions(rig)}
    assert set(shape_sets.ACTION_SETS["UNIFIED_FULL"]) <= found
    assert blendshapes._shape_key_name("UE_vrc_ue_TongueTwistLeft") == "vrc_ue_TongueTwistLeft"


class _FakeLayout:
    """Records operator buttons drawn by a panel."""

    def __init__(self, buttons):
        self.buttons = buttons

    def label(self, **_kwargs):
        pass

    def prop(self, *_args, **_kwargs):
        pass

    def row(self, **_kwargs):
        return self

    def box(self):
        return self

    def operator(self, idname, text="", **_kwargs):
        button = type("Button", (), {})()
        button.idname = idname
        button.text = text
        self.buttons.append(button)
        return button


def test_panel_ue_button_follows_mode():
    scene = bpy.context.scene
    for mode, set_id, count in (("CONDENSED", "UNIFIED", 61), ("FULL", "UNIFIED_FULL", 102)):
        setattr(scene, blank.UE_MODE_PROPERTY, mode)
        buttons = []
        panel = type("Panel", (), {"layout": _FakeLayout(buttons)})()
        blank.RIRY_PT_make_blank_actions.draw(panel, bpy.context)
        assert [b.action_set for b in buttons] == ["VISEME", "ARKIT", set_id], mode
        assert buttons[-1].text == f"Create UE blank actions ({count})"
    setattr(scene, blank.UE_MODE_PROPERTY, "CONDENSED")


def test_unregister_removes_scene_property():
    addon.unregister()
    try:
        assert not hasattr(bpy.types.Scene, blank.UE_MODE_PROPERTY)
    finally:
        addon.register()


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
    addon.unregister()
    print(f"{len(tests) - failures}/{len(tests)} passed")
    if failures:
        raise SystemExit(1)


main()
