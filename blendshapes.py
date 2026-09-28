"""Bake FT_, VIS_, ARK_, and UE_ armature Actions into mesh shape keys.

This feature module is registered by the Riry Blend Workflow package and appears
under its shared 3D Viewport sidebar panel.

Behavior
--------
* Uses the active View Layer collection, including its child collections.
* Finds the single armature referenced by Armature modifiers on its meshes.
* Bakes Actions whose names start with ``FT_``, ``VIS_``, ``ARK_``, or ``UE_`` at the
  current frame.
* Keeps the Armature modifiers and creates one shape key per Action per mesh,
  removing the matching prefix from the generated shape-key name.
* Tangent-smooths only vertices displaced by the new shape key.
* Removes a newly generated key when it contains no displacement data.
* The sample command uses the armature's active Action, previews the generated
  keys at value 1.0, clears the armature pose, and does not change the frame.

The empty-key test follows the same useful principle as CATS' shape-key cleanup:
compare every generated coordinate against its relative key and remove the key
when no coordinate differs beyond a small tolerance. This module does not
require CATS.

API references used while implementing this module:
* https://docs.blender.org/api/current/bpy.types.AnimData.html
* https://docs.blender.org/api/current/bpy.types.Action.html
* https://docs.blender.org/api/current/bpy.ops.object.html
* https://docs.blender.org/api/current/bpy.types.ShapeKey.html
* https://github.com/absolute-quantum/cats-blender-plugin
"""


from array import array
import gc
import re

import bpy
from bpy.props import IntProperty


ACTION_PREFIXES = ("FT_", "VIS_", "ARK_", "UE_")
DISPLACEMENT_EPSILON = 1.0e-6
SMOOTH_FACTOR = 0.5
_POSE_BONE_PATH = re.compile(r'pose\.bones\["((?:\\.|[^"\\])*)"\]')


class RiryToolError(RuntimeError):
    """A user-correctable validation error."""


def _shape_key_name(action_name):
    for prefix in ACTION_PREFIXES:
        if action_name.startswith(prefix):
            return action_name[len(prefix):]
    return action_name


def _collection_meshes(context):
    layer_collection = context.view_layer.active_layer_collection
    if layer_collection is None:
        raise RiryToolError("No active collection was found in the View Layer")

    collection = layer_collection.collection
    meshes = [obj for obj in collection.all_objects if obj.type == "MESH"]
    if not meshes:
        raise RiryToolError(
            f'Collection "{collection.name}" contains no mesh objects'
        )
    return collection, meshes


def _resolve_armature_and_meshes(context):
    collection, meshes = _collection_meshes(context)
    by_armature = {}

    for mesh_obj in meshes:
        for modifier in mesh_obj.modifiers:
            armature = getattr(modifier, "object", None)
            if modifier.type == "ARMATURE" and armature and armature.type == "ARMATURE":
                by_armature.setdefault(armature, set()).add(mesh_obj)

    if not by_armature:
        raise RiryToolError(
            f'No mesh in collection "{collection.name}" references an armature'
        )
    if len(by_armature) != 1:
        names = ", ".join(sorted(armature.name for armature in by_armature))
        raise RiryToolError(
            "The active collection references multiple armatures: " + names
        )

    armature = next(iter(by_armature))
    referenced_meshes = sorted(by_armature[armature], key=lambda obj: obj.name.casefold())
    return collection, armature, referenced_meshes


def _referenced_actions(armature):
    actions = set()
    animation_data = armature.animation_data
    if animation_data is None:
        return actions

    if animation_data.action:
        actions.add(animation_data.action)
    for track in animation_data.nla_tracks:
        for strip in track.strips:
            if strip.action:
                actions.add(strip.action)
    return actions


def _legacy_action_targets_armature(action, armature):
    """Inspect legacy F-Curves when available.

    Blender 4.4+ layered Actions do not expose all curves through
    ``Action.fcurves``.  Those Actions are handled through their slots below.
    """
    try:
        fcurves = action.fcurves
    except (AttributeError, RuntimeError):
        return False

    found_pose_curve = False
    for fcurve in fcurves:
        match = _POSE_BONE_PATH.search(fcurve.data_path)
        if not match:
            continue
        found_pose_curve = True
        bone_name = match.group(1).replace(r'\"', '"').replace(r"\\", "\\")
        if bone_name in armature.pose.bones:
            return True
    return not found_pose_curve and bool(fcurves)


def _slotted_action_targets_object(action, armature):
    slots = getattr(action, "slots", None)
    if slots is None:
        return False

    found_object_slot = False
    for slot in slots:
        if getattr(slot, "target_id_type", None) != "OBJECT":
            continue
        found_object_slot = True
        slot_name = getattr(slot, "name", "")
        identifier = getattr(slot, "identifier", "")
        if slot_name == armature.name or identifier.endswith(armature.name):
            return True

    # A slot records an ID type, not a permanent ID owner. Assignment to the
    # armature is the definitive compatibility check performed during baking.
    return found_object_slot


def _filtered_actions(armature):
    directly_referenced = _referenced_actions(armature)
    actions = []

    for action in bpy.data.actions:
        if not action.name.startswith(ACTION_PREFIXES):
            continue
        if (
            action in directly_referenced
            or _legacy_action_targets_armature(action, armature)
            or _slotted_action_targets_object(action, armature)
        ):
            actions.append(action)

    return sorted(actions, key=lambda action: action.name.casefold())


def _find_armature_modifier(mesh_obj, armature):
    for modifier in mesh_obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object == armature:
            return modifier
    return None


def _activate_object(context, obj):
    if context.object and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for selected in tuple(context.selected_objects):
        selected.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def _key_coordinates(key_block):
    coordinates = array("f", [0.0]) * (len(key_block.data) * 3)
    key_block.data.foreach_get("co", coordinates)
    return coordinates


def _modified_vertex_indices(key_block, epsilon=DISPLACEMENT_EPSILON):
    relative_key = key_block.relative_key
    key_coordinates = _key_coordinates(key_block)
    relative_coordinates = _key_coordinates(relative_key)
    epsilon_squared = epsilon * epsilon
    modified = []

    for index in range(len(key_block.data)):
        offset = index * 3
        dx = key_coordinates[offset] - relative_coordinates[offset]
        dy = key_coordinates[offset + 1] - relative_coordinates[offset + 1]
        dz = key_coordinates[offset + 2] - relative_coordinates[offset + 2]
        if dx * dx + dy * dy + dz * dz > epsilon_squared:
            modified.append(index)

    return modified, key_coordinates, relative_coordinates


def _mesh_adjacency(mesh_data):
    adjacency = [[] for _ in mesh_data.vertices]
    for edge in mesh_data.edges:
        first, second = edge.vertices
        adjacency[first].append(second)
        adjacency[second].append(first)
    return adjacency


def _tangent_smooth_shape_key(
    mesh_obj,
    key_block,
    modified,
    key_coordinates,
    relative_coordinates,
    adjacency,
    iterations,
):
    """Laplacian-smooth shape deltas while preserving normal displacement.

    Only initially displaced vertices are written.  The smoothing correction is
    projected onto the Basis surface tangent plane, which avoids the volume loss
    caused by smoothing absolute vertex positions.
    """
    if iterations <= 0 or not modified:
        return

    vertex_count = len(key_block.data)
    deltas = [[0.0, 0.0, 0.0] for _ in range(vertex_count)]
    for index in range(vertex_count):
        offset = index * 3
        deltas[index][0] = key_coordinates[offset] - relative_coordinates[offset]
        deltas[index][1] = key_coordinates[offset + 1] - relative_coordinates[offset + 1]
        deltas[index][2] = key_coordinates[offset + 2] - relative_coordinates[offset + 2]

    for _iteration in range(iterations):
        updates = {}
        for index in modified:
            neighbors = adjacency[index]
            if not neighbors:
                continue

            inverse_count = 1.0 / len(neighbors)
            average_x = sum(deltas[n][0] for n in neighbors) * inverse_count
            average_y = sum(deltas[n][1] for n in neighbors) * inverse_count
            average_z = sum(deltas[n][2] for n in neighbors) * inverse_count

            current_x, current_y, current_z = deltas[index]
            correction_x = average_x - current_x
            correction_y = average_y - current_y
            correction_z = average_z - current_z

            normal = mesh_obj.data.vertices[index].normal
            normal_component = (
                correction_x * normal.x
                + correction_y * normal.y
                + correction_z * normal.z
            )
            correction_x -= normal.x * normal_component
            correction_y -= normal.y * normal_component
            correction_z -= normal.z * normal_component

            updates[index] = [
                current_x + correction_x * SMOOTH_FACTOR,
                current_y + correction_y * SMOOTH_FACTOR,
                current_z + correction_z * SMOOTH_FACTOR,
            ]

        for index, delta in updates.items():
            deltas[index] = delta

    for index in modified:
        offset = index * 3
        delta = deltas[index]
        key_block.data[index].co = (
            relative_coordinates[offset] + delta[0],
            relative_coordinates[offset + 1] + delta[1],
            relative_coordinates[offset + 2] + delta[2],
        )


def _shape_key_values(mesh_obj):
    shape_keys = mesh_obj.data.shape_keys
    if shape_keys is None:
        return {}
    return {key.name: key.value for key in shape_keys.key_blocks}


def _zero_shape_keys(mesh_obj):
    shape_keys = mesh_obj.data.shape_keys
    if shape_keys is None:
        return
    for key in shape_keys.key_blocks:
        key.value = 0.0


def _restore_shape_key_values(mesh_obj, values, generated_names):
    shape_keys = mesh_obj.data.shape_keys
    if shape_keys is None:
        return
    for key in shape_keys.key_blocks:
        if key.name in generated_names:
            key.value = 0.0
        elif key.name in values:
            key.value = values[key.name]


def _bake_action_on_mesh(
    context,
    mesh_obj,
    armature,
    action,
    iterations,
    adjacency,
):
    key_name = _shape_key_name(action.name)
    modifier = _find_armature_modifier(mesh_obj, armature)
    if modifier is None:
        return "skipped", "Armature modifier not found", None
    if mesh_obj.library or mesh_obj.data.library:
        return "skipped", "linked mesh data is read-only", None

    existing_keys = mesh_obj.data.shape_keys
    if existing_keys and key_name in existing_keys.key_blocks:
        return "skipped", f'shape key "{key_name}" already exists', None

    _activate_object(context, mesh_obj)
    _zero_shape_keys(mesh_obj)

    old_show_viewport = modifier.show_viewport
    modifier.show_viewport = True
    try:
        result = bpy.ops.object.modifier_apply_as_shapekey(
            keep_modifier=True,
            modifier=modifier.name,
            report=False,
        )
    finally:
        modifier.show_viewport = old_show_viewport

    if "FINISHED" not in result:
        return "failed", "Blender could not apply the modifier as a shape key", None

    shape_keys = mesh_obj.data.shape_keys
    if shape_keys is None or len(shape_keys.key_blocks) < 2:
        return "failed", "Blender did not create a shape key", None

    new_key = shape_keys.key_blocks[-1]
    new_key.name = key_name
    modified, key_coordinates, relative_coordinates = _modified_vertex_indices(new_key)

    if not modified:
        mesh_obj.shape_key_remove(new_key)
        return "empty", "no displaced vertices", None

    _tangent_smooth_shape_key(
        mesh_obj,
        new_key,
        modified,
        key_coordinates,
        relative_coordinates,
        adjacency,
        iterations,
    )

    # Recheck after smoothing, matching CATS-style empty-key cleanup behavior.
    modified_after, _key_coordinates, _relative_coordinates = _modified_vertex_indices(new_key)
    if not modified_after:
        mesh_obj.shape_key_remove(new_key)
        return "empty", "smoothing removed all displacement", None

    new_key.value = 0.0
    return "created", f"{len(modified_after)} displaced vertices", new_key


def _pose_snapshot(armature):
    return {bone.name: bone.matrix_basis.copy() for bone in armature.pose.bones}


def _restore_pose(armature, snapshot):
    for name, matrix_basis in snapshot.items():
        bone = armature.pose.bones.get(name)
        if bone:
            bone.matrix_basis = matrix_basis


def _reset_pose(armature):
    for bone in armature.pose.bones:
        bone.matrix_basis.identity()


def _restore_action_binding(animation_data, action, slot):
    """Restore an Action and, on Blender 4.4+, its original Action Slot."""
    animation_data.action = action
    if action is not None and slot is not None and hasattr(animation_data, "action_slot"):
        try:
            animation_data.action_slot = slot
        except (RuntimeError, TypeError, ValueError):
            # Blender may already have selected the same compatible slot, or a
            # file edit may have invalidated the saved slot during the operation.
            pass


class RIRY_OT_generate_blendshapes(bpy.types.Operator):
    bl_idname = "riry.generate_blendshapes"
    bl_label = "Generate Blendshapes"
    bl_description = "Bake all compatible FT_, VIS_, ARK_, and UE_ Actions at the current frame"
    bl_options = {"REGISTER", "UNDO"}

    sample_only: bpy.props.BoolProperty(default=False, options={"HIDDEN"})

    def execute(self, context):
        scene = context.scene
        iterations = scene.riry_tangent_smoothing_iterations

        try:
            collection, armature, meshes = _resolve_armature_and_meshes(context)
        except RiryToolError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        animation_data = armature.animation_data_create()
        original_action = animation_data.action

        if self.sample_only:
            if original_action is None:
                self.report({"ERROR"}, "The armature has no active Action to sample")
                return {"CANCELLED"}
            actions = [original_action]
        else:
            actions = _filtered_actions(armature)
            if not actions:
                self.report(
                    {"ERROR"},
                    f'No compatible FT_, VIS_, ARK_, or UE_ Actions were found for "{armature.name}"',
                )
                return {"CANCELLED"}

        original_active = context.view_layer.objects.active
        original_selected = list(context.selected_objects)
        original_mode = context.object.mode if context.object else "OBJECT"
        original_frame = scene.frame_current
        original_subframe = scene.frame_subframe
        original_pose = _pose_snapshot(armature)
        original_action_slot = getattr(animation_data, "action_slot", None)
        original_use_nla = animation_data.use_nla
        original_blend_type = animation_data.action_blend_type
        original_extrapolation = animation_data.action_extrapolation
        original_influence = animation_data.action_influence
        original_values = {mesh: _shape_key_values(mesh) for mesh in meshes}
        generated = {mesh: [] for mesh in meshes}
        generated_names = {mesh: set() for mesh in meshes}
        adjacency = {mesh: _mesh_adjacency(mesh.data) for mesh in meshes}
        counts = {"created": 0, "empty": 0, "skipped": 0, "failed": 0}
        messages = []

        context.window_manager.progress_begin(0, max(1, len(actions) * len(meshes)))
        progress = 0

        try:
            if context.object and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")

            animation_data.use_nla = False
            animation_data.action_blend_type = "REPLACE"
            animation_data.action_extrapolation = "HOLD"
            animation_data.action_influence = 1.0

            for action in actions:
                try:
                    animation_data.action = action
                    scene.frame_set(original_frame, subframe=original_subframe)
                    context.view_layer.update()
                except (RuntimeError, TypeError, ValueError) as error:
                    counts["failed"] += len(meshes)
                    messages.append(f'{action.name}: Action assignment failed ({error})')
                    progress += len(meshes)
                    context.window_manager.progress_update(progress)
                    continue

                for mesh in meshes:
                    try:
                        status, detail, new_key = _bake_action_on_mesh(
                            context,
                            mesh,
                            armature,
                            action,
                            iterations,
                            adjacency[mesh],
                        )
                    except Exception as error:  # Keep a long batch recoverable.
                        status = "failed"
                        detail = str(error)
                        new_key = None

                    counts[status] += 1
                    if status in {"failed", "skipped"}:
                        messages.append(f"{action.name} / {mesh.name}: {detail}")
                    if new_key is not None:
                        generated[mesh].append(new_key)
                        generated_names[mesh].add(new_key.name)

                    progress += 1
                    context.window_manager.progress_update(progress)

            if self.sample_only:
                # Leave the Action/NLA evaluation disabled so the value-1 shape
                # keys show the sampled deformation without a double armature pose.
                animation_data.action = None
                animation_data.use_nla = False
                _reset_pose(armature)
                scene.frame_set(original_frame, subframe=original_subframe)
                context.view_layer.update()
                for mesh in meshes:
                    _zero_shape_keys(mesh)
                    for key in generated[mesh]:
                        key.value = 1.0
            else:
                _restore_action_binding(
                    animation_data,
                    original_action,
                    original_action_slot,
                )
                animation_data.use_nla = original_use_nla
                animation_data.action_blend_type = original_blend_type
                animation_data.action_extrapolation = original_extrapolation
                animation_data.action_influence = original_influence
                scene.frame_set(original_frame, subframe=original_subframe)
                _restore_pose(armature, original_pose)
                for mesh in meshes:
                    _restore_shape_key_values(
                        mesh,
                        original_values[mesh],
                        generated_names[mesh],
                    )
                context.view_layer.update()

        finally:
            context.window_manager.progress_end()

            if not self.sample_only:
                # Also restore state when an unexpected exception exits the loop.
                try:
                    _restore_action_binding(
                        animation_data,
                        original_action,
                        original_action_slot,
                    )
                    animation_data.use_nla = original_use_nla
                    animation_data.action_blend_type = original_blend_type
                    animation_data.action_extrapolation = original_extrapolation
                    animation_data.action_influence = original_influence
                    scene.frame_set(original_frame, subframe=original_subframe)
                    _restore_pose(armature, original_pose)
                except (RuntimeError, TypeError, ValueError):
                    pass

            try:
                for selected in tuple(context.selected_objects):
                    selected.select_set(False)
                for selected in original_selected:
                    if selected.name in context.view_layer.objects:
                        selected.select_set(True)
                if original_active and original_active.name in context.view_layer.objects:
                    context.view_layer.objects.active = original_active
                    if original_mode != "OBJECT" and original_active.mode == "OBJECT":
                        bpy.ops.object.mode_set(mode=original_mode)
            except (RuntimeError, TypeError):
                pass

            adjacency.clear()
            generated.clear()
            original_values.clear()
            gc.collect()

        summary = (
            f'{"Sample" if self.sample_only else "Generation"} complete for '
            f'collection "{collection.name}": {counts["created"]} created, '
            f'{counts["empty"]} empty removed, {counts["skipped"]} skipped, '
            f'{counts["failed"]} failed'
        )
        if messages:
            print("Riry Tools - Generate Blendshapes details:")
            for message in messages:
                print("  " + message)
            self.report({"WARNING"}, summary + "; see the System Console for details")
        else:
            self.report({"INFO"}, summary)
        return {"FINISHED"}


class RIRY_PT_generate_blendshapes(bpy.types.Panel):
    bl_label = "Generate blendshapes from actions"
    bl_idname = "RIRY_PT_generate_blendshapes"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "riry_tangent_smoothing_iterations", slider=True)
        layout.label(text="Samples Actions at the current frame", icon="TIME")

        operator = layout.operator(
            RIRY_OT_generate_blendshapes.bl_idname,
            text="Generate Blendshapes",
            icon="SHAPEKEY_DATA",
        )
        operator.sample_only = False

        operator = layout.operator(
            RIRY_OT_generate_blendshapes.bl_idname,
            text="Generate sample from first",
            icon="HIDE_OFF",
        )
        operator.sample_only = True


CLASSES = (
    RIRY_OT_generate_blendshapes,
    RIRY_PT_generate_blendshapes,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.riry_tangent_smoothing_iterations = IntProperty(
        name="Tangent smoothing",
        description=(
            "Number of tangent-plane smoothing passes applied only to vertices "
            "displaced by each generated shape key"
        ),
        default=3,
        min=0,
        max=20,
        soft_min=0,
        soft_max=20,
    )


def unregister():
    del bpy.types.Scene.riry_tangent_smoothing_iterations
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

