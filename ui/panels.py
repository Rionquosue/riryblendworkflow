import bpy


class RIRY_PT_workflow(bpy.types.Panel):
    bl_idname = "RIRY_PT_workflow"
    bl_label = "Riry Blend Workflow"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Riry Tools"

    def draw(self, context):
        layout = self.layout

        layout.label(text="Workflow modules")
        layout.operator("riry.diagnostics", icon="CHECKMARK")
        layout.operator("riry.detriangulator", icon="MESH_GRID")
        from ..updater import draw_update
        draw_update(layout)
