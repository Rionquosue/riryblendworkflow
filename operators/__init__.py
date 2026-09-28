import bpy

from .diagnostics import RIRY_OT_diagnostics

_CLASSES = (
    RIRY_OT_diagnostics,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
