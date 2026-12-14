import pathlib

import bpy

from ... import eu07_tools
from ...common.utils import get_environment_path
from ...common import includes
from ...common.export_manager import ExportManager
from . import output_builders
from .. import sim_light
from .. import parameters


class T3DExporter:
    def __init__(self):
        self.objects_range = "ALL"
        self.apply_modifiers = True
        self.aggregate_includes = False
        self.embed_skins = False
        self.remove_name_suffixes = False
        self.use_generated_img_name = False
        # the submodels with their geometry; the EU07M export makes the geometry itself
        self.build_geometry = True
        self._model_objects = []
        # names of the exported lights which aren't in the units of the simulator (linked from a library, which can't be
        # changed): they go to the model as they did before them, without their power (HotspotPower), radius and shadows
        self.legacy_lights = []

    def export_to_file(self, filepath):
        export_manager = ExportManager(bpy.context.scene.eu07_includes, self.aggregate_includes)
        export_manager.create_buffers()
        export_manager.create_outputs(eu07_tools.t3d.T3DOutput)

        # every spot light goes in the units of the simulator, also one no update of the scene has put in them yet (a script)
        sim_light.adopt_new_lights()

        objects_to_export = list(self._get_objects())
        # the geometry of the model, which shadows its lights or not (ShadeSelf)
        self._model_objects = [obj for obj in objects_to_export if obj.t3d_properties.is_mesh]

        already_written_includes = set()

        for obj in objects_to_export:
            if len(obj.material_slots) <= 1: # TODO: Get by unique materials
                submodels = self._create_submodel(obj)
            else:
                submodels = self._create_submodels_from_multimaterial(obj)
            if not submodels:
                continue

            if not self.aggregate_includes and (obj.eu07_include_identifier != includes.MASTER_IDENTIFIER):
                if obj.eu07_include_identifier not in already_written_includes:
                    include = includes.get_include_by_identifier(obj.eu07_include_identifier)
                    include_element = eu07_tools.t3d.create_include(include.file_path, include.parameters.split())

                    export_manager.master_output.dump_element(include_element)

                    already_written_includes.add(obj.eu07_include_identifier)

            identifier = includes.MASTER_IDENTIFIER if self.aggregate_includes else obj.eu07_include_identifier

            if not self.aggregate_includes:
                # the names as written in the file of the object, with its parameters
                parameters.apply_name_templates(submodels, obj)
            elif obj.eu07_include_identifier != includes.MASTER_IDENTIFIER:
                # written into the main file: the parameters of the included one get the values of its include
                include = includes.get_include_by_identifier(obj.eu07_include_identifier)
                if include is not None:
                    for submodel in submodels:
                        parameters.resolve_submodel(submodel, include.parameters.split())

            output = export_manager.get_output(identifier)

            if output:
                output.dump_from_iterable(submodels)

        # HACK: To make external-environment export possible, we need to do this...
        try:
            environment_path = get_environment_path()
        except ValueError:
            environment_path = pathlib.Path(filepath).parent

        export_manager.flush_buffers_to_files(environment_path, filepath)

    def _get_objects(self):
        # context.scene.objects is bpy_prop_collection,
        # but all context.*_objects are sequences,
        # hence we're using context.editable_object to simplify the root check
        objects = bpy.context.editable_objects
        if self.objects_range == "SELECTION":
            objects = bpy.context.selected_objects
        elif self.objects_range == "VISIBLE":
            objects = bpy.context.visible_objects
        elif self.objects_range == "ACTIVE_COLLECTION":
            objects = bpy.context.collection.objects

        for obj in objects:
            is_root = (obj.parent not in objects)

            if is_root:
                yield obj
                for child in obj.children_recursive:
                    yield child

    def _create_submodel(self, obj):
        builder = output_builders.get_builder(obj)
        if not builder:
            return None

        builder.set_name(remove_name_suffixes=self.remove_name_suffixes)
        builder.set_parent_name(remove_name_suffixes=self.remove_name_suffixes)
        builder.set_diffuse_color()
        builder.set_anim()
        builder.set_selfillum()
        builder.set_max_distance()
        builder.set_min_distance()
        builder.set_transform()

        submodel_type = builder.submodel.type

        if submodel_type == "Mesh":
            builder.set_ambient_color()
            builder.set_specular_color()
            builder.set_wire()
            builder.set_wire_size()
            builder.set_opacity()
            builder.set_map(embed_skins=self.embed_skins, use_generated_img_name=self.use_generated_img_name)
            if self.build_geometry:
                builder.set_geometry(apply_modifiers=self.apply_modifiers)
        elif submodel_type == "FreeSpotLight":
            if not sim_light.is_simulator_light(obj.data):
                self.legacy_lights.append(obj.name)
            builder.set_near_atten_start()
            builder.set_near_atten_end()
            builder.set_use_near_atten()
            builder.set_far_atten_decay_type()
            builder.set_far_decay_radius()
            builder.set_falloff_angle()
            builder.set_hotspot_angle()
            builder.set_hotspot_power()
            builder.set_radius()
            builder.set_soft_falloff()
            builder.set_cast_shadows()
            builder.set_shade_self(self._model_objects)
            builder.set_light_only()
        elif submodel_type == "Stars":
            builder.set_points()

        return [builder.submodel]

    def _create_submodels_from_multimaterial(self, obj):
        submodels = []

        for material_slot in obj.material_slots:
            is_main = material_slot.slot_index == 0

            builder = output_builders.MeshOutputBuilder(obj)

            if is_main:
                builder.set_name(remove_name_suffixes=self.remove_name_suffixes)
                builder.set_parent_name()
                builder.set_anim()
                builder.set_max_distance()
                builder.set_min_distance()
                builder.set_transform()

            else:
                builder.set_name(
                    name=f"{obj.name}_part{material_slot.slot_index}"
                )
                builder.set_parent_name(override=obj.name, remove_name_suffixes=self.remove_name_suffixes)
                builder.set_anim(override='false')
                builder.set_max_distance(override=-1) # TODO: Kill magic number?
                builder.set_min_distance(override=0)

            builder.set_ambient_color()
            builder.set_diffuse_color()
            builder.set_specular_color()
            builder.set_selfillum()
            builder.set_wire()
            builder.set_wire_size()
            builder.set_opacity() # TODO: May be problematic, find a good way to handle proper value
            builder.set_map(
                slot_index=material_slot.slot_index,
                embed_skins=self.embed_skins,
                use_generated_img_name=self.use_generated_img_name
            )
            if self.build_geometry:
                builder.set_geometry(
                    material_index=material_slot.slot_index,
                    apply_modifiers=self.apply_modifiers
                )

            submodels.append(builder.submodel)

        return submodels