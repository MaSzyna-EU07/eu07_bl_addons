import bpy
from bpy_extras.io_utils import ExportHelper

from .exporter import EU07MExporter


class EU07_OT_ExportEU07M(bpy.types.Operator, ExportHelper):
    """Export the scene to an EU07M model (.ng3d), with its skins and animation clips"""
    bl_idname = "export_scene.eu07m"
    bl_label = "Export EU07M"
    filename_ext = ".ng3d"

    filter_glob: bpy.props.StringProperty(
        default="*.ng3d",
        options={'HIDDEN'}
    )
    objects_range: bpy.props.EnumProperty(
        name="Export range",
        items=[
            ("ALL", "All Objects", "Export all objects from scene"),
            ("SELECTION", "Selected Objects", "Export only selected objects"),
            ("VISIBLE", "Visible Objects", "Export only visible objects"),
            ("ACTIVE_COLLECTION", "Active Collection", "Export objects from active collection"),
        ]
    )
    apply_modifiers: bpy.props.BoolProperty(
        name="Apply modifiers",
        default=True,
        description="Export mesh_data with applied modifiers"
    )
    embed_skins: bpy.props.BoolProperty(
        name="Embed skins",
        default=False,
        description="Export material paths instead replaceable skins identifiers",
        options={'HIDDEN'}
    )
    remove_name_suffixes: bpy.props.BoolProperty(
        name="Remove name suffixes",
        default=False,
        description="Remove .00x suffixes from object names",
    )
    export_clips: bpy.props.BoolProperty(
        name="Animation clips",
        default=True,
        description=(
            "Every action of the exported objects (active or in their NLA tracks) as an animation clip of its name, "
            "sampled frame by frame with the constraints and the drivers"
        ),
    )

    def execute(self, context):
        exporter = EU07MExporter()
        exporter.objects_range = self.objects_range
        exporter.apply_modifiers = self.apply_modifiers
        exporter.embed_skins = self.embed_skins
        exporter.remove_name_suffixes = self.remove_name_suffixes
        exporter.export_clips = self.export_clips

        exporter.export_to_file(self.filepath)

        for warning in exporter.warnings:
            self.report({'WARNING'}, warning)
        if exporter.legacy_lights:
            self.report(
                {'WARNING'},
                f"{len(exporter.legacy_lights)} light(s) exported without HotspotPower, radius and shadows, not being in "
                f"the units of the simulator (linked from a library): "
                + ", ".join(exporter.legacy_lights[:10]) + (" ..." if len(exporter.legacy_lights) > 10 else "")
            )
        stats = exporter.stats
        self.report(
            {'INFO'},
            f"EU07M: {stats['nodes']} nodes, {stats['vertices']} vertices, {stats['skins']} skins, "
            f"{stats['clips']} clips, {stats['bytes']} bytes"
        )
        return {'FINISHED'}


class EU07_FH_eu07m_export(bpy.types.FileHandler):
    bl_idname = "EU07_FH_eu07m_export"
    bl_label = "File handler for EU07M model export"
    bl_export_operator = EU07_OT_ExportEU07M.bl_idname
    bl_file_extensions = ".ng3d"
