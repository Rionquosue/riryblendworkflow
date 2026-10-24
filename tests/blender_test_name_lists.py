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


def _run(op, **kwargs):
    try:
        return op(**kwargs)
    except RuntimeError:
        return {"CANCELLED"}


def test_actions_from_text_file_with_prefix():
    rig, _face = _build_scene()
    _select(rig, active=rig)
    path = _write_list("Smile, Frown\nBlink\n\n# note\nSmile\n")
    result = _run(bpy.ops.riry.import_name_list, filepath=path, target="ACTIONS", prefix="FT_")
    assert result == {"FINISHED"}
    assert sorted(a.name for a in bpy.data.actions) == ["FT_Blink", "FT_Frown", "FT_Smile"]
    assert all(a.use_fake_user for a in bpy.data.actions)
    # Re-running skips everything.
    assert _run(bpy.ops.riry.import_name_list, filepath=path, target="ACTIONS", prefix="FT_") == {"FINISHED"}
    assert len(bpy.data.actions) == 3


def test_shape_keys_from_text_file():
    rig, face = _build_scene()
    _select(face, active=face)
    path = _write_list("A,B\nC")
    assert _run(bpy.ops.riry.import_name_list, filepath=path, target="SHAPE_KEYS") == {"FINISHED"}
    assert [k.name for k in face.data.shape_keys.key_blocks] == ["Basis", "A", "B", "C"]
    assert _run(bpy.ops.riry.import_name_list, filepath=path, target="SHAPE_KEYS") == {"FINISHED"}
    assert len(face.data.shape_keys.key_blocks) == 4


def test_shape_keys_need_a_selected_mesh():
    rig, _face = _build_scene()
    _select(rig, active=rig)
    path = _write_list("A")
    assert _run(bpy.ops.riry.import_name_list, filepath=path, target="SHAPE_KEYS") == {"CANCELLED"}


def test_shape_key_failure_rolls_back():
    rig, face = _build_scene()
    _select(face, active=face)
    real_create = name_lists._create_shape_keys

    def failing(meshes, names):
        return real_create(meshes, names + ["x" * 70])  # Blender truncates this name.

    name_lists._create_shape_keys = failing
    try:
        result = _run(bpy.ops.riry.import_name_list, filepath=_write_list("A,B"), target="SHAPE_KEYS")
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
    report = bpy.data.texts[name_lists.REPORT_TEXT_NAME].as_string()

    assert "  Face / StillFlat" in report and "Sculpted" not in report
    assert "Actions still neutral (13):" in report
    assert "VIS_vrc_v_aa" not in report
    assert "Missing from VISEME (1):\n  VIS_vrc_v_oh" in report
    # The check never deletes anything.
    assert "StillFlat" in face.data.shape_keys.key_blocks
    assert len([a for a in bpy.data.actions if a.name.startswith("VIS_")]) == 14


def test_check_with_nothing_unfinished():
    _rig, face = _build_scene()
    _select(face, active=face)
    bpy.context.scene.riry_check_reference_set = "NONE"
    assert bpy.ops.riry.check_unpopulated() == {"FINISHED"}
    assert "Shape keys with no displacement (0):" in bpy.data.texts[name_lists.REPORT_TEXT_NAME].as_string()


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
