"""Build blank Actions or shape keys from a text file, and list unfinished work.

* Import: reads comma- or newline-delimited names and creates blank Actions
  (same neutral, verified, all-or-nothing creator as the preset buttons) or
  empty shape keys on the selected meshes.
* Check: reports shape keys with no displacement, Actions whose keys are all
  still neutral, and optionally names from a preset set that do not exist yet.
  Nothing is deleted; the full report is written to a Text datablock.
"""

import re

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import blendshapes, riry_make_blank_actions as blank
from .riry_facial_shape_sets import ACTION_SETS, parse_name_list


REPORT_TEXT_NAME = "Riry_Unpopulated_Report"
POPUP_LINE_LIMIT = 30
_VALUE_TOLERANCE = 1.0e-5
_TRANSFORM_PATH = re.compile(
    r'^pose\.bones\[".*"\]\.(location|rotation_quaternion|rotation_euler|rotation_axis_angle|scale)$'
)


class RiryNameListError(RuntimeError):
    """A validation error that can be corrected in the Blender scene."""


# -----------------------------------------------------------------------------
# Shape keys
# -----------------------------------------------------------------------------

def _selected_meshes(context):
    meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
    if not meshes:
        raise RiryNameListError("Select at least one mesh")
    return sorted(meshes, key=lambda obj: obj.name.casefold())


def _check_meshes(context):
    """Selected meshes, or every mesh in the active collection."""
    meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
    if not meshes:
        layer_collection = context.view_layer.active_layer_collection
        if layer_collection is not None:
            meshes = [obj for obj in layer_collection.collection.all_objects if obj.type == "MESH"]
    return sorted(meshes, key=lambda obj: obj.name.casefold())


def _create_shape_keys(meshes, names):
    """Add empty shape keys for missing names on every mesh; all-or-nothing."""
    for mesh_obj in meshes:
        if mesh_obj.library or mesh_obj.data.library:
            raise RiryNameListError(f'"{mesh_obj.name}" is linked and cannot be edited')
        if mesh_obj.mode != "OBJECT":
            raise RiryNameListError(f'Switch "{mesh_obj.name}" to Object Mode first')

    created = []  # (mesh, key name) pairs, for rollback
    added_basis = []
    skipped = 0
    try:
        for mesh_obj in meshes:
            if mesh_obj.data.shape_keys is None:
                mesh_obj.shape_key_add(name="Basis", from_mix=False)
                added_basis.append(mesh_obj)
            key_blocks = mesh_obj.data.shape_keys.key_blocks
            for name in names:
                if name in key_blocks:
                    skipped += 1
                    continue
                key = mesh_obj.shape_key_add(name=name, from_mix=False)
                created.append((mesh_obj, key.name))
                if key.name != name:
                    raise RiryNameListError(
                        f'Blender named the new shape key "{key.name}" instead of "{name}"'
                    )
                key.value = 0.0
    except Exception:
        for mesh_obj, key_name in reversed(created):
            key = mesh_obj.data.shape_keys.key_blocks.get(key_name)
            if key is not None:
                mesh_obj.shape_key_remove(key)
        for mesh_obj in added_basis:
            if mesh_obj.data.shape_keys and len(mesh_obj.data.shape_keys.key_blocks) == 1:
                mesh_obj.shape_key_clear()
        raise
    return len(created), skipped


def _unpopulated_shape_keys(meshes):
    """Return {mesh name: [shape key names with no displacement]}."""
    result = {}
    for mesh_obj in meshes:
        shape_keys = mesh_obj.data.shape_keys
        if shape_keys is None:
            continue
        reference = shape_keys.reference_key
        empty = []
        for key in shape_keys.key_blocks:
            if key == reference or key.relative_key == key:
                continue
            modified, _key_coordinates, _relative_coordinates = (
                blendshapes._modified_vertex_indices(key)
            )
            if not modified:
                empty.append(key.name)
        if empty:
            result[mesh_obj.name] = empty
    return result


# -----------------------------------------------------------------------------
# Actions
# -----------------------------------------------------------------------------

def _all_fcurves(action):
    """Every F-Curve in an Action, across all layers, strips, and slots."""
    layers = getattr(action, "layers", None)
    if layers:
        fcurves = []
        for layer in layers:
            for strip in layer.strips:
                for channelbag in getattr(strip, "channelbags", ()):
                    fcurves.extend(channelbag.fcurves)
        return fcurves
    return list(getattr(action, "fcurves", ()))


def _action_is_unpopulated(action):
    """True when every key is a neutral bone transform (or there are no keys)."""
    for fcurve in _all_fcurves(action):
        match = _TRANSFORM_PATH.match(fcurve.data_path)
        if match is None:
            # Custom properties, shape key values, etc.: treat as real work.
            if len(fcurve.keyframe_points):
                return False
            continue
        neutral = blank._NEUTRAL_VALUES[match.group(1)]
        if fcurve.array_index >= len(neutral):
            return False
        for point in fcurve.keyframe_points:
            if abs(point.co[1] - neutral[fcurve.array_index]) > _VALUE_TOLERANCE:
                return False
    return True


def _check_actions(scope):
    if scope == "PREFIXED":
        candidates = [a for a in bpy.data.actions if a.name.startswith(blendshapes.ACTION_PREFIXES)]
    else:
        candidates = list(bpy.data.actions)
    return sorted(
        (a.name for a in candidates if _action_is_unpopulated(a)), key=str.casefold
    )


def _missing_from_set(set_id):
    if set_id == "NONE":
        return []
    return [name for name in ACTION_SETS[set_id] if bpy.data.actions.get((name, None)) is None]


def _write_report(lines):
    text = bpy.data.texts.get(REPORT_TEXT_NAME) or bpy.data.texts.new(REPORT_TEXT_NAME)
    text.clear()
    text.write("\n".join(lines) + "\n")
    return text


# -----------------------------------------------------------------------------
# Operators / UI
# -----------------------------------------------------------------------------

class RIRY_OT_import_name_list(bpy.types.Operator, ImportHelper):
    bl_idname = "riry.import_name_list"
    bl_label = "Create From Text File"
    bl_description = (
        "Read comma- or newline-delimited names from a text file and create blank "
        "Actions or empty shape keys for any that do not exist yet"
    )
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".txt"
    filter_glob: StringProperty(default="*.txt;*.csv", options={"HIDDEN"})

    target: EnumProperty(
        name="Create",
        items=(
            ("ACTIONS", "Blank Actions", "Neutral Actions keyed on the ARP facial controllers"),
            ("SHAPE_KEYS", "Shape Keys", "Empty shape keys on the selected meshes"),
        ),
        default="ACTIONS",
    )
    prefix: StringProperty(
        name="Prefix",
        description=(
            "Text added before every name, e.g. FT_, VIS_, ARK_ or UE_ so Generate "
            "Blendshapes picks the Actions up"
        ),
        default="",
    )

    def execute(self, context):
        try:
            with open(self.filepath, "r", encoding="utf-8-sig") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError) as error:
            self.report({"ERROR"}, f"Could not read the name list: {error}")
            return {"CANCELLED"}

        names, problems = parse_name_list(text)
        names = [self.prefix + name for name in names]
        if not names:
            self.report({"ERROR"}, "The file contains no names")
            return {"CANCELLED"}
        for problem in problems:
            print("Riry Tools - name list: " + problem)

        try:
            if self.target == "ACTIONS":
                window_manager = context.window_manager
                window_manager.progress_begin(0, len(names))
                try:
                    armature, controllers, created, skipped = blank._create_actions(
                        context, names, progress=window_manager.progress_update
                    )
                finally:
                    window_manager.progress_end()
                summary = (
                    f'Created {len(created)} Actions for "{armature.name}"; '
                    f"skipped {len(skipped)} existing"
                )
            else:
                meshes = _selected_meshes(context)
                created, skipped = _create_shape_keys(meshes, names)
                summary = (
                    f"Created {created} shape keys on {len(meshes)} mesh(es); "
                    f"skipped {skipped} existing"
                )
        except (blank.RiryActionError, RiryNameListError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        except Exception as error:
            self.report({"ERROR"}, f"Could not create from the name list: {error}")
            return {"CANCELLED"}

        if problems:
            self.report({"WARNING"}, summary + f"; {len(problems)} entries ignored, see the System Console")
        else:
            self.report({"INFO"}, summary)
        return {"FINISHED"}


class RIRY_OT_check_unpopulated(bpy.types.Operator):
    bl_idname = "riry.check_unpopulated"
    bl_label = "Check for Unpopulated Shapes/Actions"
    bl_description = (
        "List shape keys with no displacement and Actions that are still neutral, "
        "without changing anything. The full list is written to the "
        f'"{REPORT_TEXT_NAME}" text'
    )
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        meshes = _check_meshes(context)
        empty_keys = _unpopulated_shape_keys(meshes)
        neutral_actions = _check_actions(scene.riry_check_action_scope)
        missing = _missing_from_set(scene.riry_check_reference_set)

        key_count = sum(len(names) for names in empty_keys.values())
        lines = [
            "Riry Tools - unpopulated shapes/actions",
            f"Meshes checked: {', '.join(m.name for m in meshes) or 'none'}",
            "",
            f"Shape keys with no displacement ({key_count}):",
        ]
        for mesh_name, names in empty_keys.items():
            lines += [f"  {mesh_name} / {name}" for name in names]
        lines += ["", f"Actions still neutral ({len(neutral_actions)}):"]
        lines += [f"  {name}" for name in neutral_actions]
        if scene.riry_check_reference_set != "NONE":
            lines += ["", f"Missing from {scene.riry_check_reference_set} ({len(missing)}):"]
            lines += [f"  {name}" for name in missing]
        _write_report(lines)

        summary = (
            f"{key_count} empty shape keys, {len(neutral_actions)} neutral Actions"
            + (f", {len(missing)} missing" if scene.riry_check_reference_set != "NONE" else "")
        )
        if key_count or neutral_actions or missing:
            def draw(popup, _context):
                shown = [line for line in lines[3:] if line]
                for line in shown[:POPUP_LINE_LIMIT]:
                    popup.layout.label(text=line)
                if len(shown) > POPUP_LINE_LIMIT:
                    popup.layout.label(
                        text=f'... {len(shown) - POPUP_LINE_LIMIT} more in the "{REPORT_TEXT_NAME}" text'
                    )

            # Popups need a drawable UI; background Blender crashes on them.
            if context.window is not None and not bpy.app.background:
                context.window_manager.popup_menu(draw, title=summary, icon="INFO")
            self.report({"WARNING"}, summary)
        else:
            self.report({"INFO"}, "Nothing unpopulated: " + summary)
        return {"FINISHED"}


class RIRY_PT_name_lists(bpy.types.Panel):
    bl_label = "Name lists and checks"
    bl_idname = "RIRY_PT_name_lists"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        column = layout.column(align=True)
        operator = column.operator(
            RIRY_OT_import_name_list.bl_idname, text="Actions from text file", icon="ACTION"
        )
        operator.target = "ACTIONS"
        operator = column.operator(
            RIRY_OT_import_name_list.bl_idname, text="Shape keys from text file", icon="SHAPEKEY_DATA"
        )
        operator.target = "SHAPE_KEYS"

        box = layout.box()
        box.prop(scene, "riry_check_action_scope", text="Actions")
        box.prop(scene, "riry_check_reference_set", text="Expect")
        box.operator(RIRY_OT_check_unpopulated.bl_idname, text="Check for unpopulated", icon="VIEWZOOM")


CLASSES = (
    RIRY_OT_import_name_list,
    RIRY_OT_check_unpopulated,
    RIRY_PT_name_lists,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.riry_check_action_scope = EnumProperty(
        name="Action scope",
        items=(
            ("PREFIXED", "FT_/VIS_/ARK_/UE_", "Only Actions with a blendshape prefix"),
            ("ALL", "All Actions", "Every Action in the file"),
        ),
        default="PREFIXED",
    )
    bpy.types.Scene.riry_check_reference_set = EnumProperty(
        name="Expected set",
        description="Also list names from this set that have no Action yet",
        items=(
            ("NONE", "None", "Do not check for missing Actions"),
            ("VISEME", "VRChat visemes", ""),
            ("ARKIT", "ARKit", ""),
            ("UNIFIED", "UE condensed", ""),
            ("UNIFIED_FULL", "UE full", ""),
        ),
        default="NONE",
    )


def unregister():
    for name in ("riry_check_reference_set", "riry_check_action_scope"):
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
