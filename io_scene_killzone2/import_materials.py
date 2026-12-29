"""Blender image and preview-material creation for decoded KZ2 resources."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import bpy

from .kz2_assets.core import CoreObject, CoreReference
from .kz2_assets.decoder import CoreDecoder
from .kz2_assets.errors import Kz2AssetError
from .kz2_assets.level import TextureOverride, VariableOverride
from .kz2_assets.materials import (
    NEW_SUN_SKY_SHADER_ID,
    blender_lightmap_uv_mapping,
)
from .kz2_assets.model import (
    BlendMode,
    RenderEffect,
    RenderTechnique,
    ShaderResource,
    Texture,
    TextureColorSpace,
    TextureFormat,
    TextureType,
)
from .kz2_assets.resolver import ResolvedResource, ResourceResolver
from .kz2_assets.shader_analysis import (
    LIGHTMAP_SAMPLER,
    ShaderAnalysis,
    analyze_shader,
)
from .kz2_assets.textures import decode_texture_surface
from .material_graph import KZ2_VERTEX_COLOR_ATTRIBUTE, MaterialGraph
from .new_sun_sky import SKY_SAMPLERS, build_new_sun_sky


LIGHTMAP_SCALE_PROPERTY = "kz2_lightmap_scale"
LIGHTMAP_OFFSET_PROPERTY = "kz2_lightmap_offset"


@dataclass(slots=True)
class MaterialBuilderCache:
    images: dict[tuple[str, int, bool], bpy.types.Image | None] = field(
        default_factory=dict
    )
    materials: dict[
        tuple[str, int, int, bool],
        bpy.types.Material,
    ] = field(default_factory=dict)
    override_materials: dict[
        tuple[object, ...],
        bpy.types.Material,
    ] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MaterialOverride:
    """A shared material, and the values one object has to supply to it."""

    material: bpy.types.Material
    #: Blender scale and offset of the object's rectangle in the lightmap.
    lightmap_uv: tuple[float, float, float, float] | None = None

    def assign_properties(self, obj: bpy.types.Object) -> None:
        if self.lightmap_uv is None:
            return
        scale_u, scale_v, offset_u, offset_v = self.lightmap_uv
        obj[LIGHTMAP_SCALE_PROPERTY] = (scale_u, scale_v, 1.0)
        obj[LIGHTMAP_OFFSET_PROPERTY] = (offset_u, offset_v, 0.0)


@dataclass(slots=True)
class MaterialBuilder:
    decoder: CoreDecoder
    warnings: list[str]
    external_resolver: ResourceResolver | None = None
    flip_uv_v: bool = True
    cache: MaterialBuilderCache = field(default_factory=MaterialBuilderCache)
    images_created: int = 0
    materials_created: int = 0
    _warned: set[str] = field(default_factory=set)

    def assign(
        self,
        obj: bpy.types.Object,
        reference: CoreReference,
        *,
        technique_index: int = 0,
    ) -> None:
        material = self.material_for(reference, technique_index=technique_index)
        if material is not None:
            obj.data.materials.append(material)

    def material_for(
        self,
        reference: CoreReference,
        *,
        technique_index: int = 0,
        decoder: CoreDecoder | None = None,
    ) -> bpy.types.Material | None:
        source_decoder = decoder or self.decoder
        resolved = self._resolve_resource(
            reference,
            source_decoder,
            expected_type="RenderEffectResource",
        )
        if resolved is None:
            return None
        key = (
            resolved.decoder.core.source,
            resolved.record.index,
            technique_index,
            self.flip_uv_v,
        )
        existing = self.cache.materials.get(key)
        if existing is not None:
            return existing

        record = resolved.record
        decoded = resolved.value
        if not isinstance(decoded, RenderEffect):
            self._warn_once(
                f"{record.type_name} {record.display_id} is not a decoded render effect"
            )
            return None
        if not decoded.techniques:
            self._warn_once(f"Render effect {record.display_id} has no techniques")
            return None
        if not 0 <= technique_index < len(decoded.techniques):
            self._warn_once(
                f"Render effect {record.display_id} has no technique {technique_index}"
            )
            return None

        material = self._create_material(
            record,
            decoded,
            decoded.techniques[technique_index],
            technique_index,
            resolved.decoder,
        )
        self.cache.materials[key] = material
        self.materials_created += 1
        return material

    def material_with_overrides(
        self,
        reference: CoreReference,
        texture_overrides: tuple[TextureOverride, ...],
        variable_overrides: tuple[VariableOverride, ...],
        *,
        instance_key: int,
        technique_index: int = 0,
        decoder: CoreDecoder | None = None,
    ) -> MaterialOverride | None:
        """Return the material of one placed instance.

        Levels give every instance its own rectangle in a few shared lightmap
        textures. The rectangle is therefore stored on the object, and only
        the other overrides need a material of their own.
        """

        source_decoder = decoder or self.decoder
        base = self.material_for(
            reference,
            technique_index=technique_index,
            decoder=source_decoder,
        )
        if base is None:
            return None

        prepared_texture_overrides = []
        texture_signature = []
        for texture_override in texture_overrides:
            resolved = self._resolve_texture(texture_override.texture)
            image = self._image_for(resolved) if resolved is not None else None
            prepared_texture_overrides.append((texture_override, image))
            texture_signature.append(
                (
                    texture_override.sampler,
                    0 if image is None else image.as_pointer(),
                    texture_override.mip_bias_bits,
                    texture_override.packed_sampler_state,
                )
            )
        lightmap_uv = None
        material_variables = []
        mapping_node = base.node_tree.nodes.get("KZ2_LMUVShift")
        for variable_override in variable_overrides:
            if (
                mapping_node is not None
                and variable_override.variable == "LMUVShift"
                and variable_override.variable_type == 4
            ):
                location, scale = blender_lightmap_uv_mapping(
                    struct.unpack(">4f", variable_override.raw_value),
                    flip_v=self.flip_uv_v,
                )
                lightmap_uv = (*scale[:2], *location[:2])
            else:
                material_variables.append(variable_override)
        key = (
            base.as_pointer(),
            tuple(texture_signature),
            tuple(
                (item.variable, item.variable_type, item.raw_value)
                for item in material_variables
            ),
            lightmap_uv is not None,
        )
        existing = self.cache.override_materials.get(key)
        if existing is not None:
            existing["kz2_instance_override_use_count"] = (
                int(existing["kz2_instance_override_use_count"]) + 1
            )
            return MaterialOverride(existing, lightmap_uv)

        material = base.copy()
        material.name = f"{base.name}_I{instance_key:05d}"
        material["kz2_instance_override"] = instance_key
        material["kz2_instance_override_shared"] = True
        material["kz2_instance_override_use_count"] = 1
        nodes = material.node_tree.nodes if material.node_tree is not None else ()
        for texture_override, image in prepared_texture_overrides:
            for node in nodes:
                if (
                    node.bl_idname == "ShaderNodeTexImage"
                    and node.get("kz2_sampler") == texture_override.sampler
                ):
                    node.image = image
                    node["kz2_mip_bias"] = texture_override.mip_bias
                    node["kz2_mip_bias_bits"] = texture_override.mip_bias_bits
                    self._set_sampler_state(
                        node,
                        texture_override.packed_sampler_state,
                    )
                    node.label = (
                        f"{texture_override.sampler} (instance override)"
                        if image is not None
                        else (f"{texture_override.sampler} (unresolved override)")
                    )
        for variable_override in material_variables:
            material[f"kz2_variable_override_{variable_override.variable}"] = (
                variable_override.raw_value.hex()
            )
        if lightmap_uv is not None:
            self._read_lightmap_uv_from_object(material.node_tree)
        self.cache.override_materials[key] = material
        self.materials_created += 1
        return MaterialOverride(material, lightmap_uv)

    @staticmethod
    def _read_lightmap_uv_from_object(node_tree: bpy.types.NodeTree) -> None:
        """Replace the fixed lightmap mapping with the object's properties."""

        nodes = node_tree.nodes
        mapping = nodes["KZ2_LMUVShift"]
        transform = nodes.new("ShaderNodeVectorMath")
        transform.operation = "MULTIPLY_ADD"
        transform.label = "Lightmap UV * scale + offset"
        transform.location = mapping.location
        source = mapping.inputs["Vector"].links[0].from_socket
        node_tree.links.new(source, transform.inputs[0])
        for index, name in enumerate(
            (LIGHTMAP_SCALE_PROPERTY, LIGHTMAP_OFFSET_PROPERTY),
            start=1,
        ):
            attribute = nodes.new("ShaderNodeAttribute")
            attribute.attribute_type = "OBJECT"
            attribute.attribute_name = name
            attribute.label = name
            attribute.location = (
                mapping.location.x - 250.0,
                mapping.location.y - 180.0 * index,
            )
            node_tree.links.new(attribute.outputs["Vector"], transform.inputs[index])
        for link in tuple(mapping.outputs["Vector"].links):
            node_tree.links.new(transform.outputs["Vector"], link.to_socket)
        nodes.remove(mapping)
        transform.name = "KZ2_LMUVShift"

    def _create_material(
        self,
        record: CoreObject,
        effect: RenderEffect,
        technique: RenderTechnique,
        technique_index: int,
        decoder: CoreDecoder,
    ) -> bpy.types.Material:
        base_name = effect.prefix.name or f"KZ2_{record.display_id[:12]}"
        material = bpy.data.materials.new(f"{base_name}_T{technique_index:02d}")
        # Blender 5.x materials always own a node tree; Material.use_nodes is
        # deprecated and scheduled for removal in Blender 6.0.
        material.diffuse_color = (0.8, 0.8, 0.8, 1.0)
        state = technique.render_state
        material["kz2_object_index"] = record.index
        material["kz2_object_id"] = record.display_id
        material["kz2_type"] = record.type_name
        material["kz2_technique_index"] = technique_index
        material["kz2_technique_count"] = len(effect.techniques)
        material["kz2_render_state"] = state.raw.hex()
        material["kz2_blend_mode"] = state.blend_mode.name
        material["kz2_technique_type"] = state.technique_type.name
        material["kz2_reflection_sampler_bias"] = technique.reflection_sampler_bias
        material["kz2_render_effect_trailing"] = effect.trailing.hex()
        analysis = self._analyze_shader(material, technique, decoder)

        node_tree = material.node_tree
        node_tree.nodes.clear()
        normal_samplers = (
            {normal.sampler for normal in analysis.normals}
            if analysis is not None
            else set()
        )
        texture_nodes: dict[str, bpy.types.ShaderNodeTexImage] = {}
        srgb_samplers = []
        for binding_index, binding in enumerate(technique.texture_bindings):
            node = node_tree.nodes.new("ShaderNodeTexImage")
            node.name = f"KZ2_{binding_index:02d}_{binding.sampler}"
            node.label = binding.sampler
            node.location = (-950.0, 700.0 - binding_index * 280.0)
            self._set_sampler_state(node, binding.packed_sampler_state)
            node["kz2_sampler"] = binding.sampler
            node["kz2_mip_bias"] = binding.mip_bias
            node["kz2_mip_bias_bits"] = binding.mip_bias_bits
            texture_nodes[binding.sampler] = node

            resolved_texture = self._resolve_texture(binding.texture, decoder)
            if resolved_texture is not None:
                node.image = self._image_for(
                    resolved_texture,
                    # Some normal maps carry a stray sRGB flag although their
                    # stored neutral value is 0.5, as in every linear map.
                    force_non_color=binding.sampler in normal_samplers,
                )
                if resolved_texture.value.color_space == TextureColorSpace.SRGB:
                    srgb_samplers.append(binding.sampler)
            if node.image is None:
                node.label = f"{binding.sampler} (unresolved)"

        graph = MaterialGraph(material, texture_nodes, self.flip_uv_v)
        composition = None
        if (
            material.get("kz2_shader_object_id") == NEW_SUN_SKY_SHADER_ID
            and texture_nodes.keys() >= set(SKY_SAMPLERS)
        ):
            composition = build_new_sun_sky(
                node_tree,
                texture_nodes,
                KZ2_VERTEX_COLOR_ATTRIBUTE,
            )
            material["kz2_preview_composition"] = "new_sun_layered_sky"
        else:
            graph.connect_coordinates(analysis)
        graph.build(
            analysis,
            state,
            "inSampler0" if "inSampler0" in srgb_samplers else None,
            lambda: self._connect_lightmap(material, technique, texture_nodes),
            composition,
        )
        self._activate_color_texture(material, texture_nodes, analysis)
        return material

    def _analyze_shader(
        self,
        material: bpy.types.Material,
        technique: RenderTechnique,
        decoder: CoreDecoder,
    ) -> ShaderAnalysis | None:
        reference = technique.shader
        resolved = self._resolve_resource(
            reference,
            decoder,
            expected_type="ShaderResource",
        )
        if resolved is None:
            if reference.external_id is not None:
                material["kz2_shader_external_id"] = reference.external_id
            return None
        material["kz2_shader_object_id"] = resolved.record.display_id
        shader = resolved.value
        if not isinstance(shader, ShaderResource):
            return None
        material["kz2_shader_ibl_mode"] = shader.ibl_shading_mode
        material["kz2_shader_body_sha256"] = shader.body_sha256
        try:
            analysis = analyze_shader(
                shader.shader_object,
                [binding.sampler for binding in technique.texture_bindings],
                {
                    variable.shader_input: variable.value
                    for variable in technique.variable_bindings
                    if variable.value is not None
                },
                deferred=technique.render_state.technique_type.writes_g_buffer,
                blended=technique.render_state.blend_mode != BlendMode.WRITE,
                square_root=technique.render_state.technique_type.stores_square_root,
            )
        except Kz2AssetError as exc:
            self._warn_once(
                f"Shader {resolved.record.display_id} could not be read: {exc}"
            )
            return None
        if analysis is None:
            self._warn_once(
                f"Shader {resolved.record.display_id} could not be measured; "
                "its material shows the first colour texture only"
            )
        return analysis

    @staticmethod
    def _set_sampler_state(
        node: bpy.types.ShaderNodeTexImage,
        packed_state: int,
    ) -> None:
        node["kz2_sampler_state"] = packed_state
        node.interpolation = "Closest" if packed_state & 0xF in (0, 1) else "Linear"
        address = ((packed_state >> 4) & 0xF, (packed_state >> 8) & 0xF)
        node.extension = {(1, 1): "EXTEND", (2, 2): "MIRROR"}.get(address, "REPEAT")

    @staticmethod
    def _activate_color_texture(
        material: bpy.types.Material,
        texture_nodes: dict[str, bpy.types.ShaderNodeTexImage],
        analysis: ShaderAnalysis | None,
    ) -> None:
        """Select the main colour texture, which texture-mode viewports show."""

        nodes = material.node_tree.nodes
        for node in nodes:
            node.select = False
        candidates = (*(analysis.color_sources if analysis else ()), "inSampler0")
        for sampler in candidates:
            node = texture_nodes.get(sampler)
            if node is not None and node.image is not None:
                node.select = True
                nodes.active = node
                return

    def _connect_lightmap(
        self,
        material: bpy.types.Material,
        technique: RenderTechnique,
        texture_nodes: dict[str, bpy.types.ShaderNodeTexImage],
    ):
        """Create the lightmap decode and return its indirect light, if any."""

        texture = texture_nodes.get(LIGHTMAP_SAMPLER)
        if texture is None:
            return None
        texture.label = f"{LIGHTMAP_SAMPLER} (packed YUV lightmap)"
        shift = next(
            (
                variable.value
                for variable in technique.variable_bindings
                if variable.name == "LMUVShift"
            ),
            None,
        )
        nodes = material.node_tree.nodes
        self._connect_lightmap_coordinates(
            nodes, material.node_tree, texture, shift
        )
        indirect = self._connect_lightmap_decode(nodes, material.node_tree, texture)
        material["kz2_lightmap_preview"] = (
            "decoded indirect light" if texture.image else "unresolved"
        )
        return indirect if texture.image is not None else None

    def _connect_lightmap_coordinates(
        self,
        nodes,
        node_tree,
        texture_node,
        lmuv_shift: tuple[float, ...] | None,
    ) -> None:
        uv = nodes.new("ShaderNodeUVMap")
        uv.name = "KZ2_LightmapUV0"
        uv.label = "KZ2 lightmap UV0"
        uv.uv_map = "UV0"
        uv.location = (-1500.0, texture_node.location.y)
        mapping = nodes.new("ShaderNodeMapping")
        mapping.name = "KZ2_LMUVShift"
        mapping.label = "LMUVShift: UV * scale + offset"
        mapping.location = (-1250.0, texture_node.location.y)
        if lmuv_shift is not None and len(lmuv_shift) == 4:
            self._set_lightmap_uv_mapping(mapping, lmuv_shift)
        node_tree.links.new(uv.outputs["UV"], mapping.inputs["Vector"])
        node_tree.links.new(mapping.outputs["Vector"], texture_node.inputs["Vector"])

    def _connect_lightmap_decode(
        self,
        nodes,
        node_tree,
        texture_node,
    ):
        decode = nodes.new("ShaderNodeGroup")
        decode.node_tree = _lightmap_node_group()
        decode.name = "KZ2_LightmapYUV"
        decode.label = "Packed YUV lightmap decode"
        decode.location = (-600.0, texture_node.location.y)
        node_tree.links.new(
            texture_node.outputs["Color"],
            decode.inputs["Packed RGB"],
        )
        node_tree.links.new(
            texture_node.outputs["Alpha"],
            decode.inputs["Luminance"],
        )
        return decode.outputs["Indirect RGB"]

    def _set_lightmap_uv_mapping(
        self,
        mapping,
        values: tuple[float, ...],
    ) -> None:
        location, scale = blender_lightmap_uv_mapping(
            (values[0], values[1], values[2], values[3]),
            flip_v=self.flip_uv_v,
        )
        mapping.inputs["Location"].default_value = location
        mapping.inputs["Scale"].default_value = scale

    def _resolve_texture(
        self,
        reference: CoreReference,
        decoder: CoreDecoder | None = None,
    ) -> ResolvedResource | None:
        resolved = self._resolve_resource(
            reference,
            decoder or self.decoder,
            expected_type="Texture",
        )
        if resolved is None:
            return None
        if not isinstance(resolved.value, Texture):
            self._warn_once(
                f"{resolved.record.type_name} {resolved.record.display_id} is "
                "not a decoded texture"
            )
            return None
        return resolved

    def _resolve_resource(
        self,
        reference: CoreReference,
        decoder: CoreDecoder,
        *,
        expected_type: str,
    ) -> ResolvedResource | None:
        if reference.local_index is not None:
            record = decoder.core.objects[reference.local_index]
            return ResolvedResource(decoder, record, decoder.decode(record))
        if reference.external_id is not None:
            if self.external_resolver is None:
                self._warn_once(
                    f"{expected_type} {reference.external_id!r} could not be "
                    "resolved"
                )
                return None
            self.external_resolver.add_requested_ids({reference.external_id})
            try:
                resolved = self.external_resolver.resolve(
                    reference.external_id,
                    expected_type=expected_type,
                )
            except Kz2AssetError as exc:
                self._warn_once(
                    f"{expected_type} {reference.external_id!r} could not be "
                    f"resolved: {exc}"
                )
                return None
            if resolved is None:
                self._warn_once(
                    f"{expected_type} {reference.external_id!r} could not be "
                    "resolved"
                )
            return resolved
        return None

    def _image_for(
        self,
        resolved: ResolvedResource,
        *,
        force_non_color: bool = False,
    ) -> bpy.types.Image | None:
        texture = resolved.value
        assert isinstance(texture, Texture)
        record = resolved.record
        is_float = texture.pixel_format == TextureFormat.RGBA_FLOAT_16
        override_non_color = (
            force_non_color
            and texture.color_space == TextureColorSpace.SRGB
            and not is_float
        )
        key = (
            resolved.decoder.core.source,
            record.index,
            override_non_color,
        )
        if key in self.cache.images:
            return self.cache.images[key]
        if texture.texture_type == TextureType.CUBEMAP:
            self._warn_once(
                f"Cubemap texture {record.display_id} is retained but cannot be "
                "bound directly to a Blender 2D image node"
            )
            self.cache.images[key] = None
            return None
        try:
            surface = decode_texture_surface(texture)
        except (Kz2AssetError, ValueError) as exc:
            self._warn_once(f"Texture {record.display_id} could not be decoded: {exc}")
            self.cache.images[key] = None
            return None

        name = texture.prefix.name or f"KZ2_{record.display_id[:12]}"
        if override_non_color:
            name = f"{name}_NonColor"
        image = bpy.data.images.new(
            name,
            width=surface.width,
            height=surface.height,
            alpha=True,
            float_buffer=is_float,
        )
        image.colorspace_settings.name = (
            "sRGB"
            if (
                texture.color_space == TextureColorSpace.SRGB
                and not is_float
                and not force_non_color
            )
            else "Non-Color"
        )
        # Alpha usually holds a mask or gloss. With straight alpha, Blender
        # would multiply it into the color and darken or blacken the texture.
        image.alpha_mode = "CHANNEL_PACKED"
        image.pixels.foreach_set(surface.pixels)
        image["kz2_object_index"] = record.index
        image["kz2_object_id"] = record.display_id
        image["kz2_texture_type"] = texture.texture_type
        image["kz2_pixel_format"] = texture.pixel_format
        image["kz2_mip_count"] = texture.mip_count
        image["kz2_color_space"] = texture.color_space
        image["kz2_creation_flags"] = texture.creation_flags
        image["kz2_rsx_format"] = texture.descriptor.format
        image["kz2_rsx_remap"] = texture.descriptor.remap
        if override_non_color:
            image["kz2_color_space_override"] = "normal map"
        image.update()
        try:
            _pack_image(
                image,
                filename=f"KZ2_{record.display_id}",
                is_float=is_float,
            )
        except (OSError, RuntimeError) as exc:
            bpy.data.images.remove(image)
            raise ValueError(
                f"Could not pack decoded texture {record.display_id}: {exc}"
            ) from exc
        self.cache.images[key] = image
        self.images_created += 1
        return image

    def _warn_once(self, warning: str) -> None:
        if warning in self._warned:
            return
        self._warned.add(warning)
        self.warnings.append(warning)


def _lightmap_node_group():
    for node_group in bpy.data.node_groups:
        if (
            node_group.get("kz2_group_type") == "lightmap_yuv"
            and node_group.get("kz2_group_version") == 1
        ):
            return node_group

    node_group = bpy.data.node_groups.new(
        "KZ2_LightmapYUV",
        "ShaderNodeTree",
    )
    node_group["kz2_group_type"] = "lightmap_yuv"
    node_group["kz2_group_version"] = 1
    node_group.interface.new_socket(
        name="Packed RGB",
        in_out="INPUT",
        socket_type="NodeSocketColor",
    )
    node_group.interface.new_socket(
        name="Luminance",
        in_out="INPUT",
        socket_type="NodeSocketFloat",
    )
    node_group.interface.new_socket(
        name="Indirect RGB",
        in_out="OUTPUT",
        socket_type="NodeSocketColor",
    )
    node_group.interface.new_socket(
        name="Sun Occlusion",
        in_out="OUTPUT",
        socket_type="NodeSocketFloat",
    )

    nodes = node_group.nodes
    links = node_group.links
    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-900.0, 0.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (500.0, 0.0)
    group_output.is_active_output = True

    separate = nodes.new("ShaderNodeSeparateColor")
    separate.mode = "RGB"
    separate.location = (-700.0, 0.0)
    links.new(
        group_input.outputs["Packed RGB"],
        separate.inputs["Color"],
    )

    packed_vector = nodes.new("ShaderNodeCombineXYZ")
    packed_vector.label = "(U, V, luminance)"
    packed_vector.location = (-500.0, 80.0)
    links.new(separate.outputs["Red"], packed_vector.inputs["X"])
    links.new(separate.outputs["Green"], packed_vector.inputs["Y"])
    links.new(group_input.outputs["Luminance"], packed_vector.inputs["Z"])

    def decoded_channel(
        name: str,
        coefficients: tuple[float, float, float],
        offset: float,
        y: float,
    ):
        dot = nodes.new("ShaderNodeVectorMath")
        dot.name = f"KZ2_{name}_Dot"
        dot.label = f"{name} YUV coefficients"
        dot.operation = "DOT_PRODUCT"
        dot.location = (-280.0, y)
        dot.inputs[1].default_value = coefficients
        links.new(packed_vector.outputs["Vector"], dot.inputs[0])

        add = nodes.new("ShaderNodeMath")
        add.operation = "ADD"
        add.location = (-80.0, y)
        add.inputs[1].default_value = offset
        links.new(dot.outputs["Value"], add.inputs[0])

        clamp = nodes.new("ShaderNodeClamp")
        clamp.location = (100.0, y)
        clamp.inputs["Min"].default_value = 0.0
        clamp.inputs["Max"].default_value = 1.0
        links.new(add.outputs["Value"], clamp.inputs["Value"])

        square = nodes.new("ShaderNodeMath")
        square.operation = "MULTIPLY"
        square.location = (280.0, y)
        links.new(clamp.outputs["Result"], square.inputs[0])
        links.new(clamp.outputs["Result"], square.inputs[1])

        scale = nodes.new("ShaderNodeMath")
        scale.operation = "MULTIPLY"
        scale.location = (460.0, y)
        scale.inputs[1].default_value = 4.0
        links.new(square.outputs["Value"], scale.inputs[0])
        return scale.outputs["Value"]

    red = decoded_channel("Red", (0.375, -0.125, 1.0), -0.125, 280.0)
    green = decoded_channel(
        "Green",
        (-0.125, -0.125, 1.0),
        0.125,
        40.0,
    )
    blue = decoded_channel(
        "Blue",
        (-0.125, 0.375, 1.0),
        -0.125,
        -200.0,
    )

    combine = nodes.new("ShaderNodeCombineColor")
    combine.mode = "RGB"
    combine.location = (680.0, 100.0)
    links.new(red, combine.inputs["Red"])
    links.new(green, combine.inputs["Green"])
    links.new(blue, combine.inputs["Blue"])
    links.new(combine.outputs["Color"], group_output.inputs["Indirect RGB"])

    sun_clamp = nodes.new("ShaderNodeClamp")
    sun_clamp.label = "Static sun occlusion"
    sun_clamp.location = (280.0, -430.0)
    sun_clamp.inputs["Min"].default_value = 0.0
    sun_clamp.inputs["Max"].default_value = 1.0
    links.new(separate.outputs["Blue"], sun_clamp.inputs["Value"])
    links.new(
        sun_clamp.outputs["Result"],
        group_output.inputs["Sun Occlusion"],
    )
    return node_group


def _pack_image(
    image: bpy.types.Image,
    *,
    filename: str,
    is_float: bool,
) -> None:
    # Packing a generated image encodes it in memory (PNG for byte buffers,
    # OpenEXR for float buffers), so no temporary file round-trip is needed.
    suffix = ".exr" if is_float else ".png"
    image.file_format = "OPEN_EXR" if is_float else "PNG"
    image.pack()
    if image.packed_file is None:
        raise RuntimeError("Blender did not create a packed image")
    image.filepath_raw = f"//{filename}{suffix}"
    # Blender reads the pixels from the packed file again when it needs them. A
    # campaign map has more than a thousand images, which fill several gigabytes.
    image.buffers_free()
