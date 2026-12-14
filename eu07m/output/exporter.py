""" The export of the scene to an EU07M model (.ng3d): the submodels the T3D export makes (the same names, materials,
replaceable skins, transforms and units), the armatures with their bones as nodes and the meshes they deform skinned, and
the actions as animation clips, sampled frame by frame (so the constraints, the drivers and the IK go in baked).

The model is built by eu07_tools.eu07m.ModelBuilder, which does what the simulator does to a T3D model as it loads it
(the turn of the axes, the flags, the order of the children); this module only reads the scene. """

import math

import bmesh
import bpy

from ... import eu07_tools
from ...eu07_tools.eu07m.builder import SourceNode, SourceSkin, SourceClip
from ...common import includes
from ...t3d.output.exporter import T3DExporter
from ...t3d import sim_light, parameters

ROUNDING = 5  # the decimals of the T3D export, which merges the vertices equal to them


def matrix_rows(matrix):
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def _column_major_rows(transform):
    """ The rows of the matrix of a T3D submodel, whose transform lists it by columns """
    return [[float(transform[col * 4 + row]) for col in range(4)] for row in range(4)]


def action_fcurves(action, slot=None):
    """ The F-curves of the action (of its slot, when given), layered actions and the older ones alike """
    curves = []
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                if slot is None or bag.slot == slot:
                    curves.extend(bag.fcurves)
    if not curves and hasattr(action, "fcurves"):
        curves.extend(action.fcurves)
    return curves


class EU07MExporter:
    def __init__(self):
        self.objects_range = "ALL"
        self.apply_modifiers = True
        self.embed_skins = False
        self.remove_name_suffixes = False
        self.export_clips = True
        self.warnings = []
        self.legacy_lights = []
        self.stats = {}

    # -----------------------------------------------------------------------------------------------------------------

    def export_to_file(self, filepath):
        model = self.build_model()
        data = eu07_tools.eu07m.write(model)
        with open(filepath, "wb") as file:
            file.write(data)
        self.stats = {"nodes": len(model.nodes), "vertices": model.vertex_count, "clips": len(model.clips),
                      "skins": len(model.skins), "bytes": len(data)}
        return model

    def build_model(self):
        scene = bpy.context.scene
        sim_light.adopt_new_lights()

        t3d = T3DExporter()
        t3d.objects_range = self.objects_range
        t3d.apply_modifiers = self.apply_modifiers
        t3d.aggregate_includes = True
        t3d.embed_skins = self.embed_skins
        t3d.remove_name_suffixes = self.remove_name_suffixes
        t3d.build_geometry = False

        objects = []
        for obj in t3d._get_objects():
            if obj not in objects:
                objects.append(obj)
        t3d._model_objects = [obj for obj in objects if obj.t3d_properties.is_mesh]
        armatures = [obj for obj in objects if obj.type == 'ARMATURE']

        builder = eu07_tools.eu07m.ModelBuilder()
        builder.source_path = bpy.data.filepath or "untitled.blend"
        builder.tool = "eu07_bl_addons: EU07M export"

        # the bind pose of the skins is the rest pose of the armatures
        positions = {arm: arm.data.pose_position for arm in armatures}
        try:
            for arm in armatures:
                arm.data.pose_position = 'REST'
            bpy.context.view_layer.update()
            self._nodes = {}  # object -> its main SourceNode
            self._bones = {}  # (armature, bone name) -> SourceNode
            self._parts = {}  # SourceNode -> (object, material index)
            for obj in objects:
                self._object_nodes(t3d, obj, builder)
            for arm in armatures:
                self._bone_nodes(arm)
            for obj in objects:
                self._attach(obj, builder)
            for node, (obj, material_index) in self._parts.items():
                self._geometry(node, obj, material_index)
        finally:
            for arm, position in positions.items():
                arm.data.pose_position = position
            bpy.context.view_layer.update()

        self.legacy_lights = t3d.legacy_lights
        if self.export_clips:
            for clip in self._clips(objects):
                builder.clips.append(clip)
        model = builder.build()
        self.warnings.extend(builder.warnings)
        return model

    # -----------------------------------------------------------------------------------------------------------------
    # the nodes

    def _object_nodes(self, t3d, obj, builder):
        if len(obj.material_slots) <= 1:
            submodels = t3d._create_submodel(obj)
        else:
            submodels = t3d._create_submodels_from_multimaterial(obj)
        if not submodels:
            return
        if obj.eu07_include_identifier != includes.MASTER_IDENTIFIER:
            include = includes.get_include_by_identifier(obj.eu07_include_identifier)
            if include is not None:
                # the names and the transforms the parameters of the include give, as the simulator substitutes them
                for submodel in submodels:
                    parameters.resolve_submodel(submodel, include.parameters.split())
        main = None
        for slot, submodel in enumerate(submodels):
            node = self._source_node(submodel)
            if main is None:
                main = node
                node.matrix = _column_major_rows(submodel.transform)
                node.blender_object = obj
            else:
                # the parts of the other materials hang on the first one, with no transform of their own
                node.parent = main
                main.children.append(node)
            if submodel.type == "Mesh" and obj.t3d_properties.is_mesh:
                self._parts[node] = (obj, slot if len(submodels) > 1 else None)
        self._nodes[obj] = main

    def _source_node(self, submodel):
        kind = {"Mesh": "mesh", "FreeSpotLight": "light", "Stars": "stars"}[submodel.type]
        node = SourceNode(submodel.name, kind)
        node.anim = str(submodel.anim)
        node.diffuse = tuple(submodel.diffuse_color)
        node.selfillum = float(submodel.selfillum)
        node.max_distance = float(submodel.max_distance)
        node.min_distance = float(submodel.min_distance)
        if kind == "mesh":
            node.ambient = tuple(submodel.ambient_color)
            node.specular = tuple(submodel.specular_color)
            node.opacity = float(submodel.opacity)
            node.map = str(submodel.map)
        elif kind == "light":
            for field in ("near_atten_start", "near_atten_end", "use_near_atten", "far_atten_decay_type",
                          "far_decay_radius", "falloff_angle", "hotspot_angle", "hotspot_power", "radius",
                          "shade_self", "cast_shadows", "soft_falloff", "light_only"):
                setattr(node, field, getattr(submodel, field))
        elif kind == "stars":
            node.stars = [(tuple(star.location), star.bin_color) for star in submodel.stars]
        return node

    def _bone_nodes(self, arm):
        node = self._nodes.get(arm)
        if node is None:
            return
        for bone in arm.data.bones:
            joint = SourceNode(bone.name, "joint")
            joint.blender_object = arm
            joint.blender_bone = bone.name
            joint.matrix = self._bone_local(arm, bone.name)
            self._bones[(arm, bone.name)] = joint
        # the bones first among the children of the armature, the root bones in their order
        for bone in arm.data.bones:
            joint = self._bones[(arm, bone.name)]
            parent = self._bones[(arm, bone.parent.name)] if bone.parent else node
            joint.parent = parent
            parent.children.append(joint)

    @staticmethod
    def _bone_local(arm, name):
        """ The posed transform of the bone relative to its parent bone (or to the armature) """
        pose_bone = arm.pose.bones[name]
        if pose_bone.parent is None:
            return matrix_rows(pose_bone.matrix)
        return matrix_rows(pose_bone.parent.matrix.inverted_safe() @ pose_bone.matrix)

    def _parent_of(self, obj):
        """ The node the object hangs on, and whether its transform is the one of the T3D (relative to that node) """
        parent = obj.parent
        while parent is not None and parent not in self._nodes:
            parent = parent.parent
        if parent is None:
            return None, obj.parent is None
        if obj.parent_type == 'BONE' and obj.parent_bone and (parent, obj.parent_bone) in self._bones:
            return self._bones[(parent, obj.parent_bone)], False
        return self._nodes[parent], parent is obj.parent

    def _attach(self, obj, builder):
        node = self._nodes.get(obj)
        if node is None:
            return
        parent, own_matrix = self._parent_of(obj)
        if not own_matrix:
            node.matrix = self._relative(obj.matrix_world, parent)
        if parent is None:
            builder.add_root(node)
        else:
            node.parent = parent
            # the bones were put first under the armature
            parent.children.append(node)

    def _world(self, node):
        """ The transform of the node in the scene, as Blender has it now """
        if getattr(node, "blender_bone", None):
            return node.blender_object.matrix_world @ node.blender_object.pose.bones[node.blender_bone].matrix
        return node.blender_object.matrix_world

    def _relative(self, world, parent):
        if parent is None:
            return matrix_rows(world)
        return matrix_rows(self._world(parent).inverted_safe() @ world)

    # -----------------------------------------------------------------------------------------------------------------
    # the geometry

    def _skin_of(self, obj):
        """ The skin of the mesh deformed by an exported armature, with the group of each joint """
        for modifier in obj.modifiers:
            if modifier.type != 'ARMATURE' or not modifier.show_viewport or modifier.object is None:
                continue
            arm = modifier.object
            root = self._nodes.get(arm)
            if root is None:
                continue
            skin = getattr(self, "_skins", {}).get(arm)
            if skin is None:
                joints = [root] + [self._bones[(arm, bone.name)] for bone in arm.data.bones if bone.use_deform]
                skin = SourceSkin(root, joints)
                self._skins = getattr(self, "_skins", {})
                self._skins[arm] = skin
            return skin
        return None

    def _geometry(self, node, obj, material_index):
        skin = self._skin_of(obj) if obj.type == 'MESH' else None
        joint_of_group = {}
        if skin is not None:
            joints = {joint.name: index for index, joint in enumerate(skin.joints) if index > 0}
            joint_of_group = {group.index: joints[group.name] for group in obj.vertex_groups if group.name in joints}

        evaluated = obj
        if self.apply_modifiers:
            evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        try:
            mesh = evaluated.to_mesh()
        except RuntimeError:
            return
        if mesh is None:
            return
        try:
            bm = bmesh.new()
            bm.from_mesh(mesh)
            bmesh.ops.triangulate(bm, faces=bm.faces)
            bm.to_mesh(mesh)
            bm.free()

            uv_layer = mesh.uv_layers.active or mesh.uv_layers.new()
            uv_data = uv_layer.data
            try:
                mesh.calc_tangents(uvmap=uv_layer.name)
            except RuntimeError:
                return
            corner_normals = mesh.corner_normals
            mesh_vertices = mesh.vertices
            loops = mesh.loops

            unique = {}
            vertices = []
            weights = []
            indices = []
            for poly in mesh.polygons:
                if material_index is not None and poly.material_index != material_index:
                    continue
                for loop_index in poly.loop_indices:
                    loop = loops[loop_index]
                    vertex_index = loop.vertex_index
                    position = tuple(round(v, ROUNDING) for v in mesh_vertices[vertex_index].co)
                    normal = tuple(round(v, ROUNDING) for v in corner_normals[loop_index].vector)
                    uv = tuple(round(v, ROUNDING) for v in uv_data[loop_index].uv)
                    tangent = tuple(round(v, ROUNDING) for v in loop.tangent)
                    sign = -1.0 if loop.bitangent_sign < 0.0 else 1.0
                    key = (position, normal, uv, tangent, sign, vertex_index if skin is not None else 0)
                    index = unique.get(key)
                    if index is None:
                        index = unique[key] = len(vertices)
                        vertices.append((position, normal, uv, tangent, sign))
                        if skin is not None:
                            weights.append([(joint_of_group[g.group], g.weight)
                                            for g in mesh_vertices[vertex_index].groups if g.group in joint_of_group])
                    indices.append(index)
        finally:
            evaluated.to_mesh_clear()

        node.vertices = vertices
        node.indices = indices
        if skin is not None and vertices:
            node.skin = skin
            node.weights = weights

    # -----------------------------------------------------------------------------------------------------------------
    # the clips

    def _animated(self, objects):
        """ The actions of the objects, each with the objects it moves and their slots """
        actions = {}
        for obj in objects:
            data = obj.animation_data
            if data is None:
                continue
            if data.action is not None:
                actions.setdefault(data.action, {})[obj] = getattr(data, "action_slot", None)
            for track in data.nla_tracks:
                for strip in track.strips:
                    if strip.action is not None:
                        actions.setdefault(strip.action, {}).setdefault(obj, getattr(strip, "action_slot", None))
        return actions

    def _clips(self, objects):
        scene = bpy.context.scene
        actions = self._animated(objects)
        if not actions:
            return []
        fps = scene.render.fps / scene.render.fps_base
        frame = scene.frame_current
        subframe = scene.frame_subframe
        animated = [obj for obj in objects if obj.animation_data is not None]
        saved = {obj: (obj.animation_data.action, getattr(obj.animation_data, "action_slot", None),
                       obj.animation_data.use_nla) for obj in animated}
        nodes = [node for node in list(self._nodes.values()) + list(self._bones.values())]
        clips = []
        try:
            for action, users in sorted(actions.items(), key=lambda item: item[0].name):
                # the scene as the model has it, then the action alone on the objects it moves
                self._restore(saved, frame, subframe)
                for obj in animated:
                    data = obj.animation_data
                    data.use_nla = False
                    if obj in users:
                        data.action = action
                        slot = users[obj]
                        if slot is not None and hasattr(data, "action_slot"):
                            try:
                                data.action_slot = slot
                            except (TypeError, RuntimeError):
                                pass
                    else:
                        data.action = None
                clips.append(self._sample(action, users, nodes, fps))
        finally:
            self._restore(saved, frame, subframe)
        return clips

    @staticmethod
    def _restore(saved, frame, subframe):
        for obj, (action, slot, use_nla) in saved.items():
            data = obj.animation_data
            data.action = action
            if action is not None and slot is not None and hasattr(data, "action_slot"):
                try:
                    data.action_slot = slot
                except (TypeError, RuntimeError):
                    pass
            data.use_nla = use_nla
        bpy.context.scene.frame_set(frame, subframe=subframe)

    def _sample(self, action, users, nodes, fps):
        start, end = (float(v) for v in action.frame_range)
        curves = [curve for obj, slot in users.items() for curve in action_fcurves(action, slot)]
        loop = bool(getattr(action, "use_cyclic", False)) or any(
            modifier.type == 'CYCLES' for curve in curves for modifier in curve.modifiers)
        step = bool(curves) and all(point.interpolation == 'CONSTANT' for curve in curves
                                    for point in curve.keyframe_points)
        if step:
            frames = sorted({point.co[0] for curve in curves for point in curve.keyframe_points
                             if start <= point.co[0] <= end} | {start})
        else:
            count = max(1, int(math.ceil(end - start - 1e-6)))
            frames = [start + (end - start) * idx / count for idx in range(count + 1)] if end > start else [start]
        clip = SourceClip(action.name, (end - start) / fps, [(f - start) / fps for f in frames], loop=loop,
                          autoplay=bool(action.get("eu07_autoplay", False)), step=step)
        for node in nodes:
            clip.samples[node] = []
        scene = bpy.context.scene
        for f in frames:
            whole = int(math.floor(f))
            scene.frame_set(whole, subframe=f - whole)
            for node in nodes:
                clip.samples[node].append(self._local(node))
        return clip

    def _local(self, node):
        """ The transform of the node relative to its parent node at the frame shown """
        if getattr(node, "blender_bone", None):
            return self._bone_local(node.blender_object, node.blender_bone)
        return self._relative(node.blender_object.matrix_world, node.parent)
