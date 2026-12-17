bl_info = {
    "name": "Riry Blend Workflow",
    "author": "Riry",
    "version": (0, 4, 2),
    "blender": (4, 5, 0),
    "location": "View3D > Sidebar > Riry Tools",
    "description": "Workflow tools for Blender, Auto-Rig Pro, export, and animation cleanup",
    "category": "3D View",
}

from . import arpexport, blendshapes, operators, riry_arp_generate, riry_make_blank_actions, riry_name_lists, ui, updater

_MODULES = (
    operators,
    updater,
    ui,
    arpexport,
    riry_make_blank_actions,
    blendshapes,
    riry_name_lists,
    riry_arp_generate,
)


def register():
    for module in _MODULES:
        module.register()


def unregister():
    for module in reversed(_MODULES):
        module.unregister()
