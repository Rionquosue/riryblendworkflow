"""Create neutral facial Actions for Auto-Rig Pro controller rigs.

The module creates missing Actions only. Each new Action contains neutral
location, rotation, and scale keys for ARP facial controller bones at the
current frame, ready for the artist to pose into a viseme or expression.
"""

import bpy
from bpy.props import EnumProperty


VISEME_NAMES = (
    "sil",
    "pp",
    "ff",
    "th",
    "dd",
    "kk",
    "ch",
    "ss",
    "nn",
    "rr",
    "aa",
    "e",
    "ih",
    "oh",
    "ou",
)

ARKIT_NAMES = (
    "browDownLeft",
    "browDownRight",
    "browInnerUp",
    "browOuterUpLeft",
    "browOuterUpRight",
    "cheekPuff",
    "cheekSquintLeft",
    "cheekSquintRight",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "eyeLookDownLeft",
    "eyeLookDownRight",
    "eyeLookInLeft",
    "eyeLookInRight",
    "eyeLookOutLeft",
    "eyeLookOutRight",
    "eyeLookUpLeft",
    "eyeLookUpRight",
    "eyeSquintLeft",
    "eyeSquintRight",
    "eyeWideLeft",
    "eyeWideRight",
    "jawForward",
    "jawLeft",
    "jawOpen",
    "jawRight",
    "mouthClose",
    "mouthDimpleLeft",
    "mouthDimpleRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "mouthFunnel",
    "mouthLeft",
    "mouthLowerDownLeft",
    "mouthLowerDownRight",
    "mouthPressLeft",
    "mouthPressRight",
    "mouthPucker",
    "mouthRight",
    "mouthRollLower",
    "mouthRollUpper",
    "mouthShrugLower",
    "mouthShrugUpper",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthStretchLeft",
    "mouthStretchRight",
    "mouthUpperUpLeft",
    "mouthUpperUpRight",
    "noseSneerLeft",
    "noseSneerRight",
    "tongueOut",
)

# Yellow-highlighted entries from the user's "Only essential with checkbox"
# sheet. Names are normalized to the official Unified Expressions casing.
UNIFIED_EXPRESSION_NAMES = (
    "EyeLookOutLeft",
    "EyeLookOutRight",
    "EyeLookInLeft",
    "EyeLookInRight",
    "EyeLookUpLeft",
    "EyeLookUpRight",
    "EyeLookDownLeft",
    "EyeLookDownRight",
    "EyeClosedLeft",
    "EyeClosedRight",
    "EyeSquintLeft",
    "EyeSquintRight",
    "EyeWideLeft",
    "EyeWideRight",
    "EyeDilation",
    "EyeConstrict",
    "BrowDownLeft",
    "BrowDownRight",
    "BrowInnerUp",
    "BrowOuterUpLeft",
    "BrowOuterUpRight",
    "NoseSneer",
    "NoseSneerLeft",
    "NoseSneerRight",
    "CheekSquintLeft",
    "CheekSquintRight",
    "CheekPuffLeft",
    "CheekPuffRight",
    "CheekSuckLeft",
    "CheekSuckRight",
    "JawOpen",
    "MouthClosed",
    "JawLeft",
    "JawRight",
    "JawForward",
    "LipSuckUpper",
    "LipSuckLower",
    "LipFunnel",
    "LipPucker",
    "MouthUpperUpLeft",
    "MouthUpperUpRight",
    "MouthLowerDown",
    "MouthLeft",
    "MouthRight",
    "MouthSmileLeft",
    "MouthSmileRight",
    "MouthFrownLeft",
    "MouthFrownRight",
    "MouthStretchLeft",
    "MouthStretchRight",
    "MouthDimple",
    "MouthRaiserUpper",
    "MouthRaiserLower",
    "MouthPress",
    "MouthTightenerLeft",
    "MouthTightenerRight",
    "TongueOut",
    "TongueDown",
    "TongueUp",
    "TongueLeft",
    "TongueRight",
)

ACTION_SETS = {
    "VISEME": tuple(f"VIS_vrc_v_{name}" for name in VISEME_NAMES),
    "ARKIT": tuple(f"ARK_{name}" for name in ARKIT_NAMES),
    "UNIFIED": tuple(f"UE_vrc_ue_{name}" for name in UNIFIED_EXPRESSION_NAMES),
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


def _key_neutral_controller(pose_bone, frame):
    group = pose_bone.name
    pose_bone.keyframe_insert(data_path="location", frame=frame, group=group)
    pose_bone.keyframe_insert(data_path=_rotation_path(pose_bone), frame=frame, group=group)
    pose_bone.keyframe_insert(data_path="scale", frame=frame, group=group)


def _restore_action_binding(animation_data, action, slot):
    animation_data.action = action
    if action is not None and slot is not None and hasattr(animation_data, "action_slot"):
        try:
            animation_data.action_slot = slot
        except (RuntimeError, TypeError, ValueError):
            pass


def _create_action_set(context, action_names):
    armature = _resolve_armature(context)
    if armature.library or armature.data.library:
        raise RiryActionError("The selected armature is linked and cannot be edited")

    controllers = _facial_controllers(armature)
    animation_data = armature.animation_data_create()
    original_action = animation_data.action
    original_slot = getattr(animation_data, "action_slot", None)
    original_frame = context.scene.frame_current
    original_subframe = context.scene.frame_subframe
    original_pose = {
        pose_bone.name: pose_bone.matrix_basis.copy() for pose_bone in controllers
    }
    created = []
    skipped = []

    try:
        for pose_bone in controllers:
            pose_bone.matrix_basis.identity()
        context.view_layer.update()

        for action_name in action_names:
            if bpy.data.actions.get(action_name) is not None:
                skipped.append(action_name)
                continue

            action = bpy.data.actions.new(action_name)
            action.use_fake_user = True
            try:
                animation_data.action = action
                for pose_bone in controllers:
                    _key_neutral_controller(pose_bone, original_frame)
            except Exception:
                animation_data.action = None
                bpy.data.actions.remove(action)
                raise
            created.append(action_name)
    finally:
        _restore_action_binding(animation_data, original_action, original_slot)
        context.scene.frame_set(original_frame, subframe=original_subframe)
        for bone_name, matrix_basis in original_pose.items():
            pose_bone = armature.pose.bones.get(bone_name)
            if pose_bone:
                pose_bone.matrix_basis = matrix_basis
        context.view_layer.update()

    return armature, controllers, created, skipped


class RIRY_OT_make_blank_actions(bpy.types.Operator):
    bl_idname = "riry.make_blank_actions"
    bl_label = "Create Blank Facial Actions"
    bl_description = "Create neutral Actions keyed only on Auto-Rig Pro facial controllers"
    bl_options = {"REGISTER", "UNDO"}

    action_set: EnumProperty(
        name="Action set",
        items=(
            ("VISEME", "VRChat visemes", "Create the 15 VRChat viseme Actions"),
            ("ARKIT", "ARKit", "Create the 52 ARKit facial Actions"),
            ("UNIFIED", "Unified Expressions", "Create the 61 essential UE Actions"),
        ),
        options={"HIDDEN"},
    )

    def execute(self, context):
        action_names = ACTION_SETS.get(self.action_set)
        if action_names is None:
            self.report({"ERROR"}, "Unknown facial Action set")
            return {"CANCELLED"}

        try:
            armature, controllers, created, skipped = _create_action_set(
                context, action_names
            )
        except RiryActionError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        except Exception as error:
            self.report({"ERROR"}, f"Could not create blank Actions: {error}")
            return {"CANCELLED"}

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

        operator = layout.operator(
            RIRY_OT_make_blank_actions.bl_idname,
            text="Create UE blank actions",
        )
        operator.action_set = "UNIFIED"


CLASSES = (
    RIRY_OT_make_blank_actions,
    RIRY_PT_make_blank_actions,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
