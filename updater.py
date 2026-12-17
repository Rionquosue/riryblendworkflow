import queue
import tempfile
import threading
from pathlib import Path

import bpy

from . import bl_info, release_update

_status = ""
_pending = None


def _fetch(out, installed, blender):
    # Network and ZIP work only. All Blender API calls stay on the main thread.
    try:
        out.put(release_update.download(installed, blender))
    except ValueError as exc:
        out.put(str(exc))
    except Exception:
        out.put("Could not retrieve or verify release")


def _finish():
    global _pending, _status
    try:
        result = _pending.get_nowait()
    except queue.Empty:
        return 0.25
    _pending = None
    if isinstance(result, str):
        _status = result
    elif result is None:
        _status = "Already up to date"
    elif not bpy.app.online_access:
        _status = "Blender online access disabled"
    else:
        name, data = result
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / name
                path.write_bytes(data)
                # Use the existing local repository so Blender handles reloading.
                status = bpy.ops.extensions.package_install_files(
                    filepath=str(path), repo=__package__.split(".")[1],
                    overwrite=True, enable_on_install=True)
                _status = "Updated" if "FINISHED" in status else "Update cancelled"
        except (RuntimeError, OSError, TypeError):
            _status = "Extension installation failed"
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return None


def _start():
    global _pending, _status
    if _pending is not None:
        return
    if not bpy.app.online_access:
        _status = "Blender online access disabled"
    elif not __package__.startswith("bl_ext."):
        _status = "Install as a Blender extension first"
    else:
        _status = "Checking latest release..."
        _pending = queue.Queue()
        threading.Thread(target=_fetch, daemon=True,
                         args=(_pending, bl_info["version"], bpy.app.version)).start()
        bpy.app.timers.register(_finish, first_interval=0.25, persistent=True)


class RIRY_OT_update(bpy.types.Operator):
    bl_idname = "riry.update"
    bl_label = "Update to Latest Release"
    bl_description = "Check GitHub and install a newer stable Riry Blend Workflow release"

    @classmethod
    def poll(cls, context):
        return _pending is None

    def execute(self, context):
        _start()
        return {"FINISHED"}


class RIRY_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    auto_update: bpy.props.BoolProperty(
        name="Auto-update on startup",
        description="Install newer stable GitHub releases when Blender starts",
        default=False,
    )

    def draw(self, context):
        self.layout.prop(self, "auto_update")
        self.layout.label(text="Private releases require RIRY_GITHUB_TOKEN (Contents read access)")
        draw_update(self.layout)


def draw_update(layout):
    layout.operator("riry.update", icon="FILE_REFRESH")
    if _status:
        layout.label(text=_status)


def _startup():
    addon = bpy.context.preferences.addons.get(__package__)
    if addon and addon.preferences.auto_update:
        _start()


def register():
    bpy.utils.register_class(RIRY_Preferences)
    bpy.utils.register_class(RIRY_OT_update)
    if not bpy.app.background:
        bpy.app.timers.register(_startup, first_interval=5, persistent=True)


def unregister():
    global _pending
    for callback in (_startup, _finish):
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)
    _pending = None
    bpy.utils.unregister_class(RIRY_OT_update)
    bpy.utils.unregister_class(RIRY_Preferences)
