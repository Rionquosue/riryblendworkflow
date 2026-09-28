import bpy

from .panels import RIRY_PT_workflow

_CLASSES = (
    RIRY_PT_workflow,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
