import bpy

from .output.operator import EU07_OT_ExportEU07M, EU07_FH_eu07m_export
from .. import icons

classes = (
    EU07_OT_ExportEU07M,
    EU07_FH_eu07m_export,
)


def menu_func_export(self, context):
    icons.get_icons()
    self.layout.operator(
        EU07_OT_ExportEU07M.bl_idname, text="[EU07] EU07M Model (.ng3d)",
        icon_value=icons.get_icon_id("sz_icon")
    )


def register():
    for c in classes:
        bpy.utils.register_class(c)

    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)

    for c in reversed(classes):
        bpy.utils.unregister_class(c)
