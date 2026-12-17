import subprocess
import sys
import tempfile
from pathlib import Path

import bpy

from . import bl_info

_status = ""
_pending = None


def _finish():
    global _pending, _status
    process, directory = _pending
    if process.poll() is None:
        return 0.5
    _pending = None
    try:
        _status = (Path(directory.name) / "status").read_text(encoding="utf8")
    except OSError:
        _status = "Update failed"
    finally:
        directory.cleanup()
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
        directory = tempfile.TemporaryDirectory()
        command = [
            sys.executable, "-I", str(Path(__file__).with_name("release_update.py")),
            directory.name, bpy.app.binary_path, __package__.split(".")[1],
            ".".join(map(str, bl_info["version"])), ".".join(map(str, bpy.app.version)),
        ]
        try:
            process = subprocess.Popen(command)
        except OSError:
            directory.cleanup()
            _status = "Could not start updater"
            return
        _pending = process, directory
        _status = "Checking latest release..."
        bpy.app.timers.register(_finish, first_interval=0.5, persistent=True)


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
