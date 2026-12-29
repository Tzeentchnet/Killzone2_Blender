from __future__ import annotations

import struct
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None

from io_scene_killzone2.kz2_assets.core import CORE_SIGNATURE, CoreFile
from io_scene_killzone2.kz2_assets.decoder import CoreDecoder
from io_scene_killzone2.kz2_assets.materials import (
    blender_lightmap_uv_mapping,
    decode_packed_lightmap_sample,
    principled_specular,
)
from io_scene_killzone2.kz2_assets.model import (
    BlendMode,
    CompareFunction,
    CullMode,
    RenderEffect,
    RenderState,
    ShaderResource,
    TechniqueType,
)
from io_scene_killzone2.kz2_assets.shader_analysis import (
    VERTEX_COLOR,
    ColorProduct,
    Cutout,
    Factor,
    NormalMap,
    SamplerCoordinates,
    ScalarProduct,
    ShaderAnalysis,
)


def compact(value: int) -> bytes:
    if -128 <= value <= 127 and value not in (-128, -127):
        return struct.pack(">b", value)
    if -32768 <= value <= 32767:
        return b"\x81" + struct.pack(">h", value)
    return b"\x80" + struct.pack(">i", value)


def typed_string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return compact(len(encoded) + 1) + bytes((len(encoded),)) + encoded


def synthetic_core(
    objects: tuple[tuple[int, bytes], ...],
    strings: tuple[str, ...],
) -> bytes:
    data = bytearray(CORE_SIGNATURE)
    data.append(1)
    data.extend(bytes(16))
    types = (b"ShaderResource", b"RenderEffectResource", b"String")
    data.extend(compact(len(types)))
    for type_name in types:
        data.extend(compact(len(type_name)))
        data.extend(type_name)
    data.extend(compact(len(objects)))
    data.extend(type_index for type_index, _ in objects)
    for index, (_, payload) in enumerate(objects):
        data.extend(index.to_bytes(16, "big"))
        data.extend(struct.pack(">I", len(payload)))
        data.extend(bytes(12))
    data.extend(compact(0))
    data.extend(compact(1))
    data.append(2)
    data.extend(compact(len(strings)))
    for value in strings:
        data.extend(typed_string(value))
    data.extend(compact(0))
    data.extend(compact(0))
    for _, payload in objects:
        data.extend(compact(0))
        data.extend(compact(0))
        data.extend(payload)
    return bytes(data)


class MaterialTests(unittest.TestCase):
    def test_principled_specular_keeps_lobe_width_and_energy(self) -> None:
        # gloss 0.4 means power 2 ** 4.2, which the engine uses times four.
        exponent = 4.0 * 2.0**4.2
        roughness, level = principled_specular(0.5, 0.4)
        # Blender's GGX alpha is the squared roughness.
        self.assertAlmostEqual(2.0 / roughness**4 - 2.0, exponent, places=6)
        # The Principled reflectance at normal incidence is 0.08 * level.
        self.assertAlmostEqual(0.08 * level, 8.0 * 0.5 / (exponent + 2.0))

    def test_principled_specular_clamps_stored_values(self) -> None:
        self.assertEqual(principled_specular(1.0, 1.0), principled_specular(4.0, 2.0))
        self.assertEqual((1.0 / 3.0) ** 0.25, principled_specular(0.0, -1.0)[0])
        self.assertEqual(0.0, principled_specular(0.0, 0.5)[1])
        self.assertEqual(1.0, principled_specular(1.0, 0.0)[1])

    def test_lightmap_mapping_matches_the_shader_for_both_conventions(self) -> None:
        values = (0.5, 0.25, 0.125, 0.2)
        stored = (0.3, 0.9)
        shader = (
            stored[0] * values[0] + values[2],
            1.0 - (stored[1] * values[1] + values[3]),
        )
        for flip_v in (False, True):
            with self.subTest(flip_v=flip_v):
                layer = (stored[0], 1.0 - stored[1] if flip_v else stored[1])
                location, scale = blender_lightmap_uv_mapping(values, flip_v=flip_v)
                for axis in range(2):
                    self.assertAlmostEqual(
                        shader[axis],
                        layer[axis] * scale[axis] + location[axis],
                    )

    def test_packed_lightmap_sample_decode(self) -> None:
        indirect, sun_occlusion = decode_packed_lightmap_sample((0.5, 0.5, 0.25, 0.5))
        self.assertEqual((1.0, 1.0, 1.0), indirect)
        self.assertEqual(0.25, sun_occlusion)

        indirect, sun_occlusion = decode_packed_lightmap_sample((1.0, 0.0, 2.0, 1.0))
        self.assertEqual((4.0, 4.0, 2.25), indirect)
        self.assertEqual(1.0, sun_occlusion)

    def test_shader_and_render_effect_graph(self) -> None:
        shader_object = bytes(8) + b"SHO\x08"
        shader_payload = (
            bytes((0, 0)) + struct.pack(">II", 5, len(shader_object)) + shader_object
        )

        render_state = bytes((0,)) + struct.pack(
            ">iiBiiBBBHi", 1, 5, 1, 3, 7, 0, 0, 0, 0xFFFF, 17
        )
        self.assertEqual(27, len(render_state))
        effect_payload = bytearray((0, 0))
        effect_payload.extend((0, 0))
        effect_payload.extend(compact(1))
        effect_payload.extend(render_state)
        effect_payload.extend((0, 1))
        effect_payload.extend(compact(1))
        effect_payload.append(1)
        effect_payload.append(2)
        effect_payload.extend(compact(len("external-texture")))
        effect_payload.extend(b"external-texture")
        effect_payload.extend(struct.pack(">eH", -0.5, 0x1003))
        effect_payload.extend(compact(1))
        effect_payload.append(2)
        effect_payload.extend(struct.pack(">I4f", 4, 0.5, 0.25, 0.125, 0.75))
        effect_payload.extend((0, 0))
        effect_payload.append(3)
        effect_payload.extend(struct.pack(">f", 2.5))
        effect_payload.extend(bytes.fromhex("00112233445566778899aabbccddeeff"))

        core = CoreFile.from_bytes(
            synthetic_core(
                ((0, shader_payload), (1, bytes(effect_payload))),
                ("", "inSampler0", "LMUVShift", "inVariable0"),
            ),
            source="materials.core",
        )
        decoder = CoreDecoder(core)
        shader = decoder.decode(0)
        effect = decoder.decode(1)
        self.assertIsInstance(shader, ShaderResource)
        self.assertIsInstance(effect, RenderEffect)
        self.assertEqual(5, shader.ibl_shading_mode)
        self.assertEqual(shader_object, shader.shader_object)
        self.assertEqual(64, len(shader.body_sha256))
        self.assertEqual(1, len(effect.techniques))
        self.assertEqual(16, len(effect.trailing))

        technique = effect.techniques[0]
        self.assertEqual(1, technique.render_state.cull_mode)
        self.assertEqual(5, technique.render_state.blend_mode)
        self.assertEqual(17, technique.render_state.technique_type)
        self.assertEqual(0, technique.shader.local_index)
        self.assertEqual(2.5, technique.reflection_sampler_bias)

        binding = technique.texture_bindings[0]
        self.assertEqual("inSampler0", binding.sampler)
        self.assertEqual("external-texture", binding.texture.external_id)
        self.assertEqual(-0.5, binding.mip_bias)
        self.assertEqual(0x1003, binding.packed_sampler_state)
        self.assertEqual(
            (3, 0, 0, 1),
            (
                binding.filter_mode,
                binding.address_u,
                binding.address_v,
                binding.anisotropy,
            ),
        )

        variable = technique.variable_bindings[0]
        self.assertEqual("LMUVShift", variable.name)
        self.assertEqual((0.5, 0.25, 0.125, 0.75), variable.value)
        self.assertTrue(variable.animator.is_null)
        self.assertEqual("inVariable0", variable.shader_input)


@unittest.skipUnless(bpy is not None, "requires Blender")
class MaterialBuilderTests(unittest.TestCase):
    def test_external_parse_failure_is_reported_without_aborting(self) -> None:
        from io_scene_killzone2.import_materials import MaterialBuilder
        from io_scene_killzone2.kz2_assets.core import CoreReference
        from io_scene_killzone2.kz2_assets.errors import FormatError

        class FailingResolver:
            def add_requested_ids(self, external_ids: set[str]) -> None:
                self.requested_ids = external_ids

            def resolve(
                self,
                external_id: str,
                *,
                expected_type: str | None = None,
            ):
                raise FormatError(
                    "all matching resource definitions failed to parse",
                    expected=expected_type,
                    observed=external_id,
                )

        warnings: list[str] = []
        resolver = FailingResolver()
        builder = MaterialBuilder(
            decoder=None,
            warnings=warnings,
            external_resolver=resolver,
        )

        resolved = builder._resolve_texture(
            CoreReference(external_id="broken-texture")
        )

        self.assertIsNone(resolved)
        self.assertEqual({"broken-texture"}, resolver.requested_ids)
        self.assertEqual(1, len(warnings))
        self.assertIn("Texture 'broken-texture' could not be resolved", warnings[0])
        self.assertIn(
            "all matching resource definitions failed to parse",
            warnings[0],
        )

    def test_missing_external_resolver_is_reported(self) -> None:
        from io_scene_killzone2.import_materials import MaterialBuilder
        from io_scene_killzone2.kz2_assets.core import CoreReference

        warnings: list[str] = []
        builder = MaterialBuilder(decoder=None, warnings=warnings)

        resolved = builder._resolve_texture(
            CoreReference(external_id="missing-texture")
        )

        self.assertIsNone(resolved)
        self.assertEqual(
            ["Texture 'missing-texture' could not be resolved"],
            warnings,
        )

    def test_lightmap_rectangles_share_one_material_across_builders(self) -> None:
        from io_scene_killzone2.import_materials import (
            MaterialBuilder,
            MaterialBuilderCache,
        )
        from io_scene_killzone2.kz2_assets.core import CoreReference
        from io_scene_killzone2.kz2_assets.level import VariableOverride

        base = bpy.data.materials.new("KZ2_OverrideTest")
        self.addCleanup(bpy.data.materials.remove, base)
        nodes = base.node_tree.nodes
        uv_map = nodes.new("ShaderNodeUVMap")
        mapping = nodes.new("ShaderNodeMapping")
        mapping.name = "KZ2_LMUVShift"
        texture = nodes.new("ShaderNodeTexImage")
        links = base.node_tree.links
        links.new(uv_map.outputs["UV"], mapping.inputs["Vector"])
        links.new(mapping.outputs["Vector"], texture.inputs["Vector"])

        cache = MaterialBuilderCache()
        builders = [
            MaterialBuilder(decoder=object(), warnings=[], cache=cache)
            for _ in range(2)
        ]
        original = MaterialBuilder.material_for
        MaterialBuilder.material_for = lambda *_args, **_kwargs: base
        self.addCleanup(setattr, MaterialBuilder, "material_for", original)
        reference = CoreReference(external_id="shared-effect")

        def override(name: str, *values: float) -> VariableOverride:
            return VariableOverride(
                name,
                4,
                struct.pack(">4f", *values),
                CoreReference(external_id="animator"),
            )

        def resolve(builder, *variables, key):
            result = builder.material_with_overrides(
                reference, (), variables, instance_key=key
            )
            if result.material not in created:
                created.append(result.material)
            return result

        created = []
        first = resolve(
            builders[0], override("LMUVShift", 0.5, 0.25, 0.125, 0.2), key=12
        )
        second = resolve(
            builders[1], override("LMUVShift", 0.25, 0.25, 0.5, 0.5), key=99
        )
        other = resolve(
            builders[1], override("inVariable0", 1.0, 0.0, 0.0, 0.0), key=100
        )
        for material in created:
            self.addCleanup(bpy.data.materials.remove, material)

        self.assertEqual(first.material, second.material)
        self.assertNotEqual(first.material, base)
        self.assertNotEqual(first.material, other.material)
        self.assertEqual((1, 1), tuple(item.materials_created for item in builders))
        self.assertEqual(12, first.material["kz2_instance_override"])
        self.assertEqual(2, first.material["kz2_instance_override_use_count"])
        for observed, expected in zip(
            first.lightmap_uv, (0.5, 0.25, 0.125, 0.55), strict=True
        ):
            self.assertAlmostEqual(expected, observed)
        self.assertNotEqual(first.lightmap_uv, second.lightmap_uv)
        self.assertIsNone(other.lightmap_uv)

        transform = first.material.node_tree.nodes["KZ2_LMUVShift"]
        self.assertEqual("MULTIPLY_ADD", transform.operation)
        self.assertEqual(
            ["OBJECT", "OBJECT"],
            [
                transform.inputs[index].links[0].from_node.attribute_type
                for index in (1, 2)
            ],
        )
        self.assertTrue(transform.outputs["Vector"].is_linked)

        obj = bpy.data.objects.new("KZ2_OverrideObject", None)
        self.addCleanup(bpy.data.objects.remove, obj)
        first.assign_properties(obj)
        self.assertEqual([0.5, 0.25, 1.0], list(obj["kz2_lightmap_scale"]))
        other.assign_properties(obj)
        self.assertEqual([0.5, 0.25, 1.0], list(obj["kz2_lightmap_scale"]))


def factor(source: str, channel: str = "RGB") -> Factor:
    return Factor(source, channel, 1, 0.0, 1.0)


def render_state(
    blend: BlendMode = BlendMode.WRITE,
    cull: CullMode = CullMode.CLOCKWISE,
) -> RenderState:
    return RenderState(
        use_stencil=False,
        cull_mode=cull,
        blend_mode=blend,
        write_depth=1,
        depth_test_func=CompareFunction(3),
        alpha_test_func=CompareFunction(7),
        alpha_test_value=0,
        enable_depth_bias=0,
        enable_depth_clamp=0,
        color_mask=0xFFFF,
        technique_type=TechniqueType.DEFERRED_START,
        raw=bytes(27),
    )


def shader_analysis(**changes) -> ShaderAnalysis:
    values = {
        "base_color": ColorProduct((1.0, 1.0, 1.0), (factor("color"),)),
        "color_sources": ("color",),
        "emission": ColorProduct((0.0, 0.0, 0.0), ()),
        "opacity": None,
        "cutout": None,
        "normals": (),
        "specular_intensity": None,
        "specular_gloss": None,
        "coordinates": (),
    }
    return ShaderAnalysis(**(values | changes))


@unittest.skipUnless(bpy is not None, "requires Blender")
class MaterialGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.material = bpy.data.materials.new("KZ2_GraphTest")
        self.addCleanup(bpy.data.materials.remove, self.material)
        self.image = bpy.data.images.new("KZ2_GraphImage", 1, 1)
        self.addCleanup(bpy.data.images.remove, self.image)
        self.nodes = self.material.node_tree.nodes
        self.nodes.clear()
        self.textures = {}
        for sampler in ("color", "normal", "packed", "unresolved"):
            node = self.nodes.new("ShaderNodeTexImage")
            node.name = sampler
            if sampler != "unresolved":
                node.image = self.image
            self.textures[sampler] = node

    def build(
        self,
        analysis: ShaderAnalysis | None,
        state: RenderState | None = None,
        *,
        flip_uv_v: bool = True,
        fallback: str | None = None,
        lightmap: bool = False,
    ) -> bpy.types.Node:
        from io_scene_killzone2.material_graph import MaterialGraph

        graph = MaterialGraph(self.material, self.textures, flip_uv_v)
        graph.connect_coordinates(analysis)
        graph.build(
            analysis,
            state or render_state(),
            fallback,
            lambda: self.textures["packed"].outputs["Color"] if lightmap else None,
        )
        return self.nodes["KZ2_Surface"]

    def source(self, node: bpy.types.Node, name: str | int) -> bpy.types.Node:
        links = node.inputs[name].links
        self.assertEqual(1, len(links), f"{node.name}.{name}")
        return links[0].from_node

    def test_measured_colour_and_vertex_colour(self) -> None:
        surface = self.build(
            shader_analysis(
                base_color=ColorProduct(
                    (0.5, 0.5, 0.5), (factor("color"), factor(VERTEX_COLOR))
                )
            )
        )
        tint = self.source(surface, "Base Color")
        self.assertEqual("KZ2_BaseColor_Tint", tint.name)
        multiply = self.source(tint, 0)
        self.assertEqual(
            {"color", "KZ2_VertexColor"},
            {self.source(multiply, 0).name, self.source(multiply, 1).name},
        )
        self.assertEqual("KZ2Color", self.nodes["KZ2_VertexColor"].layer_name)
        self.assertEqual("measured", self.material["kz2_preview_status"])
        self.assertFalse(self.material["kz2_unlit"])
        self.assertTrue(self.material.use_backface_culling)
        self.assertEqual("DITHERED", self.material.surface_render_method)

    def test_unmeasured_colour_uses_the_strongest_texture(self) -> None:
        surface = self.build(shader_analysis(base_color=None))
        self.assertEqual("color", self.source(surface, "Base Color").name)
        self.assertEqual("approximate", self.material["kz2_preview_status"])

    def test_missing_shader_uses_the_fallback(self) -> None:
        surface = self.build(None, fallback="color")
        self.assertEqual("color", self.source(surface, "Base Color").name)
        self.assertEqual("assumed", self.material["kz2_preview_status"])

    def test_uv_layer_and_shader_transform(self) -> None:
        def coordinates(second_pair, matrix, offset):
            return SamplerCoordinates(0, second_pair, matrix, offset)

        for flip_uv_v in (True, False):
            with self.subTest(flip_uv_v=flip_uv_v):
                self.setUp()
                self.build(
                    shader_analysis(
                        coordinates=(
                            # Every retail shader samples (u, 1 - v).
                            (
                                "color",
                                coordinates(True, ((1.0, 0.0), (0.0, -1.0)), (0.0, 1.0)),
                            ),
                            (
                                "packed",
                                coordinates(False, ((4.0, 0.0), (0.0, -4.0)), (0.5, 1.0)),
                            ),
                        )
                    ),
                    flip_uv_v=flip_uv_v,
                )
                if flip_uv_v:
                    # The mesh layer already stores what the shader samples.
                    color = self.source(self.nodes["color"], "Vector")
                    self.assertEqual("DiffuseUV", color.uv_map)
                transform = self.source(self.nodes["packed"], "Vector")
                self.assertEqual("UV0", self.source(transform, "Vector").uv_map)
                u, v = 0.3, 0.9
                layer = (u, 1.0 - v if flip_uv_v else v)
                observed = [
                    layer[axis] * transform.inputs["Scale"].default_value[axis]
                    + transform.inputs["Location"].default_value[axis]
                    for axis in range(2)
                ]
                self.assertAlmostEqual(4.0 * u + 0.5, observed[0], places=5)
                self.assertAlmostEqual(1.0 - 4.0 * v, observed[1], places=5)

    def test_normal_y_follows_the_mesh_v_direction(self) -> None:
        for flip_uv_v, expected in ((True, -0.5), (False, 0.5)):
            with self.subTest(flip_uv_v=flip_uv_v):
                self.setUp()
                surface = self.build(
                    shader_analysis(
                        normals=(NormalMap("normal", "GA", 0.5, False, False),)
                    ),
                    flip_uv_v=flip_uv_v,
                )
                normal_map = self.source(surface, "Normal")
                self.assertEqual("DiffuseUV", normal_map.uv_map)
                group = self.nodes["KZ2_NormalSlope_normal"]
                self.assertEqual("KZ2_NormalSlopeRebuiltZ", group.node_tree.name)
                self.assertEqual(0.5, group.inputs["X Strength"].default_value)
                self.assertEqual(expected, group.inputs["Y Strength"].default_value)
                self.assertEqual("Green", group.inputs["X"].links[0].from_socket.name)
                self.assertEqual("Alpha", group.inputs["Y"].links[0].from_socket.name)

    def test_detail_normals_add_up(self) -> None:
        self.build(
            shader_analysis(
                normals=(
                    NormalMap("normal", "RGB", 1.0, False, False),
                    NormalMap("packed", "RG", 0.25, False, False),
                    NormalMap("unresolved", "RG", 0.1, False, False),
                )
            )
        )
        detail = self.nodes["KZ2_NormalSlope_packed"]
        self.assertEqual("KZ2_NormalSlope_normal", self.source(detail, "Slope").name)
        self.assertEqual("normal, packed", self.material["kz2_normal_samplers"])

    def test_specular_channels_and_constants(self) -> None:
        surface = self.build(
            shader_analysis(
                specular_intensity=ScalarProduct(0.5, (factor("packed", "B"),)),
                specular_gloss=ScalarProduct(1.0, (factor("packed", "G"),)),
            )
        )
        group = self.source(surface, "Roughness")
        self.assertEqual("KZ2_GBufferSpecular", group.name)
        self.assertEqual("Green", group.inputs["Gloss"].links[0].from_socket.name)
        self.setUp()
        surface = self.build(
            shader_analysis(
                specular_intensity=ScalarProduct(0.5, ()),
                specular_gloss=ScalarProduct(0.4, ()),
            )
        )
        roughness, level = principled_specular(0.5, 0.4)
        self.assertAlmostEqual(
            roughness, surface.inputs["Roughness"].default_value, places=5
        )
        self.assertAlmostEqual(
            level, surface.inputs["Specular IOR Level"].default_value, places=5
        )

    def test_pixel_discard_becomes_a_cutout(self) -> None:
        for keep_below, operation in ((False, "GREATER_THAN"), (True, "LESS_THAN")):
            with self.subTest(keep_below=keep_below):
                self.setUp()
                mask = ScalarProduct(1.0, (factor("color", "A"),))
                surface = self.build(
                    shader_analysis(opacity=mask, cutout=Cutout(mask, 0.4, keep_below))
                )
                cutout = self.source(surface, "Alpha")
                self.assertEqual(operation, cutout.operation)
                self.assertAlmostEqual(0.4, cutout.inputs[1].default_value, places=5)
                self.assertEqual("Alpha", cutout.inputs[0].links[0].from_socket.name)
                self.assertEqual("DITHERED", self.material.surface_render_method)

    def test_blend_states(self) -> None:
        analysis = shader_analysis(
            base_color=ColorProduct((0.0, 0.0, 0.0), ()),
            emission=ColorProduct((1.0, 1.0, 1.0), (factor("color"),)),
            opacity=ScalarProduct(1.0, (factor("color", "A"),)),
        )
        surface = self.build(analysis, render_state(BlendMode.ALPHA_BLEND))
        self.assertEqual("color", self.source(surface, "Alpha").name)
        self.assertEqual("color", self.source(surface, "Emission Color").name)
        self.assertTrue(self.material["kz2_unlit"])
        self.assertEqual("BLENDED", self.material.surface_render_method)

        self.setUp()
        surface = self.build(analysis, render_state(BlendMode.ADD, CullMode.OFF))
        self.assertFalse(surface.inputs["Alpha"].is_linked)
        added = self.source(self.nodes["KZ2_Output"], "Surface")
        self.assertEqual("KZ2_AddShader", added.name)
        self.assertEqual((1.0,) * 4, tuple(self.source(added, 1).inputs[0].default_value))
        self.assertFalse(self.material.use_backface_culling)

        self.setUp()
        self.build(analysis, render_state(BlendMode.MULTIPLY))
        background = self.source(self.nodes["KZ2_Output"], "Surface")
        self.assertEqual("ShaderNodeBsdfTransparent", background.bl_idname)
        self.assertEqual("color", self.source(background, "Color").name)

    def test_dissolve_opacity_is_inverted_and_limited(self) -> None:
        surface = self.build(
            shader_analysis(
                opacity=ScalarProduct(
                    1.0,
                    (Factor("color", "A", -1, 0.0, 1.0), factor("packed", "R")),
                    complement=True,
                )
            ),
            render_state(BlendMode.ALPHA_BLEND),
        )
        inverse = self.source(surface, "Alpha")
        self.assertEqual("SUBTRACT", inverse.operation)
        self.assertTrue(inverse.use_clamp)
        product = self.source(inverse, 1)
        self.assertEqual("MULTIPLY", product.operation)
        power = self.source(product, 0)
        self.assertEqual("POWER", power.operation)
        self.assertEqual(-1.0, power.inputs[1].default_value)
        self.assertEqual("MAXIMUM", self.source(power, 0).operation)
        self.assertEqual("measured", self.material["kz2_preview_status"])

    def test_estimated_opacity_is_reported(self) -> None:
        estimate = shader_analysis(
            opacity=ScalarProduct(1.5, (factor("color", "A"),)),
            opacity_estimated=True,
        )
        surface = self.build(estimate, render_state(BlendMode.ALPHA_BLEND))
        self.assertTrue(self.source(surface, "Alpha").use_clamp)
        self.assertEqual("approximate", self.material["kz2_preview_status"])

        self.setUp()
        self.build(estimate, render_state(BlendMode.ADD))
        self.assertEqual("measured", self.material["kz2_preview_status"])

    def test_opaque_alpha_is_ignored_and_ambient_term_is_dropped(self) -> None:
        surface = self.build(
            shader_analysis(
                emission=ColorProduct((0.1, 0.1, 0.1), (factor("color"),)),
                opacity=ScalarProduct(1.0, (factor("color", "A"),)),
            )
        )
        self.assertFalse(surface.inputs["Alpha"].is_linked)
        self.assertFalse(surface.inputs["Emission Color"].is_linked)

    def test_lightmap_adds_albedo_times_indirect_light(self) -> None:
        self.build(shader_analysis(), lightmap=True)
        added = self.source(self.nodes["KZ2_Output"], "Surface")
        color = self.source(self.source(added, 1), "Color")
        self.assertEqual(
            {"color", "packed"},
            {self.source(color, 0).name, self.source(color, 1).name},
        )


if __name__ == "__main__":
    unittest.main()
