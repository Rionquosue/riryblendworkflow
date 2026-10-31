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


def test_full_mode_alone_creates_98():
    rig = _build_rig()
    before = _rig_state(rig)
    assert _run("UNIFIED_FULL") == {"FINISHED"}
    ue_actions = [a for a in bpy.data.actions if a.name.startswith("UE_")]
    assert len(ue_actions) == 98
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


def _draw(panel_class):
    buttons = []
    panel = type("Panel", (), {"layout": _FakeLayout(buttons)})()
    panel_class.draw(panel, bpy.context)
    return buttons


def test_each_set_has_its_own_panel():
    for panel_class in (
        blank.RIRY_PT_generate_visemes, blank.RIRY_PT_generate_arkit, blank.RIRY_PT_generate_unified,
    ):
        assert panel_class.bl_category == "Riry Tools"
        assert panel_class.bl_parent_id == "RIRY_PT_workflow"
        assert hasattr(bpy.types, panel_class.bl_idname)
    assert not hasattr(bpy.types, "RIRY_PT_make_blank_actions")
    assert [b.action_set for b in _draw(blank.RIRY_PT_generate_visemes)] == ["VISEME"]
    assert [b.action_set for b in _draw(blank.RIRY_PT_generate_arkit)] == ["ARKIT"]


def test_panel_ue_buttons_follow_mode():
    scene = bpy.context.scene
    for mode, set_id, count, one_side in (
        ("CONDENSED", "UNIFIED", 61, 40), ("FULL", "UNIFIED_FULL", 98, 57),
    ):
        setattr(scene, blank.UE_MODE_PROPERTY, mode)
        buttons = _draw(blank.RIRY_PT_generate_unified)
        assert [b.idname for b in buttons] == [
            "riry.make_blank_actions", "riry.make_blank_actions", "riry.make_blank_actions",
            "riry.mirror_facial_actions", "riry.mirror_facial_actions",
        ], mode
        assert all(b.action_set == set_id for b in buttons), mode
        assert [b.text for b in buttons] == [
            f"Create UE blank actions ({count})",
            f"Only Left ({one_side})",
            f"Only Right ({one_side})",
            "Generate Right from Left",
            "Generate Left from Right",
        ], mode
        assert [b.side for b in buttons[:3]] == ["ALL", "LEFT", "RIGHT"]
        assert [b.source_side for b in buttons[3:]] == ["LEFT", "RIGHT"]
    setattr(scene, blank.UE_MODE_PROPERTY, "CONDENSED")


# -----------------------------------------------------------------------------
# One side at a time, and mirroring
# -----------------------------------------------------------------------------

MIRROR_BONES = {
    # name: (x position, rotation mode)
    "c_jawbone.x": (0.0, "QUATERNION"),
    "c_lips_corner.l": (0.3, "QUATERNION"),
    "c_lips_corner.r": (-0.3, "QUATERNION"),
    "c_eyelid_top.l": (0.5, "XYZ"),
    "c_eyelid_top.r": (-0.5, "XYZ"),
    "c_cheek_smile.l": (0.4, "AXIS_ANGLE"),
    "c_cheek_smile.r": (-0.4, "AXIS_ANGLE"),
}


def _build_mirror_rig(extra_face_bones=()):
    _reset_file()
    scene = bpy.context.scene
    data = bpy.data.armatures.new("MirrorData")
    rig = bpy.data.objects.new("MirrorRig", data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    face = data.collections.new("Face")
    data.collections.new("Body")
    bones = dict(MIRROR_BONES)
    bones.update({name: (0.7, "QUATERNION") for name in extra_face_bones})
    for name, (x, _mode) in bones.items():
        bone = data.edit_bones.new(name)
        bone.head = (x, 0.0, 0.0)
        bone.tail = (x, 0.0, 0.2)
        face.assign(bone)
    body = data.edit_bones.new("spine")
    body.tail = (0.0, 0.0, 1.0)
    data.collections["Body"].assign(body)
    bpy.ops.object.mode_set(mode="OBJECT")

    for name, (_x, mode) in bones.items():
        rig.pose.bones[name].rotation_mode = mode
    # Hidden things Copy Pose would otherwise skip; all must be restored.
    face.is_visible = False
    blank._hide_owners(rig.pose.bones["c_lips_corner.r"])[-1].hide = True
    blank._select_owner(rig.pose.bones["spine"]).select = True
    rig.pose.bones["c_eyelid_top.r"].location = (0.0, 0.05, 0.0)  # Non-neutral user pose.
    scene.frame_set(4)
    return rig


def _display_state(rig):
    return (
        {pb.name: blank._select_owner(pb).select for pb in rig.pose.bones},
        {pb.name: [o.hide for o in blank._hide_owners(pb)] for pb in rig.pose.bones},
        {c.name: c.is_visible for c in rig.data.collections_all},
        rig.mode,
        bpy.context.view_layer.objects.active.name,
    )


def _ue(name):
    return bpy.data.actions.get("UE_vrc_ue_" + name)


def _curve(action, data_path, index):
    for fcurve in blank._action_fcurves(action, action.slots[0]):
        if fcurve.data_path == data_path and fcurve.array_index == index:
            return fcurve
    raise AssertionError(f"{action.name} has no {data_path}[{index}]")


def _set_key(action, bone, channel, index, value, frame=None):
    fcurve = _curve(action, f'pose.bones["{bone}"].{channel}', index)
    if frame is None:
        fcurve.keyframe_points[0].co[1] = value
    else:
        fcurve.keyframe_points.insert(frame, value)
    fcurve.update()


def _key_value(action, bone, channel, index, frame):
    return _curve(action, f'pose.bones["{bone}"].{channel}', index).evaluate(frame)


def _run_mirror(set_id, source_side):
    try:
        return bpy.ops.riry.mirror_facial_actions(action_set=set_id, source_side=source_side)
    except RuntimeError:
        return {"CANCELLED"}


def _run_side(set_id, side):
    try:
        return bpy.ops.riry.make_blank_actions(action_set=set_id, side=side)
    except RuntimeError:
        return {"CANCELLED"}


def test_only_one_side_creates_that_side_and_centre():
    _build_mirror_rig()
    for set_id in ("UNIFIED", "UNIFIED_FULL"):
        for side, other in (("LEFT", "Right"), ("RIGHT", "Left")):
            for action in list(bpy.data.actions):
                bpy.data.actions.remove(action)
            assert _run_side(set_id, side) == {"FINISHED"}, (set_id, side)
            names = {action.name for action in bpy.data.actions}
            assert names == set(shape_sets.side_names(shape_sets.ACTION_SETS[set_id], side))
            assert not any(name.endswith(other) for name in names)
            assert "UE_vrc_ue_JawOpen" in names
    assert _run_side("VISEME", "LEFT") == {"CANCELLED"}


def test_right_from_left_mirrors_with_blender_flip():
    rig = _build_mirror_rig()
    assert _run_side("UNIFIED", "LEFT") == {"FINISHED"}
    frame = bpy.context.scene.frame_current
    jaw = _ue("JawLeft")
    _set_key(jaw, "c_jawbone.x", "location", 0, 0.3)
    _set_key(jaw, "c_jawbone.x", "location", 0, 0.6, frame=12)  # A second frame.
    smile = _ue("MouthSmileLeft")
    for index, value in enumerate((0.01, 0.02, 0.03)):
        _set_key(smile, "c_lips_corner.l", "location", index, value)
    _set_key(smile, "c_eyelid_top.l", "rotation_euler", 2, 0.25)
    before_display = _display_state(rig)
    before_pose = _rig_state(rig)
    before_count = len(bpy.data.actions)

    assert _run_mirror("UNIFIED", "LEFT") == {"FINISHED"}
    assert len(bpy.data.actions) == before_count + 21
    assert _display_state(rig) == before_display
    assert _rig_state(rig) == before_pose

    jaw_right = _ue("JawRight")
    assert jaw_right.use_fake_user
    assert abs(_key_value(jaw_right, "c_jawbone.x", "location", 0, frame) + 0.3) < 1e-5
    assert abs(_key_value(jaw_right, "c_jawbone.x", "location", 0, 12) + 0.6) < 1e-5
    assert len(_curve(jaw_right, 'pose.bones["c_jawbone.x"].location', 1).keyframe_points) == 2

    smile_right = _ue("MouthSmileRight")
    for index, value in enumerate((-0.01, 0.02, 0.03)):
        assert abs(_key_value(smile_right, "c_lips_corner.r", "location", index, frame) - value) < 1e-5
        assert abs(_key_value(smile_right, "c_lips_corner.l", "location", index, frame)) < 1e-5
    assert abs(_key_value(smile_right, "c_eyelid_top.r", "rotation_euler", 2, frame) + 0.25) < 1e-5
    # Every face control is keyed, with each bone's own rotation channel.
    paths = {fc.data_path for fc in blank._action_fcurves(smile_right, smile_right.slots[0])}
    assert 'pose.bones["c_cheek_smile.r"].rotation_axis_angle' in paths
    assert 'pose.bones["c_cheek_smile.r"].rotation_quaternion' not in paths
    assert len(paths) == len(MIRROR_BONES) * 3
    # The Left originals are untouched.
    assert abs(_key_value(jaw, "c_jawbone.x", "location", 0, frame) - 0.3) < 1e-5

    # Running again skips everything that now exists.
    names = sorted(action.name for action in bpy.data.actions)
    assert _run_mirror("UNIFIED", "LEFT") == {"FINISHED"}
    assert sorted(action.name for action in bpy.data.actions) == names


def test_left_from_right_and_pose_mode_kept():
    rig = _build_mirror_rig()
    assert _run_side("UNIFIED_FULL", "RIGHT") == {"FINISHED"}
    _set_key(_ue("EyeClosedRight"), "c_eyelid_top.r", "location", 2, -0.04)
    bpy.ops.object.mode_set(mode="POSE")
    before_display = _display_state(rig)
    assert _run_mirror("UNIFIED_FULL", "RIGHT") == {"FINISHED"}
    assert _display_state(rig) == before_display
    assert rig.mode == "POSE"
    frame = bpy.context.scene.frame_current
    assert abs(_key_value(_ue("EyeClosedLeft"), "c_eyelid_top.l", "location", 2, frame) + 0.04) < 1e-5
    assert all(_ue(name.removeprefix("UE_vrc_ue_")) for name in shape_sets.ACTION_SETS["UNIFIED_FULL"])
    bpy.ops.object.mode_set(mode="OBJECT")


def test_mirror_aborts_when_a_bone_has_no_partner():
    rig = _build_mirror_rig(extra_face_bones=("c_nose_tip.l",))
    assert _run_side("UNIFIED", "LEFT") == {"FINISHED"}
    names = sorted(action.name for action in bpy.data.actions)
    before = (_display_state(rig), _rig_state(rig))
    assert _run_mirror("UNIFIED", "LEFT") == {"CANCELLED"}
    assert sorted(action.name for action in bpy.data.actions) == names
    assert (_display_state(rig), _rig_state(rig)) == before
    try:
        blank._mirror_action_set(bpy.context, "UNIFIED", "LEFT")
    except blank.RiryActionError as error:
        assert '"c_nose_tip.l"' in str(error) and '"c_nose_tip.r"' in str(error), error
    else:
        raise AssertionError("mirroring should have aborted")


def test_mirror_aborts_when_a_keyed_bone_has_no_partner():
    rig = _build_mirror_rig()
    assert _run_side("UNIFIED", "LEFT") == {"FINISHED"}
    # A non-face bone keyed in one source Action must also have a partner.
    bpy.ops.object.mode_set(mode="EDIT")
    bone = rig.data.edit_bones.new("tail_tip.l")
    bone.tail = (0.0, 1.0, 0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.animation_data_create().action = _ue("JawLeft")
    rig.pose.bones["tail_tip.l"].keyframe_insert("location", frame=4)
    rig.animation_data.action = None
    names = sorted(action.name for action in bpy.data.actions)
    assert _run_mirror("UNIFIED", "LEFT") == {"CANCELLED"}
    assert sorted(action.name for action in bpy.data.actions) == names


def test_mirror_aborts_when_sources_are_missing():
    _build_mirror_rig()
    assert _run_side("UNIFIED", "RIGHT") == {"FINISHED"}
    names = sorted(action.name for action in bpy.data.actions)
    assert _run_mirror("UNIFIED", "LEFT") == {"CANCELLED"}
    assert sorted(action.name for action in bpy.data.actions) == names


def test_mirror_failure_rolls_back_everything():
    rig = _build_mirror_rig()
    assert _run_side("UNIFIED", "LEFT") == {"FINISHED"}
    names = sorted(action.name for action in bpy.data.actions)
    before = (_display_state(rig), _rig_state(rig))
    original = blank._paste_flipped
    calls = {"count": 0}

    def flaky(*args):
        calls["count"] += 1
        if calls["count"] == 6:
            raise RuntimeError("injected failure")
        original(*args)

    blank._paste_flipped = flaky
    try:
        assert _run_mirror("UNIFIED", "LEFT") == {"CANCELLED"}
    finally:
        blank._paste_flipped = original
    assert calls["count"] == 6
    assert sorted(action.name for action in bpy.data.actions) == names
    assert (_display_state(rig), _rig_state(rig)) == before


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
