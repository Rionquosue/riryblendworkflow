"""Headless Blender tests for text-file name lists and the unpopulated check.

Run from the repository root:

    blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_name_lists.py
"""

import importlib.util
import pathlib
import sys
import tempfile
import traceback

import bpy


ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = "riry_blend_workflow"

spec = importlib.util.spec_from_file_location(
    PACKAGE, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
addon = importlib.util.module_from_spec(spec)
sys.modules[PACKAGE] = addon
spec.loader.exec_module(addon)
name_lists = sys.modules[PACKAGE + ".riry_name_lists"]


def _reset():
    for collection in (bpy.data.actions, bpy.data.objects, bpy.data.armatures, bpy.data.meshes, bpy.data.texts):
        for item in list(collection):
            collection.remove(item)


def _build_scene():
    _reset()
    scene = bpy.context.scene
    data = bpy.data.armatures.new("RigData")
    rig = bpy.data.objects.new("Rig", data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for index, name in enumerate(("c_jawbone.x", "c_lips_top.x")):
        bone = data.edit_bones.new(name)
        bone.head = (index, 0.0, 0.0)
        bone.tail = (index, 0.0, 1.0)
    bpy.ops.object.mode_set(mode="OBJECT")

    mesh = bpy.data.meshes.new("FaceData")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    face = bpy.data.objects.new("Face", mesh)
    scene.collection.objects.link(face)
    return rig, face


def _select(*objects, active):
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = active


def _write_list(text):
    handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8-sig")
    handle.write(text)
    handle.close()
    return handle.name


def _import(path, target, prefix=""):
    scene = bpy.context.scene
    scene.riry_name_list_path = path
    scene.riry_name_list_prefix = prefix
    return _run(bpy.ops.riry.import_name_list, target=target)


def _run(op, **kwargs):
    try:
        return op(**kwargs)
    except RuntimeError:
        return {"CANCELLED"}


def test_actions_from_text_file_with_prefix():
    rig, _face = _build_scene()
    _select(rig, active=rig)
    path = _write_list("Smile, Frown\nBlink\n\n# note\nSmile\n")
    result = _import(path, "ACTIONS", "FT_")
    assert result == {"FINISHED"}
    assert sorted(a.name for a in bpy.data.actions) == ["FT_Blink", "FT_Frown", "FT_Smile"]
    assert all(a.use_fake_user for a in bpy.data.actions)
    # Re-running skips everything.
    assert _import(path, "ACTIONS", "FT_") == {"FINISHED"}
    assert len(bpy.data.actions) == 3


def test_shape_keys_from_text_file():
    rig, face = _build_scene()
    _select(face, active=face)
    path = _write_list("A,B\nC")
    assert _import(path, "SHAPE_KEYS") == {"FINISHED"}
    assert [k.name for k in face.data.shape_keys.key_blocks] == ["Basis", "A", "B", "C"]
    assert _import(path, "SHAPE_KEYS") == {"FINISHED"}
    assert len(face.data.shape_keys.key_blocks) == 4


def test_shape_keys_need_a_selected_mesh():
    rig, _face = _build_scene()
    _select(rig, active=rig)
    path = _write_list("A")
    assert _import(path, "SHAPE_KEYS") == {"CANCELLED"}


def test_shape_key_failure_rolls_back():
    rig, face = _build_scene()
    _select(face, active=face)
    real_create = name_lists._create_shape_keys

    def failing(meshes, names):
        return real_create(meshes, names + ["x" * 70])  # Blender truncates this name.

    name_lists._create_shape_keys = failing
    try:
        result = _import(_write_list("A,B"), "SHAPE_KEYS")
    finally:
        name_lists._create_shape_keys = real_create
    assert result == {"CANCELLED"}
    assert face.data.shape_keys is None, [k.name for k in face.data.shape_keys.key_blocks]


def test_check_reports_exactly_what_is_unfinished():
    rig, face = _build_scene()
    _select(rig, active=rig)
    assert bpy.ops.riry.make_blank_actions(action_set="VISEME") == {"FINISHED"}
    # Pose one viseme: move a key away from neutral.
    posed = bpy.data.actions["VIS_vrc_v_aa"]
    for fcurve in name_lists._all_fcurves(posed):
        if fcurve.data_path.endswith(".location") and fcurve.array_index == 1:
            fcurve.keyframe_points[0].co[1] = 0.02
    # Remove one viseme so it shows as missing.
    bpy.data.actions.remove(bpy.data.actions["VIS_vrc_v_oh"])

    _select(face, active=face)
    face.shape_key_add(name="Basis", from_mix=False)
    sculpted = face.shape_key_add(name="Sculpted", from_mix=False)
    sculpted.data[0].co = (0.0, 0.0, 0.5)
    face.shape_key_add(name="StillFlat", from_mix=False)

    scene = bpy.context.scene
    scene.riry_check_action_scope = "PREFIXED"
    scene.riry_check_reference_set = "VISEME"
    assert bpy.ops.riry.check_unpopulated() == {"FINISHED"}
    items = [(i.kind, i.owner, i.name) for i in scene.riry_unpopulated_items]

    assert ("SHAPE_KEY", "Face", "StillFlat") in items
    assert not any(name == "Sculpted" for _kind, _owner, name in items)
    neutral = [name for kind, _owner, name in items if kind == "ACTION"]
    assert len(neutral) == 13 and "VIS_vrc_v_aa" not in neutral
    assert [name for kind, _owner, name in items if kind == "MISSING"] == ["VIS_vrc_v_oh"]
    assert scene.riry_unpopulated_summary == "1 empty shape keys, 13 neutral Actions, 1 missing"
    # The check never deletes anything.
    assert "StillFlat" in face.data.shape_keys.key_blocks
    assert len([a for a in bpy.data.actions if a.name.startswith("VIS_")]) == 14


def test_check_with_nothing_unfinished():
    _rig, face = _build_scene()
    _select(face, active=face)
    bpy.context.scene.riry_check_reference_set = "NONE"
    assert bpy.ops.riry.check_unpopulated() == {"FINISHED"}
    scene = bpy.context.scene
    assert len(scene.riry_unpopulated_items) == 0
    assert scene.riry_unpopulated_summary == "0 empty shape keys, 0 neutral Actions"


def test_import_needs_a_file_path():
    _build_scene()
    bpy.context.scene.riry_name_list_path = ""
    assert not bpy.ops.riry.import_name_list.poll()


class _FakeLayout:
    def __init__(self, calls):
        self.calls = calls

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name in ("box", "row", "column"):
                return self
            if name == "operator":
                return type("Button", (), {})()
            return None
        return record


def test_panel_lives_in_riry_tools_sidebar():
    panel_cls = name_lists.RIRY_PT_name_lists
    assert panel_cls.bl_space_type == "VIEW_3D" and panel_cls.bl_region_type == "UI"
    assert panel_cls.bl_category == "Riry Tools" and panel_cls.bl_parent_id == "RIRY_PT_workflow"
    _rig, face = _build_scene()
    _select(face, active=face)
    face.shape_key_add(name="Basis", from_mix=False)
    face.shape_key_add(name="Flat", from_mix=False)
    assert bpy.ops.riry.check_unpopulated() == {"FINISHED"}
    calls = []
    panel = type("Panel", (), {"layout": _FakeLayout(calls)})()
    panel_cls.draw(panel, bpy.context)
    props = [args[1] for name, args, _kw in calls if name == "prop"]
    assert {"riry_name_list_path", "riry_name_list_prefix", "riry_check_action_scope", "riry_check_reference_set"} <= set(props)
    assert any(name == "template_list" for name, _args, _kw in calls)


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
