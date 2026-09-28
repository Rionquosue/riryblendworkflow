import bpy


class RIRY_OT_diagnostics(bpy.types.Operator):
    """Verify that the Riry Blend Workflow add-on is registered."""

    bl_idname = "riry.diagnostics"
    bl_label = "Check Riry Workflow"
    bl_description = "Verify that the Riry Blend Workflow add-on loaded correctly"
    bl_options = {"REGISTER"}

    def execute(self, context):
        self.report({"INFO"}, "Riry Blend Workflow is loaded")
        return {"FINISHED"}
