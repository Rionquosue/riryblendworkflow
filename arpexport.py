"""Auto-Rig Pro export workflow helpers.

Current workflow: build a basic-face ARP scratch export, preview ACT_JawOpen,
iteratively smooth the head/jaw seam, optionally weight-paint, then export
through Better FBX. The module is intentionally named generally so additional
ARP export preparation steps can be added here later.
"""

import ast
import os
import shutil
import tempfile
import traceback

import bpy
from bpy.props import EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup


# -----------------------------------------------------------------------------
# Constants / runtime state
# -----------------------------------------------------------------------------

PREVIEW_COLLECTION_PREFIX = "Riry_ARPExportPreview"
TARGET_ACTION_NAME = "ACT_JawOpen"
SEAM_EXPANSION_RINGS = 2
SMOOTH_FACTOR = 0.5
WEIGHT_EPS = 1.0e-6

# Complex runtime-only data stays here rather than in .blend properties.
# A Blender reload intentionally invalidates an in-progress session.
_SESSION = {}
_PRESET_ENUM_CACHE = []


# -----------------------------------------------------------------------------
# Small helpers
# -----------------------------------------------------------------------------

def _log(message):
    print(f"[Riry ARP Export] {message}")


def _safe_mode_object():
    obj = bpy.context.object
    if obj and obj.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass


def _operator_exists(path):
    try:
        namespace, name = path.split('.', 1)
        op = getattr(getattr(bpy.ops, namespace), name)
        op.get_rna_type()
        return True
    except Exception:
        return False


def _is_arp_rig(obj):
    if not obj or obj.type != 'ARMATURE':
        return False
    # ARP control rigs normally contain c_pos. Do not hard-fail on legacy/custom
    # rigs because ARP itself can export some custom armatures.
    return ('c_pos' in obj.data.bones) or hasattr(bpy.context.scene, 'arp_export_rig_type')


def _find_action(name=TARGET_ACTION_NAME, prefer=None):
    if prefer:
        act = bpy.data.actions.get(prefer)
        if act:
            return act

    exact = bpy.data.actions.get(name)
    if exact:
        return exact

    target = name.lower()
    candidates = []
    for act in bpy.data.actions:
        low = act.name.lower()
        if low.endswith(target) or low.endswith("|" + target) or target in low:
            candidates.append(act)
    return candidates[0] if candidates else None


def _action_frame_range(action):
    try:
        if getattr(action, 'use_frame_range', False):
            return float(action.frame_start), float(action.frame_end)
    except Exception:
        pass

    for attr in ('curve_frame_range', 'frame_range'):
        try:
            rng = getattr(action, attr)
            return float(rng[0]), float(rng[1])
        except Exception:
            pass
    return 1.0, 1.0


def _assign_action(armature, action):
    if not armature or not action:
        return False
    anim = armature.animation_data_create()
    try:
        anim.action = action
    except Exception:
        return False

    # Blender 4.4+ Action Slots. Assign the first compatible slot when needed.
    try:
        slots = list(anim.action_suitable_slots)
        if slots and hasattr(anim, 'action_slot'):
            anim.action_slot = slots[0]
    except Exception:
        pass
    return True


def _source_meshes_for_armature(armature):
    result = []
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        for mod in obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object == armature:
                result.append(obj)
                break
    return result


def _select_only(objects, active=None):
    _safe_mode_object()
    for obj in bpy.context.view_layer.objects:
        try:
            obj.select_set(False)
        except Exception:
            pass
    for obj in objects:
        if obj and obj.name in bpy.context.view_layer.objects:
            obj.select_set(True)
    if active and active.name in bpy.context.view_layer.objects:
        bpy.context.view_layer.objects.active = active


def _snapshot_visibility(objects):
    snapshot = {}
    for obj in objects:
        try:
            snapshot[obj.name] = {
                'hide_viewport': obj.hide_viewport,
                'hide_render': obj.hide_render,
                'hide_set': obj.hide_get(),
            }
        except Exception:
            pass
    return snapshot


def _restore_visibility(snapshot):
    for name, state in snapshot.items():
        obj = bpy.data.objects.get(name)
        if not obj:
            continue
        try:
            obj.hide_viewport = state['hide_viewport']
            obj.hide_render = state['hide_render']
            obj.hide_set(state['hide_set'])
        except Exception:
            pass


def _hide_objects(objects):
    for obj in objects:
        try:
            obj.hide_set(True)
        except Exception:
            pass


def _save_scene_props(scene, names):
    saved = {}
    for name in names:
        if hasattr(scene, name):
            try:
                saved[name] = getattr(scene, name)
            except Exception:
                pass
    return saved


def _restore_scene_props(scene, saved):
    for name, value in saved.items():
        try:
            setattr(scene, name, value)
        except Exception:
            pass


def _arp_addon_preferences(context):
    """Return Auto-Rig Pro's add-on preferences for extension or legacy installs."""
    for key, addon in context.preferences.addons.items():
        if key in ('auto_rig_pro', 'auto_rig_pro-master') or key.endswith('.auto_rig_pro'):
            return addon.preferences
    return None


def _set_if_present(owner, name, value):
    if hasattr(owner, name):
        try:
            setattr(owner, name, value)
            return True
        except Exception:
            return False
    return False


def _configure_arp_for_scratch(scene, profile, action):
    # The operation we need is specifically ARP Humanoid + Basic Facial.
    _set_if_present(scene, 'arp_export_rig_type', 'HUMANOID')
    _set_if_present(scene, 'arp_full_facial', False)
    _set_if_present(scene, 'arp_ge_sel_only', True)
    _set_if_present(scene, 'arp_ge_sel_bones_only', False)

    if profile != 'CURRENT':
        _set_if_present(scene, 'arp_engine_type', profile)

    # Bake only the jaw-open action whenever the installed ARP version exposes
    # these properties. Unknown/newer versions simply retain their own defaults.
    _set_if_present(scene, 'arp_bake_anim', True)
    _set_if_present(scene, 'arp_bake_type', 'ACTIONS')
    _set_if_present(scene, 'arp_export_separate_fbx', False)
    _set_if_present(scene, 'arp_frame_range_type', 'CUSTOM')
    start, end = _action_frame_range(action)
    _set_if_present(scene, 'arp_export_start_frame', int(round(start)))
    _set_if_present(scene, 'arp_export_end_frame', int(round(end)))
    _set_if_present(scene, 'arp_export_act_name', 'DEFAULT')
    _set_if_present(scene, 'arp_simplify_fac', 0.0)
    _set_if_present(scene, 'arp_ge_bake_sample', 1.0)
    # Export only the active action (ACT_JawOpen) and leave the user's saved
    # Actions Manager lists untouched by bypassing them for this export.
    _set_if_present(scene, 'arp_bake_only_active', True)
    _set_if_present(scene, 'arp_export_use_actlist', False)


def _detect_group_name(meshes, kind):
    names = set()
    for obj in meshes:
        names.update(vg.name for vg in obj.vertex_groups)

    if kind == 'head':
        exact = [
            'head', 'head.x', 'c_head', 'c_head.x', 'Head', 'Head.x',
        ]
        tokens = ('head',)
        reject = ('jaw', 'eye', 'tongue', 'neck')
    else:
        exact = [
            'jaw', 'jaw.x', 'jawbone', 'jawbone.x', 'c_jaw', 'c_jaw.x',
            'c_jawbone', 'c_jawbone.x', 'Jaw', 'Jaw.x',
        ]
        tokens = ('jaw',)
        reject = ('head', 'eye', 'tongue')

    lower_map = {n.lower(): n for n in names}
    for candidate in exact:
        if candidate.lower() in lower_map:
            return lower_map[candidate.lower()]

    scored = []
    for name in names:
        low = name.lower()
        if all(tok in low for tok in tokens) and not any(r in low for r in reject):
            score = len(low)
            if low.startswith('c_'):
                score += 2
            scored.append((score, name))
    scored.sort(key=lambda x: x[0])
    return scored[0][1] if scored else ''


def _find_imported_action(new_actions):
    for action in new_actions:
        if action.name == TARGET_ACTION_NAME:
            return action
    target = TARGET_ACTION_NAME.lower()
    for action in new_actions:
        low = action.name.lower()
        if low.endswith(target) or low.endswith('|' + target) or target in low:
            return action
    return _find_action(TARGET_ACTION_NAME)


def _move_objects_to_collection(objects, collection):
    for obj in objects:
        if obj.name not in collection.objects:
            collection.objects.link(obj)
        for old_collection in list(obj.users_collection):
            if old_collection != collection:
                try:
                    old_collection.objects.unlink(obj)
                except Exception:
                    pass


def _import_scratch_fbx(filepath):
    before_objects = {obj.as_pointer() for obj in bpy.data.objects}
    before_actions = {act.as_pointer() for act in bpy.data.actions}

    _safe_mode_object()
    bpy.ops.import_scene.fbx(filepath=filepath, use_anim=True)

    new_objects = [obj for obj in bpy.data.objects if obj.as_pointer() not in before_objects]
    new_actions = [act for act in bpy.data.actions if act.as_pointer() not in before_actions]

    if not new_objects:
        raise RuntimeError("FBX import completed but no new objects were created.")

    preview_collection = bpy.data.collections.new(
        f"{PREVIEW_COLLECTION_PREFIX}_{len(bpy.data.collections):03d}"
    )
    bpy.context.scene.collection.children.link(preview_collection)
    _move_objects_to_collection(new_objects, preview_collection)

    armatures = [obj for obj in new_objects if obj.type == 'ARMATURE']
    if not armatures:
        raise RuntimeError("The scratch FBX did not contain an armature.")

    # Prefer the armature that actually deforms imported meshes.
    preview_armature = armatures[0]
    preview_meshes = []
    for arm in armatures:
        meshes = []
        for obj in new_objects:
            if obj.type != 'MESH':
                continue
            if any(mod.type == 'ARMATURE' and mod.object == arm for mod in obj.modifiers):
                meshes.append(obj)
        if len(meshes) > len(preview_meshes):
            preview_armature = arm
            preview_meshes = meshes

    if not preview_meshes:
        preview_meshes = [obj for obj in new_objects if obj.type == 'MESH']

    action = _find_imported_action(new_actions)
    if action:
        _assign_action(preview_armature, action)
        _, end = _action_frame_range(action)
        bpy.context.scene.frame_set(int(round(end)))

    return preview_collection, new_objects, new_actions, preview_armature, preview_meshes, action


# -----------------------------------------------------------------------------
# Seam analysis / smoothing
# -----------------------------------------------------------------------------

def _vertex_weight(vertex, group_index):
    for elem in vertex.groups:
        if elem.group == group_index:
            return float(elem.weight)
    return 0.0


def _build_adjacency(mesh):
    adjacency = [set() for _ in mesh.vertices]
    for edge in mesh.edges:
        a, b = edge.vertices
        adjacency[a].add(b)
        adjacency[b].add(a)
    return adjacency


def _prepare_mesh_smoothing(obj, head_name, jaw_name):
    head_group = obj.vertex_groups.get(head_name)
    jaw_group = obj.vertex_groups.get(jaw_name)
    if not head_group or not jaw_group:
        return None

    mesh = obj.data
    adjacency = _build_adjacency(mesh)
    count = len(mesh.vertices)
    head = [0.0] * count
    jaw = [0.0] * count
    total = [0.0] * count
    ratio = [0.0] * count

    for vertex in mesh.vertices:
        i = vertex.index
        h = _vertex_weight(vertex, head_group.index)
        j = _vertex_weight(vertex, jaw_group.index)
        head[i] = h
        jaw[i] = j
        t = h + j
        total[i] = t
        ratio[i] = (j / t) if t > WEIGHT_EPS else 0.0

    active = {i for i, t in enumerate(total) if t > WEIGHT_EPS}
    seam = set()

    # Existing overlap is an obvious seam seed.
    for i in active:
        if head[i] > WEIGHT_EPS and jaw[i] > WEIGHT_EPS:
            seam.add(i)

    # Also detect a hard head/jaw boundary where an edge connects opposite sides.
    for edge in mesh.edges:
        a, b = edge.vertices
        if a not in active or b not in active:
            continue
        ra, rb = ratio[a], ratio[b]
        if (ra < 0.5 <= rb) or (rb < 0.5 <= ra):
            seam.add(a)
            seam.add(b)

    if not seam:
        return None

    # Fixed topology-aware band. The slider changes smoothing iterations, not the
    # affected region, so repeated slider movement is deterministic.
    band = set(seam)
    frontier = set(seam)
    for _ in range(SEAM_EXPANSION_RINGS):
        nxt = set()
        for i in frontier:
            for n in adjacency[i]:
                if n in active and n not in band:
                    nxt.add(n)
        band.update(nxt)
        frontier = nxt
        if not frontier:
            break

    return {
        'object': obj.name,
        'head_group': head_name,
        'jaw_group': jaw_name,
        'head_index': head_group.index,
        'jaw_index': jaw_group.index,
        'adjacency': adjacency,
        'active': active,
        'band': band,
        'baseline_total': total,
        'baseline_ratio': ratio,
    }


def _build_smoothing_session(head_name, jaw_name):
    mesh_sessions = []
    for obj in _SESSION.get('preview_meshes', []):
        data = _prepare_mesh_smoothing(obj, head_name, jaw_name)
        if data:
            mesh_sessions.append(data)

    if not mesh_sessions:
        raise RuntimeError(
            f"No head/jaw seam was detected. Confirm vertex groups '{head_name}' and '{jaw_name}'."
        )

    _SESSION['mesh_smoothing'] = mesh_sessions


def _write_pair_weights(obj, data, ratios):
    head_group = obj.vertex_groups.get(data['head_group'])
    jaw_group = obj.vertex_groups.get(data['jaw_group'])
    if not head_group or not jaw_group:
        return

    totals = data['baseline_total']
    for i in data['band']:
        total = totals[i]
        r = max(0.0, min(1.0, ratios[i]))
        jaw_w = total * r
        head_w = total - jaw_w

        if head_w <= WEIGHT_EPS:
            try:
                head_group.remove([i])
            except Exception:
                pass
        else:
            head_group.add([i], head_w, 'REPLACE')

        if jaw_w <= WEIGHT_EPS:
            try:
                jaw_group.remove([i])
            except Exception:
                pass
        else:
            jaw_group.add([i], jaw_w, 'REPLACE')

    obj.data.update()


def _apply_smoothing(iterations):
    if not _SESSION.get('mesh_smoothing'):
        return

    iterations = max(0, int(iterations))

    for data in _SESSION['mesh_smoothing']:
        obj = bpy.data.objects.get(data['object'])
        if not obj or obj.type != 'MESH':
            continue

        baseline = data['baseline_ratio']
        current = list(baseline)
        band = data['band']
        active = data['active']
        adjacency = data['adjacency']

        for _ in range(iterations):
            updated = list(current)
            for i in band:
                neighbors = [n for n in adjacency[i] if n in active]
                if not neighbors:
                    continue
                average = sum(current[n] for n in neighbors) / len(neighbors)
                updated[i] = current[i] * (1.0 - SMOOTH_FACTOR) + average * SMOOTH_FACTOR
            current = updated

        _write_pair_weights(obj, data, current)

    # Force evaluated meshes/armatures to refresh immediately.
    bpy.context.view_layer.update()
    try:
        bpy.context.scene.frame_set(bpy.context.scene.frame_current)
    except Exception:
        pass


def _on_smooth_iterations(self, context):
    props = context.scene.riry_arp_export
    if props.workflow_state != 'SMOOTH':
        return
    if not _SESSION.get('mesh_smoothing'):
        return
    try:
        _apply_smoothing(props.smooth_iterations)
        props.status = f"Previewing {props.smooth_iterations} smoothing iteration(s)."
    except Exception as exc:
        props.status = f"Smoothing failed: {exc}"
        _log(traceback.format_exc())


# -----------------------------------------------------------------------------
# Better FBX preset support
# -----------------------------------------------------------------------------

def _betterfbx_preset_items(self, context):
    global _PRESET_ENUM_CACHE
    items = []

    try:
        preset_dirs = bpy.utils.preset_paths("operator/better_export.fbx")
    except Exception:
        preset_dirs = []

    seen = set()
    for directory in preset_dirs:
        if not os.path.isdir(directory):
            continue
        for filename in sorted(os.listdir(directory)):
            if not filename.lower().endswith('.py'):
                continue
            filepath = os.path.join(directory, filename)
            key = os.path.normcase(os.path.abspath(filepath))
            if key in seen:
                continue
            seen.add(key)
            label = os.path.splitext(filename)[0].replace('_', ' ')
            items.append((filepath, label, filepath))

    if not items:
        items = [('__DEFAULT__', 'Better FBX defaults', 'No saved Better FBX operator presets were found')]

    _PRESET_ENUM_CACHE = items
    return _PRESET_ENUM_CACHE


def _load_operator_preset_kwargs(filepath):
    """Read normal Blender operator preset assignments without changing context."""
    if not filepath or filepath == '__DEFAULT__' or not os.path.isfile(filepath):
        return {}

    with open(filepath, 'r', encoding='utf-8') as handle:
        source = handle.read()
    tree = ast.parse(source, filename=filepath)

    result = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Attribute):
            continue
        if not isinstance(target.value, ast.Name) or target.value.id != 'op':
            continue
        try:
            result[target.attr] = ast.literal_eval(node.value)
        except Exception:
            # Operator presets normally contain literals. Ignore computed values
            # rather than executing arbitrary preset Python.
            continue
    return result


def _supported_betterfbx_properties():
    try:
        rna = bpy.ops.better_export.fbx.get_rna_type()
        return {prop.identifier for prop in rna.properties if prop.identifier != 'rna_type'}
    except Exception:
        return set()


def _export_with_betterfbx(filepath, preset_path):
    if not _operator_exists('better_export.fbx'):
        raise RuntimeError("Better FBX Importer & Exporter is not enabled or its export operator is unavailable.")

    kwargs = _load_operator_preset_kwargs(preset_path)
    supported = _supported_betterfbx_properties()
    if supported:
        kwargs = {k: v for k, v in kwargs.items() if k in supported}

    # The workflow exports the isolated scratch copy only, regardless of what a
    # user's preset says about selection.
    kwargs.pop('filepath', None)
    kwargs.pop('directory', None)
    kwargs.pop('files', None)
    kwargs['filepath'] = filepath
    if not supported or 'use_selection' in supported:
        kwargs['use_selection'] = True

    objects = list(_SESSION.get('preview_meshes', []))
    armature = _SESSION.get('preview_armature')
    if armature:
        objects.append(armature)
    _select_only(objects, active=armature)

    result = bpy.ops.better_export.fbx(**kwargs)
    if 'FINISHED' not in result:
        raise RuntimeError(f"Better FBX exporter returned {result}.")


# -----------------------------------------------------------------------------
# Session lifecycle
# -----------------------------------------------------------------------------

def _cleanup_preview(delete_scratch=True, restore_source=True):
    props = getattr(bpy.context.scene, 'riry_arp_export', None)
    _safe_mode_object()

    preview_objects = list(_SESSION.get('preview_objects', []))
    for obj in preview_objects:
        if obj and obj.name in bpy.data.objects:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except Exception:
                pass

    collection = _SESSION.get('preview_collection')
    if collection and collection.name in bpy.data.collections:
        try:
            bpy.data.collections.remove(collection)
        except Exception:
            pass

    for action in _SESSION.get('new_actions', []):
        if action and action.name in bpy.data.actions and action.users == 0:
            try:
                bpy.data.actions.remove(action)
            except Exception:
                pass

    if restore_source:
        _restore_visibility(_SESSION.get('source_visibility', {}))

        source_armature = _SESSION.get('source_armature')
        source_action = _SESSION.get('source_action')
        if source_armature and source_armature.name in bpy.data.objects:
            if source_action:
                _assign_action(source_armature, source_action)
                saved_slot = _SESSION.get('source_action_slot')
                if saved_slot is not None and source_armature.animation_data and hasattr(source_armature.animation_data, 'action_slot'):
                    try:
                        source_armature.animation_data.action_slot = saved_slot
                    except Exception:
                        pass
            elif source_armature.animation_data:
                try:
                    source_armature.animation_data.action = None
                except Exception:
                    pass

        try:
            bpy.context.scene.frame_set(_SESSION.get('source_frame', bpy.context.scene.frame_current))
        except Exception:
            pass

        selection_names = _SESSION.get('source_selection', [])
        active_name = _SESSION.get('source_active')
        selection = [bpy.data.objects.get(n) for n in selection_names]
        selection = [o for o in selection if o]
        active = bpy.data.objects.get(active_name) if active_name else None
        _select_only(selection, active=active)
        source_mode = _SESSION.get('source_mode', 'OBJECT')
        if active and source_mode != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode=source_mode)
            except Exception:
                pass

    if delete_scratch:
        tempdir = _SESSION.get('tempdir')
        if tempdir and os.path.isdir(tempdir):
            try:
                shutil.rmtree(tempdir)
            except Exception:
                pass

    _SESSION.clear()
    if props:
        props.workflow_state = 'NONE'
        props.smooth_iterations = 0
        props.status = ''


def _prepare_session(context, props):
    if _SESSION:
        _cleanup_preview()

    scene = context.scene
    source_armature = context.active_object
    if not _is_arp_rig(source_armature):
        raise RuntimeError("Select the Auto-Rig Pro armature before starting.")

    if not _operator_exists('arp.arp_export_fbx_panel'):
        raise RuntimeError("Auto-Rig Pro's FBX export operator is not available.")

    action = _find_action(TARGET_ACTION_NAME)
    if not action:
        raise RuntimeError(f"Required action '{TARGET_ACTION_NAME}' was not found.")

    source_meshes = _source_meshes_for_armature(source_armature)
    if not source_meshes:
        raise RuntimeError("No meshes with an Armature modifier targeting the selected rig were found.")

    _SESSION['source_armature'] = source_armature
    _SESSION['source_meshes'] = source_meshes
    _SESSION['source_visibility'] = _snapshot_visibility([source_armature] + source_meshes)
    _SESSION['source_frame'] = scene.frame_current
    _SESSION['source_selection'] = [obj.name for obj in context.selected_objects]
    _SESSION['source_active'] = context.active_object.name if context.active_object else None
    _SESSION['source_action'] = source_armature.animation_data.action if source_armature.animation_data else None
    _SESSION['source_action_slot'] = (
        getattr(source_armature.animation_data, 'action_slot', None)
        if source_armature.animation_data else None
    )
    _SESSION['source_mode'] = source_armature.mode

    _assign_action(source_armature, action)
    _, action_end = _action_frame_range(action)
    scene.frame_set(int(round(action_end)))

    tempdir = tempfile.mkdtemp(prefix='riry_arp_export_')
    scratch_path = os.path.join(tempdir, f"{source_armature.name}_basic_face.fbx")
    _SESSION['tempdir'] = tempdir
    _SESSION['scratch_path'] = scratch_path

    # Preserve every ARP scene setting we touch.
    arp_prop_names = [
        'arp_export_rig_type', 'arp_full_facial', 'arp_ge_sel_only',
        'arp_ge_sel_bones_only', 'arp_engine_type', 'arp_bake_anim',
        'arp_bake_type', 'arp_export_separate_fbx', 'arp_frame_range_type',
        'arp_export_start_frame', 'arp_export_end_frame', 'arp_export_act_name',
        'arp_simplify_fac', 'arp_ge_bake_sample', 'arp_export_use_actlist',
        'arp_bake_only_active',
    ]
    saved_scene_props = _save_scene_props(scene, arp_prop_names)

    addon_prefs = None
    old_show_popup = None
    try:
        prefs = _arp_addon_preferences(context)
        if prefs is not None and hasattr(prefs, 'show_export_popup'):
            addon_prefs = prefs
            old_show_popup = addon_prefs.show_export_popup
            addon_prefs.show_export_popup = False
    except Exception:
        pass

    action_export_flag_existed = 'arp_export' in action
    old_action_export_flag = action.get('arp_export') if action_export_flag_existed else None

    try:
        action['arp_export'] = True
        _configure_arp_for_scratch(scene, props.arp_profile, action)
        _select_only(source_meshes + [source_armature], active=source_armature)

        result = bpy.ops.arp.arp_export_fbx_panel(filepath=scratch_path)
        if 'FINISHED' not in result:
            raise RuntimeError(f"Auto-Rig Pro exporter returned {result}.")
        if not os.path.isfile(scratch_path):
            raise RuntimeError("Auto-Rig Pro reported success but the scratch FBX was not created.")
    finally:
        _restore_scene_props(scene, saved_scene_props)
        if addon_prefs is not None and old_show_popup is not None:
            try:
                addon_prefs.show_export_popup = old_show_popup
            except Exception:
                pass
        try:
            if action_export_flag_existed:
                action['arp_export'] = old_action_export_flag
            elif 'arp_export' in action:
                del action['arp_export']
        except Exception:
            pass

    preview_collection, preview_objects, new_actions, preview_armature, preview_meshes, imported_action = _import_scratch_fbx(scratch_path)
    _SESSION['preview_collection'] = preview_collection
    _SESSION['preview_objects'] = preview_objects
    _SESSION['new_actions'] = new_actions
    _SESSION['preview_armature'] = preview_armature
    _SESSION['preview_meshes'] = preview_meshes
    _SESSION['preview_action'] = imported_action

    # Hide the editable source only after the preview copy exists successfully.
    _hide_objects([source_armature] + source_meshes)

    detected_head = _detect_group_name(preview_meshes, 'head')
    detected_jaw = _detect_group_name(preview_meshes, 'jaw')
    if detected_head:
        props.head_group = detected_head
    if detected_jaw:
        props.jaw_group = detected_jaw

    if not props.head_group or not props.jaw_group:
        raise RuntimeError(
            "Could not auto-detect the exported head/jaw vertex groups. Set them in Advanced and restart."
        )

    _build_smoothing_session(props.head_group, props.jaw_group)
    props.smooth_iterations = 0
    props.workflow_state = 'SMOOTH'
    props.status = f"Scratch copy ready. {TARGET_ACTION_NAME} is active."

    _select_only([preview_armature] + preview_meshes, active=preview_armature)
    bpy.context.view_layer.update()


# -----------------------------------------------------------------------------
# Properties / UI
# -----------------------------------------------------------------------------

class RIRY_PG_ARPExport(PropertyGroup):
    workflow_state: EnumProperty(
        name="Workflow State",
        items=[
            ('NONE', "Idle", "No jaw smoothing session"),
            ('SMOOTH', "Smoothing", "Interactive smoothing preview"),
            ('EXPORT', "Export mode", "Weights confirmed or being manually tweaked"),
        ],
        default='NONE',
        options={'HIDDEN'},
    )

    arp_profile: EnumProperty(
        name="ARP Profile",
        description="Engine profile used for the temporary Auto-Rig Pro Humanoid/basic-face FBX",
        items=[
            ('CURRENT', "Current ARP engine", "Keep the currently configured ARP engine type"),
            ('UNITY', "Unity", "Use Auto-Rig Pro's Unity engine profile"),
            ('UNREAL', "Unreal Engine", "Use Auto-Rig Pro's Unreal Engine profile"),
            ('GODOT', "Godot", "Use Auto-Rig Pro's Godot engine profile"),
            ('OTHERS', "Others", "Use Auto-Rig Pro's Others engine profile"),
        ],
        default='CURRENT',
    )

    smooth_iterations: IntProperty(
        name="Smoothing Steps",
        description="Topology-aware smoothing iterations applied only to the head/jaw weight ratio inside the seam band",
        min=0,
        max=30,
        default=0,
        update=_on_smooth_iterations,
    )

    head_group: StringProperty(
        name="Head Group",
        description="Exported head vertex group name",
        default="",
    )

    jaw_group: StringProperty(
        name="Jaw Group",
        description="Exported jaw vertex group name",
        default="",
    )

    betterfbx_preset: EnumProperty(
        name="Better FBX Preset",
        description="Saved Blender operator preset for Better FBX Exporter",
        items=_betterfbx_preset_items,
    )

    last_export_path: StringProperty(
        name="Last Export",
        description="Better FBX file written by the last export; Quick Export reuses it",
        subtype='FILE_PATH',
        default="",
    )

    last_smooth_iterations: IntProperty(
        name="Quick Smoothing Steps",
        description="Seam smoothing steps Quick Export applies; updated by each normal export",
        min=0,
        max=30,
        default=0,
    )

    status: StringProperty(default="", options={'HIDDEN'})


class RIRY_OT_PrepareJawPreview(Operator):
    bl_idname = "riry.prepare_jaw_preview"
    bl_label = "Prepare Jaw Merge Preview"
    bl_description = "Export an ARP Humanoid/basic-face scratch FBX, import it, activate ACT_JawOpen, and prepare the live seam smoother"
    bl_options = {'REGISTER'}

    def execute(self, context):
        props = context.scene.riry_arp_export
        try:
            props.status = "Creating Auto-Rig Pro scratch export..."
            _prepare_session(context, props)
        except Exception as exc:
            props.status = f"Prepare failed: {exc}"
            self.report({'ERROR'}, str(exc))
            _log(traceback.format_exc())
            _cleanup_preview()
            return {'CANCELLED'}
        return {'FINISHED'}


class RIRY_OT_RebuildSeam(Operator):
    bl_idname = "riry.rebuild_jaw_seam"
    bl_label = "Rebuild Seam"
    bl_description = "Rebuild the seam mask after changing head/jaw group names"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.riry_arp_export
        try:
            _build_smoothing_session(props.head_group, props.jaw_group)
            _apply_smoothing(props.smooth_iterations)
            props.status = "Seam mask rebuilt."
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            props.status = str(exc)
            return {'CANCELLED'}


class RIRY_OT_ConfirmJawWeights(Operator):
    bl_idname = "riry.confirm_jaw_weights"
    bl_label = "Confirm"
    bl_description = "Lock the current automatic smoothing result and enter export mode"
    bl_options = {'REGISTER'}

    def execute(self, context):
        context.scene.riry_arp_export.workflow_state = 'EXPORT'
        context.scene.riry_arp_export.status = "Automatic smoothing confirmed. Ready to export."
        return {'FINISHED'}


class RIRY_OT_ManualJawTweak(Operator):
    bl_idname = "riry.manual_jaw_tweak"
    bl_label = "Manual Tweak"
    bl_description = "Enter Weight Paint with the jaw group active; the preview armature remains selected and the jaw bone is active"
    bl_options = {'REGISTER'}

    def execute(self, context):
        props = context.scene.riry_arp_export
        armature = _SESSION.get('preview_armature')
        meshes = [obj for obj in _SESSION.get('preview_meshes', []) if obj and obj.name in bpy.data.objects]
        if not armature or not meshes:
            self.report({'ERROR'}, "No active preview session.")
            return {'CANCELLED'}

        mesh = next((m for m in meshes if m.vertex_groups.get(props.jaw_group)), meshes[0])

        try:
            _safe_mode_object()
            _select_only([armature, mesh], active=mesh)

            # Blender requires the mesh, not the armature, to be the active object
            # in Weight Paint mode. Keep the armature selected and make its jaw
            # bone active so Ctrl-click/bone-driven painting works immediately.
            jaw_bone = armature.data.bones.get(props.jaw_group)
            if jaw_bone:
                for bone in armature.data.bones:
                    bone.select = False
                jaw_bone.select = True
                armature.data.bones.active = jaw_bone

            jaw_group = mesh.vertex_groups.get(props.jaw_group)
            if jaw_group:
                mesh.vertex_groups.active_index = jaw_group.index

            bpy.context.view_layer.objects.active = mesh
            bpy.ops.object.mode_set(mode='WEIGHT_PAINT')
            props.workflow_state = 'EXPORT'
            props.status = "Export mode: manual Weight Paint enabled on the jaw group."
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            props.status = f"Could not enter Weight Paint: {exc}"
            _log(traceback.format_exc())
            return {'CANCELLED'}


class RIRY_OT_CancelJawWorkflow(Operator):
    bl_idname = "riry.cancel_jaw_workflow"
    bl_label = "Cancel"
    bl_description = "Discard the scratch copy and restore the original scene"
    bl_options = {'REGISTER'}

    def execute(self, context):
        _cleanup_preview(delete_scratch=True, restore_source=True)
        self.report({'INFO'}, "Jaw smoothing preview discarded; original scene restored.")
        return {'FINISHED'}


class RIRY_OT_ExportJawFBX(Operator):
    bl_idname = "riry.export_jaw_better_fbx"
    bl_label = "Export Now"
    bl_description = "Export the preview copy using Better FBX and the selected Better FBX preset"
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.fbx", options={'HIDDEN'})

    def invoke(self, context, event):
        if not _SESSION.get('preview_armature'):
            self.report({'ERROR'}, "No active preview session.")
            return {'CANCELLED'}

        if not _operator_exists('better_export.fbx'):
            self.report({'ERROR'}, "Better FBX Importer & Exporter is not enabled.")
            return {'CANCELLED'}

        props = context.scene.riry_arp_export
        if props.last_export_path:
            self.filepath = bpy.path.abspath(props.last_export_path)
        else:
            blend_dir = bpy.path.abspath('//') if bpy.data.filepath else os.path.expanduser('~')
            armature = _SESSION.get('preview_armature')
            self.filepath = os.path.join(blend_dir, f"{armature.name}.fbx")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        props = context.scene.riry_arp_export
        filepath = bpy.path.ensure_ext(self.filepath, '.fbx')
        try:
            _safe_mode_object()
            _export_with_betterfbx(filepath, props.betterfbx_preset)
        except Exception as exc:
            props.status = f"Better FBX export failed: {exc}"
            self.report({'ERROR'}, str(exc))
            _log(traceback.format_exc())
            return {'CANCELLED'}

        props.last_export_path = filepath
        props.last_smooth_iterations = props.smooth_iterations
        _cleanup_preview(delete_scratch=True, restore_source=True)
        self.report({'INFO'}, f"Exported: {filepath}")
        return {'FINISHED'}


class RIRY_OT_QuickJawExport(Operator):
    bl_idname = "riry.quick_jaw_export"
    bl_label = "Quick Export"
    bl_description = (
        "Run the whole loop in one click: ARP scratch export, re-import, seam smoothing "
        "with the remembered step count, and Better FBX export to the last path. "
        "Manual Weight Paint tweaks are not repeated"
    )
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        props = context.scene.riry_arp_export
        return props.workflow_state == 'NONE' and bool(props.last_export_path)

    def execute(self, context):
        props = context.scene.riry_arp_export
        filepath = bpy.path.ensure_ext(bpy.path.abspath(props.last_export_path), '.fbx')
        try:
            if not _operator_exists('better_export.fbx'):
                raise RuntimeError("Better FBX Importer & Exporter is not enabled.")
            _prepare_session(context, props)
            # Apply directly so a smoothing error stops the export instead of
            # only being shown in the status line.
            _apply_smoothing(props.last_smooth_iterations)
            props.smooth_iterations = props.last_smooth_iterations
            _safe_mode_object()
            _export_with_betterfbx(filepath, props.betterfbx_preset)
        except Exception as exc:
            self.report({'ERROR'}, f"Quick Export failed: {exc}")
            _log(traceback.format_exc())
            _cleanup_preview(delete_scratch=True, restore_source=True)
            props.status = f"Quick Export failed: {exc}"
            return {'CANCELLED'}

        _cleanup_preview(delete_scratch=True, restore_source=True)
        props.status = f"Quick exported: {filepath}"
        self.report({'INFO'}, f"Exported: {filepath}")
        return {'FINISHED'}


class RIRY_PT_ARPExport(Panel):
    bl_label = "ARP Export"
    bl_idname = "RIRY_PT_arp_export"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Riry Tools"
    bl_parent_id = "RIRY_PT_workflow"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props = context.scene.riry_arp_export

        if props.workflow_state == 'NONE':
            layout.prop(props, 'arp_profile')
            layout.label(text=f"Preview action: {TARGET_ACTION_NAME}")
            layout.operator('riry.prepare_jaw_preview', icon='ARMATURE_DATA')

            quick = layout.box()
            quick.label(text="Quick Export (repeat last export)")
            quick.prop(props, 'last_export_path', text="")
            row = quick.row(align=True)
            row.prop(props, 'last_smooth_iterations', text="Steps")
            row.prop(props, 'betterfbx_preset', text="")
            quick.operator('riry.quick_jaw_export', icon='EXPORT')
            if props.status:
                layout.separator()
                layout.label(text=props.status, icon='INFO')
            return

        if props.workflow_state == 'SMOOTH':
            layout.label(text=f"Pose: {TARGET_ACTION_NAME}", icon='ACTION')
            layout.prop(props, 'smooth_iterations', slider=True)

            row = layout.row(align=True)
            row.operator('riry.confirm_jaw_weights', icon='CHECKMARK')
            row.operator('riry.manual_jaw_tweak', icon='WPAINT_HLT')

            advanced = layout.box()
            advanced.label(text="Advanced")
            advanced.prop(props, 'head_group')
            advanced.prop(props, 'jaw_group')
            advanced.operator('riry.rebuild_jaw_seam', icon='FILE_REFRESH')

            layout.separator()
            layout.operator('riry.cancel_jaw_workflow', icon='CANCEL')

        elif props.workflow_state == 'EXPORT':
            layout.label(text="Export mode", icon='CHECKMARK')
            row = layout.row()
            row.enabled = False
            row.prop(props, 'smooth_iterations', slider=True)

            layout.prop(props, 'betterfbx_preset')
            layout.operator('riry.export_jaw_better_fbx', icon='EXPORT')
            layout.operator('riry.cancel_jaw_workflow', icon='CANCEL')

        if props.status:
            layout.separator()
            box = layout.box()
            box.label(text=props.status, icon='INFO')


classes = (
    RIRY_PG_ARPExport,
    RIRY_OT_PrepareJawPreview,
    RIRY_OT_RebuildSeam,
    RIRY_OT_ConfirmJawWeights,
    RIRY_OT_ManualJawTweak,
    RIRY_OT_CancelJawWorkflow,
    RIRY_OT_ExportJawFBX,
    RIRY_OT_QuickJawExport,
    RIRY_PT_ARPExport,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.riry_arp_export = PointerProperty(type=RIRY_PG_ARPExport)


def unregister():
    if _SESSION:
        try:
            _cleanup_preview(delete_scratch=True, restore_source=True)
        except Exception:
            pass
    if hasattr(bpy.types.Scene, 'riry_arp_export'):
        del bpy.types.Scene.riry_arp_export
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass

