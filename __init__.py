bl_info = {
    "name": "Riry Blend Workflow",
    "author": "Riry",
    "version": (0, 2, 0),
    "blender": (4, 5, 0),
    "location": "View3D > Sidebar > Riry Tools",
    "description": "Workflow tools for Blender, Auto-Rig Pro, export, and animation cleanup",
    "category": "3D View",
}

from . import arpexport, operators, ui

_MODULES = (
    operators,
    arpexport,
    ui,
)


def register():
    for module in _MODULES:
        module.register()


def unregister():
    for module in reversed(_MODULES):
        module.unregister()
