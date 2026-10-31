"""Create neutral facial Actions for Auto-Rig Pro controller rigs.

The module creates missing Actions only. Each new Action contains neutral
location, rotation, and scale keys for ARP facial controller bones at the
current frame, ready for the artist to pose into a viseme or expression.

Unified Expressions Actions come in two modes:

* Condensed: the original 61 essential shapes.
* Full: the 98 Unified Expressions Base Shapes used by tracking interfaces
  (no Blended Shapes, no shapes marked "unused by all interfaces").

Sided Unified Expressions shapes (names ending in Left/Right) can also be
created one side at a time, and finished Actions on one side can be mirrored
to the other with Blender's own Copy Pose / Paste X-Flipped Pose. Mirroring
aborts before changing anything if a face control or keyed bone has no
left/right partner (Blender's name flipping: .l/.r, _L/_R, Left/Right...).

Creation is all-or-nothing. Every new Action is verified after keying, and if
any step fails, every Action created by that run is removed and the rig's
Action, pose, and frame are restored.
"""

import re

import bpy
from bpy.props import EnumProperty

from .riry_facial_shape_sets import (
    ACTION_SETS,
    EXPECTED_COUNTS,
    SIDED_SETS,
    mirror_pairs,
    other_side,
    side_names,
    validate_action_sets,
)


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
_TRANSFORM_PATH = re.compile(
    r'^pose\.bones\["((?:[^"\\]|\\.)*)"\]\.'
    r"(location|rotation_quaternion|rotation_euler|rotation_axis_angle|scale)$"
)
_SIDE_LABELS = {"LEFT": "Left", "RIGHT": "Right"}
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


def _validated_set(set_id):
    action_names = ACTION_SETS.get(set_id)
    if action_names is None:
        raise RiryActionError(f"Unknown facial Action set: {set_id}")
    problems = validate_action_sets({set_id: action_names}, EXPECTED_COUNTS)
    if problems:
        raise RiryActionError("Action name table is invalid: " + "; ".join(problems))
    return action_names


def _create_action_set(context, set_id, progress=None, side="ALL"):
    action_names = _validated_set(set_id)
    if side != "ALL":
        if set_id not in SIDED_SETS:
            raise RiryActionError(f"{set_id} Actions cannot be generated one side at a time")
        action_names = side_names(action_names, side)
    return _create_actions(context, action_names, progress)


def _checked_armature(context):
    armature = _resolve_armature(context)
    if armature.library or armature.data.library:
        raise RiryActionError("The selected armature is linked and cannot be edited")
    if armature.mode == "EDIT":
        raise RiryActionError("Leave Edit Mode on the armature before creating Actions")
    animation_data = armature.animation_data
    if animation_data is not None and animation_data.use_tweak_mode:
        raise RiryActionError("Exit NLA tweak mode on the armature before creating Actions")
    return armature


def _create_actions(context, action_names, progress=None):
    """Create blank Actions for every missing name; all-or-nothing."""
    armature = _checked_armature(context)
    existing_animation_data = armature.animation_data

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


# -----------------------------------------------------------------------------
# Mirroring one side's Actions onto the other side
# -----------------------------------------------------------------------------

def _name_list(names, limit=3):
    shown = ", ".join(f'"{name}"' for name in names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _source_curves(action, armature):
    """Return ``[(bone, channel, index, fcurve)]`` for a source Action.

    Anything that cannot be mirrored as a pose (more than one slot, curves for
    other properties, bones the armature does not have) aborts the run.
    """
    if getattr(action, "layers", None) is not None and len(action.slots):
        per_slot = [(slot, _action_fcurves(action, slot)) for slot in action.slots]
        per_slot = [(slot, curves) for slot, curves in per_slot if curves]
        if len(per_slot) > 1:
            raise RiryActionError(
                f'"{action.name}" has keys in {len(per_slot)} slots; mirroring needs exactly one'
            )
        fcurves = per_slot[0][1] if per_slot else []
    else:
        fcurves = list(getattr(action, "fcurves", ()))
    if not fcurves:
        raise RiryActionError(f'"{action.name}" has no keys to mirror')

    curves = []
    for fcurve in fcurves:
        match = _TRANSFORM_PATH.match(fcurve.data_path)
        if match is None:
            raise RiryActionError(
                f'"{action.name}" keys {fcurve.data_path}, which is not a bone transform '
                "and cannot be mirrored as a pose"
            )
        bone_name = bpy.utils.unescape_identifier(match.group(1))
        if armature.pose.bones.get(bone_name) is None:
            raise RiryActionError(
                f'"{action.name}" keys bone "{bone_name}", which "{armature.name}" does not have'
            )
        curves.append((bone_name, match.group(2), fcurve.array_index, fcurve))
    return curves


def _key_frames(curves):
    frames = []
    for _bone, _channel, _index, fcurve in curves:
        for point in fcurve.keyframe_points:
            if not any(abs(point.co[0] - frame) <= _FRAME_TOLERANCE for frame in frames):
                frames.append(point.co[0])
    return sorted(frames)


def _select_owner(pose_bone):
    # Blender 5.0 moved bone selection from Bone to PoseBone.
    return pose_bone if "select" in pose_bone.bl_rna.properties else pose_bone.bone


def _hide_owners(pose_bone):
    owners = [pose_bone.bone]
    if "hide" in pose_bone.bl_rna.properties:
        owners.append(pose_bone)
    return owners


def _snapshot_display(armature):
    """Record bone selection/visibility and bone collection visibility."""
    collections = getattr(armature.data, "collections_all", ())
    return {
        "select": {pb.name: _select_owner(pb).select for pb in armature.pose.bones},
        "hide": {
            pb.name: [owner.hide for owner in _hide_owners(pb)] for pb in armature.pose.bones
        },
        "collections": {
            collection.name: (collection.is_visible, getattr(collection, "is_solo", False))
            for collection in collections
        },
    }


def _restore_display(armature, snapshot):
    collections = getattr(armature.data, "collections_all", {})
    for name, (visible, solo) in snapshot["collections"].items():
        collection = collections.get(name)
        if collection is None:
            continue
        collection.is_visible = visible
        if hasattr(collection, "is_solo"):
            collection.is_solo = solo
    for name, hidden in snapshot["hide"].items():
        pose_bone = armature.pose.bones.get(name)
        if pose_bone is not None:
            for owner, value in zip(_hide_owners(pose_bone), hidden):
                owner.hide = value
    for name, selected in snapshot["select"].items():
        pose_bone = armature.pose.bones.get(name)
        if pose_bone is not None:
            _select_owner(pose_bone).select = selected


def _show_and_select_only(armature, bone_names):
    """Make exactly ``bone_names`` visible and selected so Copy Pose sees them."""
    for collection in getattr(armature.data, "collections_all", ()):
        if getattr(collection, "is_solo", False):
            collection.is_solo = False
        collection.is_visible = True
    for pose_bone in armature.pose.bones:
        wanted = pose_bone.name in bone_names
        if wanted:
            for owner in _hide_owners(pose_bone):
                owner.hide = False
        _select_owner(pose_bone).select = wanted


def _paste_flipped(context, armature, bone_names):
    """Mirror the current pose of ``bone_names`` with Blender's own pose tools."""
    _show_and_select_only(armature, bone_names)
    selected = {pose_bone.name for pose_bone in (context.selected_pose_bones or ())}
    if selected != bone_names:
        missing = sorted(bone_names - selected)
        raise RiryActionError(
            f"Blender would not select {_name_list(missing)} for Copy Pose; "
            "check that the bones are not locked or hidden by a driver"
        )
    if bpy.ops.pose.copy() != {"FINISHED"}:
        raise RiryActionError("Blender's Copy Pose did not finish")
    if bpy.ops.pose.paste(flipped=True, selected_mask=False) != {"FINISHED"}:
        raise RiryActionError("Blender's Paste X-Flipped Pose did not finish")


def _verify_mirrored(action, slot, expected, frames):
    """``expected`` maps (data_path, index) to one value per frame."""
    found = {(fc.data_path, fc.array_index): fc for fc in _action_fcurves(action, slot)}
    missing = [key for key in expected if key not in found]
    unexpected = [key for key in found if key not in expected]
    wrong = []
    for key, values in expected.items():
        fcurve = found.get(key)
        if fcurve is None:
            continue
        points = fcurve.keyframe_points
        if len(points) != len(frames) or any(
            abs(point.co[0] - frame) > _FRAME_TOLERANCE or abs(point.co[1] - value) > _VALUE_TOLERANCE
            for point, frame, value in zip(points, frames, values)
        ):
            wrong.append(key)
    if missing or unexpected or wrong:
        details = []
        for label, keys in (("missing", missing), ("unexpected", unexpected), ("wrong", wrong)):
            if keys:
                path, index = keys[0]
                details.append(f"{len(keys)} {label} (first: {path}[{index}])")
        raise RiryActionError(f'Verification failed for "{action.name}": ' + ", ".join(details))


def _mirror_action_set(context, set_id, source_side, progress=None):
    """Create the other side's Actions by X-flipping ``source_side`` Actions.

    Everything is checked before anything is created: every source Action must
    exist, and every face control and keyed bone must have a left/right
    partner. Existing target Actions are skipped, never overwritten. Any
    failure removes every Action the run created and restores the rig.
    """
    if set_id not in SIDED_SETS:
        raise RiryActionError(f"{set_id} Actions cannot be mirrored")
    side, target_side = _SIDE_LABELS[source_side], _SIDE_LABELS[other_side(source_side)]
    pairs = mirror_pairs(_validated_set(set_id), source_side)

    missing = [source for source, _target in pairs if not _local_action_exists(source)]
    if missing:
        raise RiryActionError(
            f"{len(missing)} {side} Action{'s do' if len(missing) > 1 else ' does'} not exist "
            f"yet ({_name_list(missing)}); "
            f"generate the {side} side first. Nothing was mirrored"
        )

    armature = _checked_armature(context)
    view_layer = context.view_layer
    original_active = view_layer.objects.active
    if original_active is not None and original_active != armature and original_active.mode != "OBJECT":
        raise RiryActionError(f'Return "{original_active.name}" to Object Mode before mirroring')

    controllers = _facial_controllers(armature)
    to_mirror = [(s, t) for s, t in pairs if not _local_action_exists(t)]
    skipped = [t for _s, t in pairs if _local_action_exists(t)]
    if not to_mirror:
        return armature, [], skipped

    sources = {s: _source_curves(bpy.data.actions[(s, None)], armature) for s, _t in to_mirror}
    keyed = {bone for curves in sources.values() for bone, *_rest in curves}
    involved = {pose_bone.name for pose_bone in controllers} | keyed
    unpaired = sorted(
        name for name in involved
        if bpy.utils.flip_name(name) != name
        and armature.pose.bones.get(bpy.utils.flip_name(name)) is None
    )
    if unpaired:
        raise RiryActionError(
            f"{len(unpaired)} bone{'s have' if len(unpaired) > 1 else ' has'} no left/right "
            f"partner: {_name_list(unpaired, 5)} "
            f"(expected e.g. \"{bpy.utils.flip_name(unpaired[0])}\"). Nothing was mirrored"
        )
    involved |= {bpy.utils.flip_name(name) for name in involved}
    bones = [armature.pose.bones[name] for name in sorted(involved)]
    targets = [armature.pose.bones[name] for name in sorted({bpy.utils.flip_name(n) for n in keyed})]

    had_animation_data = armature.animation_data is not None
    animation_data = armature.animation_data_create()
    original_action = animation_data.action
    original_slot = getattr(animation_data, "action_slot", None)
    original_mode = armature.mode
    original_channels = _snapshot_channels(bones)
    original_display = _snapshot_display(armature)
    created_actions = []
    succeeded = False

    try:
        view_layer.objects.active = armature
        if armature.mode != "POSE":
            bpy.ops.object.mode_set(mode="POSE")

        for source_name, target_name in to_mirror:
            curves = sources[source_name]
            frames = _key_frames(curves)
            # Build every frame's mirrored pose with no Action assigned, so
            # animation evaluation can never overwrite it.
            animation_data.action = None
            poses = []
            for frame in frames:
                for pose_bone in bones:
                    _set_neutral(pose_bone)
                for bone_name, channel, index, fcurve in curves:
                    getattr(armature.pose.bones[bone_name], channel)[index] = fcurve.evaluate(frame)
                _paste_flipped(context, armature, involved)
                poses.append({
                    (pose_bone.name, channel): tuple(getattr(pose_bone, channel))
                    for pose_bone in targets
                    for channel in _keyed_paths(pose_bone)
                })

            action = bpy.data.actions.new(target_name)
            created_actions.append(action)
            if action.name != target_name:
                raise RiryActionError(
                    f'Blender named the new Action "{action.name}" instead of "{target_name}"'
                )
            action.use_fake_user = True
            animation_data.action = action
            expected = {}
            for frame, pose in zip(frames, poses):
                for (bone_name, channel), values in pose.items():
                    pose_bone = armature.pose.bones[bone_name]
                    setattr(pose_bone, channel, values)
                    if not pose_bone.keyframe_insert(data_path=channel, frame=frame, group=bone_name):
                        raise RiryActionError(f'Blender did not key "{bone_name}" {channel}')
                    data_path = pose_bone.path_from_id(channel)
                    for index, value in enumerate(values):
                        expected.setdefault((data_path, index), []).append(value)
            _verify_mirrored(action, getattr(animation_data, "action_slot", None), expected, frames)
            if progress is not None:
                progress(len(created_actions))
        succeeded = True
    finally:
        created_names = [action.name for action in created_actions]

        def rollback():
            for action in reversed(created_actions):
                bpy.data.actions.remove(action)

        def drop_new_animation_data():
            if not had_animation_data and animation_data.action is None and not animation_data.nla_tracks:
                armature.animation_data_clear()

        def restore_mode():
            if armature.mode != original_mode:
                view_layer.objects.active = armature
                bpy.ops.object.mode_set(mode=original_mode)
            view_layer.objects.active = original_active

        steps = [lambda: _restore_action_binding(animation_data, original_action, original_slot)]
        if not succeeded:
            steps.append(rollback)
        steps += [
            drop_new_animation_data,
            lambda: _restore_channels(armature, original_channels),
            lambda: _restore_display(armature, original_display),
            restore_mode,
            view_layer.update,
        ]
        cleanup_errors = _run_cleanup(steps)
        if cleanup_errors:
            print("Riry Tools - mirrored Action cleanup problems:")
            for error in cleanup_errors:
                print("  " + error)
            if succeeded:
                raise RiryActionError(
                    f"Mirrored {len(created_names)} Actions to the {target_side} side, but the "
                    "rig state could not be fully restored; see the System Console"
                )

    return armature, created_names, skipped


_SIDE_ITEMS = (
    ("LEFT", "Left", "The Left side"),
    ("RIGHT", "Right", "The Right side"),
)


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
    side: EnumProperty(
        name="Side",
        items=(("ALL", "Both sides", "Every shape in the set"),) + tuple(
            (key, label, f"Only {label} shapes plus shapes that have no side")
            for key, label, _description in _SIDE_ITEMS
        ),
        default="ALL",
        options={"HIDDEN"},
    )

    @classmethod
    def description(cls, _context, properties):
        if properties.side == "ALL":
            return cls.bl_description
        side = _SIDE_LABELS[properties.side]
        return (
            f"Create blank Actions for the {side} side and for shapes with no side "
            "(JawOpen, TongueOut...), ready to mirror to the other side"
        )

    def execute(self, context):
        window_manager = context.window_manager
        window_manager.progress_begin(0, max(1, len(ACTION_SETS.get(self.action_set, ()))))
        try:
            armature, controllers, created, skipped = _create_action_set(
                context, self.action_set, progress=window_manager.progress_update, side=self.side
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


class RIRY_OT_mirror_facial_actions(bpy.types.Operator):
    bl_idname = "riry.mirror_facial_actions"
    bl_label = "Mirror Facial Actions"
    bl_description = (
        "Create the other side's Unified Expressions Actions by mirroring this side's "
        "Actions with Blender's Copy Pose / Paste X-Flipped Pose. Aborts if any face "
        "control or keyed bone has no left/right partner; existing Actions are skipped"
    )
    bl_options = {"REGISTER", "UNDO"}

    action_set: EnumProperty(
        name="Action set",
        items=(
            ("UNIFIED", "Unified Expressions (condensed)", "The condensed UE set"),
            ("UNIFIED_FULL", "Unified Expressions (full)", "The full UE Base Shape set"),
        ),
        options={"HIDDEN"},
    )
    source_side: EnumProperty(name="From", items=_SIDE_ITEMS, options={"HIDDEN"})

    def execute(self, context):
        window_manager = context.window_manager
        window_manager.progress_begin(0, max(1, len(ACTION_SETS[self.action_set]) // 2))
        target = _SIDE_LABELS[other_side(self.source_side)]
        try:
            armature, created, skipped = _mirror_action_set(
                context, self.action_set, self.source_side, progress=window_manager.progress_update
            )
        except RiryActionError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        except Exception as error:
            self.report({"ERROR"}, f"Could not mirror Actions: {error}")
            return {"CANCELLED"}
        finally:
            window_manager.progress_end()

        self.report(
            {"INFO"},
            f'Mirrored {len(created)} {target} Actions on "{armature.name}" from the '
            f"{_SIDE_LABELS[self.source_side]} side; skipped {len(skipped)} that already exist",
        )
        return {"FINISHED"}


class _GeneratePanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {"DEFAULT_CLOSED"}


class RIRY_PT_generate_visemes(_GeneratePanel, bpy.types.Panel):
    bl_label = "Generate Visemes"
    bl_idname = "RIRY_PT_generate_visemes"

    def draw(self, _context):
        layout = self.layout
        layout.label(text="Keys neutral ARP face controls at this frame", icon="ACTION")
        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text=f"Create viseme blank actions ({EXPECTED_COUNTS['VISEME']})",
        )
        operator.action_set = "VISEME"


class RIRY_PT_generate_arkit(_GeneratePanel, bpy.types.Panel):
    bl_label = "Generate ARKit"
    bl_idname = "RIRY_PT_generate_arkit"

    def draw(self, _context):
        layout = self.layout
        layout.label(text="Keys neutral ARP face controls at this frame", icon="ACTION")
        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text=f"Create ARKit blank actions ({EXPECTED_COUNTS['ARKIT']})",
        )
        operator.action_set = "ARKIT"


class RIRY_PT_generate_unified(_GeneratePanel, bpy.types.Panel):
    bl_label = "Generate Unified Expressions"
    bl_idname = "RIRY_PT_generate_unified"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Keys neutral ARP face controls at this frame", icon="ACTION")
        layout.row().prop(context.scene, UE_MODE_PROPERTY, expand=True)
        set_id = UE_MODE_ACTION_SETS[getattr(context.scene, UE_MODE_PROPERTY)]
        names = ACTION_SETS[set_id]

        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text=f"Create UE blank actions ({EXPECTED_COUNTS[set_id]})",
        )
        operator.action_set = set_id
        operator.side = "ALL"

        box = layout.box()
        box.label(text="One side + centre shapes", icon="MOD_MIRROR")
        row = box.row(align=True)
        for side, label, _description in _SIDE_ITEMS:
            operator = row.operator(
                RIRY_OT_make_blank_actions.bl_idname,
                text=f"Only {label} ({len(side_names(names, side))})",
            )
            operator.action_set = set_id
            operator.side = side

        box.label(text="Mirror with Paste X-Flipped Pose")
        for side, label, _description in _SIDE_ITEMS:
            operator = box.operator(
                RIRY_OT_mirror_facial_actions.bl_idname,
                text=f"Generate {_SIDE_LABELS[other_side(side)]} from {label}",
            )
            operator.action_set = set_id
            operator.source_side = side


CLASSES = (
    RIRY_OT_make_blank_actions,
    RIRY_OT_mirror_facial_actions,
    RIRY_PT_generate_visemes,
    RIRY_PT_generate_arkit,
    RIRY_PT_generate_unified,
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
