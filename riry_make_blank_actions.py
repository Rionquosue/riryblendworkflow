"""Create neutral facial Actions for Auto-Rig Pro controller rigs.

The module creates missing Actions only. Each new Action contains neutral
location, rotation, and scale keys for ARP facial controller bones at the
current frame, ready for the artist to pose into a viseme or expression.

Unified Expressions Actions come in two modes:

* Condensed: the original 61 essential shapes.
* Full: the 98 Unified Expressions Base Shapes used by tracking interfaces
  (no Blended Shapes, no shapes marked "unused by all interfaces").

Creation is all-or-nothing. Every new Action is verified after keying, and if
any step fails, every Action created by that run is removed and the rig's
Action, pose, and frame are restored.
"""

import bpy
from bpy.props import EnumProperty

from .riry_facial_shape_sets import ACTION_SETS, EXPECTED_COUNTS, validate_action_sets


UE_MODE_PROPERTY = "riry_ue_blank_action_mode"
UE_MODE_ACTION_SETS = {
    "CONDENSED": "UNIFIED",
    "FULL": "UNIFIED_FULL",
}

_FACE_COLLECTION_MARKERS = ("face", "facial")
_FACE_NAME_MARKERS = (
    "brow",
    "cheek",
    "chin",
    "eye",
    "eyelid",
    "jaw",
    "lip",
    "mouth",
    "nose",
    "nostril",
    "sneer",
    "teeth",
    "tooth",
    "tongue",
)

_POSE_CHANNELS = (
    "location",
    "rotation_quaternion",
    "rotation_euler",
    "rotation_axis_angle",
    "scale",
)
_NEUTRAL_VALUES = {
    "location": (0.0, 0.0, 0.0),
    "rotation_quaternion": (1.0, 0.0, 0.0, 0.0),
    "rotation_euler": (0.0, 0.0, 0.0),
    "rotation_axis_angle": (0.0, 0.0, 1.0, 0.0),
    "scale": (1.0, 1.0, 1.0),
}
_FRAME_TOLERANCE = 1.0e-4
_VALUE_TOLERANCE = 1.0e-5


class RiryActionError(RuntimeError):
    """A validation error that can be corrected in the Blender scene."""


def _active_collection_armatures(context):
    layer_collection = context.view_layer.active_layer_collection
    if layer_collection is None:
        return set()

    armatures = set()
    for obj in layer_collection.collection.all_objects:
        if obj.type != "MESH":
            continue
        for modifier in obj.modifiers:
            target = getattr(modifier, "object", None)
            if modifier.type == "ARMATURE" and target and target.type == "ARMATURE":
                armatures.add(target)
    return armatures


def _resolve_armature(context):
    active = context.view_layer.objects.active
    if active and active.type == "ARMATURE":
        return active

    selected = [obj for obj in context.selected_objects if obj.type == "ARMATURE"]
    if len(selected) == 1:
        return selected[0]
    if len(selected) > 1:
        raise RiryActionError("Select only one armature")

    armatures = _active_collection_armatures(context)
    if len(armatures) == 1:
        return next(iter(armatures))
    if len(armatures) > 1:
        raise RiryActionError("The active collection references multiple armatures")
    raise RiryActionError(
        "Select an Auto-Rig Pro armature or activate a collection whose meshes reference one"
    )


def _in_face_collection(pose_bone):
    collections = getattr(pose_bone.bone, "collections", ())
    for collection in collections:
        normalized = collection.name.casefold().replace("_", "").replace(" ", "")
        if any(marker in normalized for marker in _FACE_COLLECTION_MARKERS):
            return True
    return False


def _looks_like_arp_face_control(pose_bone):
    name = pose_bone.name.casefold()
    if not name.startswith("c_"):
        return False
    controller_name = name[2:]
    return any(marker in controller_name for marker in _FACE_NAME_MARKERS)


def _facial_controllers(armature):
    controllers = [
        pose_bone
        for pose_bone in armature.pose.bones
        if pose_bone.name.casefold().startswith("c_") and _in_face_collection(pose_bone)
    ]
    if not controllers:
        controllers = [
            pose_bone
            for pose_bone in armature.pose.bones
            if _looks_like_arp_face_control(pose_bone)
        ]
    if not controllers:
        raise RiryActionError(
            "No ARP facial controllers were found; expected c_* controls in a Face/Facial "
            "bone collection or controllers with standard facial names"
        )
    return sorted(controllers, key=lambda pose_bone: pose_bone.name.casefold())


def _rotation_path(pose_bone):
    if pose_bone.rotation_mode == "QUATERNION":
        return "rotation_quaternion"
    if pose_bone.rotation_mode == "AXIS_ANGLE":
        return "rotation_axis_angle"
    return "rotation_euler"


def _keyed_paths(pose_bone):
    return ("location", _rotation_path(pose_bone), "scale")


def _snapshot_channels(controllers):
    """Copy raw transform channels so restoring is exact for every rotation mode."""
    return {
        pose_bone.name: {
            channel: tuple(getattr(pose_bone, channel)) for channel in _POSE_CHANNELS
        }
        for pose_bone in controllers
    }


def _restore_channels(armature, snapshot):
    for bone_name, channels in snapshot.items():
        pose_bone = armature.pose.bones.get(bone_name)
        if pose_bone is None:
            continue
        for channel, values in channels.items():
            setattr(pose_bone, channel, values)


def _set_neutral(pose_bone):
    for channel, values in _NEUTRAL_VALUES.items():
        setattr(pose_bone, channel, values)


def _expected_curves(controllers):
    """Map every (data_path, array_index) a blank Action must contain to its value."""
    expected = {}
    for pose_bone in controllers:
        for channel in _keyed_paths(pose_bone):
            data_path = pose_bone.path_from_id(channel)
            for index, value in enumerate(_NEUTRAL_VALUES[channel]):
                expected[(data_path, index)] = value
    return expected


def _action_fcurves(action, slot):
    """Return the F-Curves an Action holds for one slot.

    Blender 4.4+ stores keys in layered Actions; ``Action.fcurves`` is only a
    legacy view and is removed in Blender 5.0.
    """
    layers = getattr(action, "layers", None)
    if layers is not None and slot is not None:
        fcurves = []
        for layer in layers:
            for strip in layer.strips:
                channelbag = strip.channelbag(slot)
                if channelbag is not None:
                    fcurves.extend(channelbag.fcurves)
        return fcurves
    return list(getattr(action, "fcurves", ()))


def _key_neutral_controller(pose_bone, frame):
    for data_path in _keyed_paths(pose_bone):
        if not pose_bone.keyframe_insert(data_path=data_path, frame=frame, group=pose_bone.name):
            raise RiryActionError(
                f'Blender did not key "{pose_bone.name}" {data_path}; check the '
                "Animation keyframing preferences (for example, Only Insert Available)"
            )


def _verify_action(action, slot, expected, frame):
    """Confirm the Action holds exactly one neutral key per expected channel."""
    found = {}
    for fcurve in _action_fcurves(action, slot):
        found[(fcurve.data_path, fcurve.array_index)] = fcurve

    missing = [key for key in expected if key not in found]
    unexpected = [key for key in found if key not in expected]
    wrong = []
    for key, value in expected.items():
        fcurve = found.get(key)
        if fcurve is None:
            continue
        points = fcurve.keyframe_points
        if (
            len(points) != 1
            or abs(points[0].co[0] - frame) > _FRAME_TOLERANCE
            or abs(points[0].co[1] - value) > _VALUE_TOLERANCE
        ):
            wrong.append(key)

    if missing or unexpected or wrong:
        details = []
        for label, keys in (("missing", missing), ("unexpected", unexpected), ("non-neutral", wrong)):
            if keys:
                path, index = keys[0]
                details.append(f"{len(keys)} {label} (first: {path}[{index}])")
        raise RiryActionError(f'Verification failed for "{action.name}": ' + ", ".join(details))


def _restore_action_binding(animation_data, action, slot):
    animation_data.action = action
    if action is not None and slot is not None and hasattr(animation_data, "action_slot"):
        try:
            animation_data.action_slot = slot
        except (RuntimeError, TypeError, ValueError):
            pass


def _local_action_exists(name):
    # The (name, library) key restricts the lookup to local data, so a linked
    # Action with the same name does not hide a missing local one.
    return bpy.data.actions.get((name, None)) is not None


def _create_action_set(context, set_id, progress=None):
    action_names = ACTION_SETS.get(set_id)
    if action_names is None:
        raise RiryActionError(f"Unknown facial Action set: {set_id}")
    problems = validate_action_sets({set_id: action_names}, EXPECTED_COUNTS)
    if problems:
        raise RiryActionError("Action name table is invalid: " + "; ".join(problems))
    return _create_actions(context, action_names, progress)


def _create_actions(context, action_names, progress=None):
    """Create blank Actions for every missing name; all-or-nothing."""
    armature = _resolve_armature(context)
    if armature.library or armature.data.library:
        raise RiryActionError("The selected armature is linked and cannot be edited")
    if armature.mode == "EDIT":
        raise RiryActionError("Leave Edit Mode on the armature before creating Actions")

    existing_animation_data = armature.animation_data
    if existing_animation_data is not None and existing_animation_data.use_tweak_mode:
        raise RiryActionError("Exit NLA tweak mode on the armature before creating Actions")

    controllers = _facial_controllers(armature)
    to_create = [name for name in action_names if not _local_action_exists(name)]
    skipped = [name for name in action_names if name not in to_create]
    if not to_create:
        return armature, controllers, [], skipped

    had_animation_data = existing_animation_data is not None
    animation_data = armature.animation_data_create()
    original_action = animation_data.action
    original_slot = getattr(animation_data, "action_slot", None)
    original_frame = context.scene.frame_current
    original_subframe = context.scene.frame_subframe
    original_channels = _snapshot_channels(controllers)
    expected = _expected_curves(controllers)
    created_actions = []
    succeeded = False

    try:
        for pose_bone in controllers:
            _set_neutral(pose_bone)

        for action_name in to_create:
            action = bpy.data.actions.new(action_name)
            created_actions.append(action)
            if action.name != action_name:
                raise RiryActionError(
                    f'Blender named the new Action "{action.name}" instead of "{action_name}"'
                )
            action.use_fake_user = True
            animation_data.action = action
            for pose_bone in controllers:
                _key_neutral_controller(pose_bone, original_frame)
            _verify_action(
                action,
                getattr(animation_data, "action_slot", None),
                expected,
                original_frame,
            )
            if progress is not None:
                progress(len(created_actions))
        succeeded = True
    finally:
        created_names = [action.name for action in created_actions]

        def rollback():
            for action in reversed(created_actions):
                bpy.data.actions.remove(action)

        def drop_new_animation_data():
            if (
                not had_animation_data
                and animation_data.action is None
                and not animation_data.nla_tracks
            ):
                armature.animation_data_clear()

        # Each step runs even if an earlier one fails, so a restore problem can
        # never leave a half-created set behind or hide the original error.
        steps = [lambda: _restore_action_binding(animation_data, original_action, original_slot)]
        if not succeeded:
            steps.append(rollback)
        steps += [
            drop_new_animation_data,
            lambda: context.scene.frame_set(original_frame, subframe=original_subframe),
            lambda: _restore_channels(armature, original_channels),
            context.view_layer.update,
        ]
        cleanup_errors = _run_cleanup(steps)
        if cleanup_errors:
            print("Riry Tools - blank Action cleanup problems:")
            for error in cleanup_errors:
                print("  " + error)
            if succeeded:
                raise RiryActionError(
                    f"Created {len(created_names)} Actions, but the rig state could not be "
                    "fully restored; see the System Console"
                )

    return armature, controllers, created_names, skipped


def _run_cleanup(steps):
    errors = []
    for step in steps:
        try:
            step()
        except Exception as error:  # Keep running the remaining restore steps.
            errors.append(f"{type(error).__name__}: {error}")
    return errors


class RIRY_OT_make_blank_actions(bpy.types.Operator):
    bl_idname = "riry.make_blank_actions"
    bl_label = "Create Blank Facial Actions"
    bl_description = "Create neutral Actions keyed only on Auto-Rig Pro facial controllers"
    bl_options = {"REGISTER", "UNDO"}

    action_set: EnumProperty(
        name="Action set",
        items=(
            (
                "VISEME",
                "VRChat visemes",
                f"Create the {EXPECTED_COUNTS['VISEME']} VRChat viseme Actions",
            ),
            (
                "ARKIT",
                "ARKit",
                f"Create the {EXPECTED_COUNTS['ARKIT']} ARKit facial Actions",
            ),
            (
                "UNIFIED",
                "Unified Expressions (condensed)",
                f"Create the {EXPECTED_COUNTS['UNIFIED']} essential UE Actions",
            ),
            (
                "UNIFIED_FULL",
                "Unified Expressions (full)",
                f"Create all {EXPECTED_COUNTS['UNIFIED_FULL']} UE Base Shape Actions",
            ),
        ),
        options={"HIDDEN"},
    )

    def execute(self, context):
        window_manager = context.window_manager
        window_manager.progress_begin(0, max(1, len(ACTION_SETS.get(self.action_set, ()))))
        try:
            armature, controllers, created, skipped = _create_action_set(
                context, self.action_set, progress=window_manager.progress_update
            )
        except RiryActionError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        except Exception as error:
            self.report({"ERROR"}, f"Could not create blank Actions: {error}")
            return {"CANCELLED"}
        finally:
            window_manager.progress_end()

        self.report(
            {"INFO"},
            f'Created {len(created)} Actions for "{armature.name}" using '
            f"{len(controllers)} facial controllers; skipped {len(skipped)} existing",
        )
        return {"FINISHED"}


class RIRY_PT_make_blank_actions(bpy.types.Panel):
    bl_label = "Make blank actions"
    bl_idname = "RIRY_PT_make_blank_actions"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.label(text="Keys neutral ARP face controls at this frame", icon="ACTION")

        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text="Create vis blank actions",
        )
        operator.action_set = "VISEME"

        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text="Create ARKit blank actions",
        )
        operator.action_set = "ARKIT"

        box = layout.box()
        box.row().prop(context.scene, UE_MODE_PROPERTY, expand=True)
        set_id = UE_MODE_ACTION_SETS[getattr(context.scene, UE_MODE_PROPERTY)]
        operator = box.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text=f"Create UE blank actions ({EXPECTED_COUNTS[set_id]})",
        )
        operator.action_set = set_id


CLASSES = (
    RIRY_OT_make_blank_actions,
    RIRY_PT_make_blank_actions,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    setattr(
        bpy.types.Scene,
        UE_MODE_PROPERTY,
        EnumProperty(
            name="UE mode",
            description="Which Unified Expressions shape list to create blank Actions for",
            items=(
                (
                    "CONDENSED",
                    "Condensed",
                    f"The {EXPECTED_COUNTS['UNIFIED']} essential Unified Expressions shapes",
                ),
                (
                    "FULL",
                    "Full",
                    f"All {EXPECTED_COUNTS['UNIFIED_FULL']} Unified Expressions Base Shapes",
                ),
            ),
            default="CONDENSED",
        ),
    )


def unregister():
    if hasattr(bpy.types.Scene, UE_MODE_PROPERTY):
        delattr(bpy.types.Scene, UE_MODE_PROPERTY)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
