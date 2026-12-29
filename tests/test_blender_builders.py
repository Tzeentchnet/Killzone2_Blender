"""Synthetic Blender-side builder tests.

These run under Blender's bundled Python or the ``bpy`` wheel from PyPI
(``pip install bpy==5.2.*``) and need no game data.
"""

from __future__ import annotations

import math
import struct
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


_POSITIONS = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0))
_NORMALS = ((0.0, 0.0, 1.0),) * 4
_COLORS = (
    (0.1, 0.2, 0.3, 0.4),
    (0.5, 0.6, 0.7, 0.8),
    (0.9, 1.0, 0.1, 0.2),
    (0.3, 0.4, 0.5, 0.6),
)
# Packed level UV0: lightmap coordinates in XY and diffuse ones in ZW.
_PACKED_UV = (
    (0.1, 0.2, 0.3, 0.4),
    (0.5, 0.6, 0.7, 0.8),
    (0.9, 0.1, 0.2, 0.3),
    (0.4, 0.5, 0.6, 0.7),
)
_SECOND_UV = ((0.25, 0.75), (0.5, 0.5), (0.75, 0.25), (1.0, 0.0))


def _vertex_array(*, unused_before: int = 0, **elements):
    """Interleave float elements, after some vertices that nothing draws."""

    from io_scene_killzone2.kz2_assets.model import (
        ResourcePrefix,
        VertexArray,
        VertexDeclaration,
        VertexSemantic,
        VertexStorage,
        VertexStream,
    )

    declarations = []
    stride = 0
    for name, values in elements.items():
        declarations.append(
            VertexDeclaration(
                semantic=VertexSemantic[name],
                byte_offset=stride,
                storage_type=VertexStorage.FLOAT,
                component_count=len(values[0]),
                unknown=0,
            )
        )
        stride += 4 * len(values[0])
    rows = [
        struct.pack(f">{stride // 4}f", *(item for element in row for item in element))
        for row in zip(*elements.values(), strict=True)
    ]
    data = struct.pack(">f", 9.0) * (stride // 4 * unused_before) + b"".join(rows)
    return VertexArray(
        prefix=ResourcePrefix("", 0),
        vertex_count=unused_before + len(rows),
        unknown=0,
        streams=(VertexStream(0, stride, tuple(declarations), data),),
    )


@unittest.skipUnless(bpy is not None, "requires Blender's bpy module")
class BlenderBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        from io_scene_killzone2 import import_scene

        self.import_scene = import_scene

    def build_mesh(self, name, vertex_array, indexes, **options):
        base_vertex = options.pop("base_vertex", 0)
        return self.import_scene._create_mesh_data(
            name,
            types.SimpleNamespace(base_vertex=base_vertex),
            vertex_array,
            types.SimpleNamespace(indexes=indexes),
            self.import_scene.ImportOptions(**options),
        )

    def test_mesh_layers_follow_the_stored_vertices(self) -> None:
        source = _vertex_array(
            POSITION=_POSITIONS,
            NORMAL=_NORMALS,
            COLOR=_COLORS,
            UV0=_PACKED_UV,
            UV1=_SECOND_UV,
        )
        for flip_uv_v in (True, False):
            with self.subTest(flip_uv_v=flip_uv_v):
                mesh = self.build_mesh(
                    "uv_test", source, (0, 1, 2, 1, 3, 2), flip_uv_v=flip_uv_v
                )
                self.assertEqual(
                    ["UV0", "DiffuseUV", "UV1"],
                    [layer.name for layer in mesh.uv_layers],
                )
                self.assertEqual("DiffuseUV", mesh.uv_layers.active.name)
                self.assertTrue(mesh.uv_layers["DiffuseUV"].active_render)
                self.assertTrue(all(polygon.use_smooth for polygon in mesh.polygons))
                self.assertIsNone(mesh.attributes.get("sharp_face"))
                color = mesh.color_attributes["KZ2Color"]
                self.assertEqual("CORNER", color.domain)
                self.assertEqual("FLOAT_COLOR", color.data_type)
                for loop in mesh.loops:
                    vertex = loop.vertex_index
                    self.assert_close(_COLORS[vertex], color.data[loop.index].color)
                    for name, (u, v) in (
                        ("UV0", _PACKED_UV[vertex][:2]),
                        ("DiffuseUV", _PACKED_UV[vertex][2:]),
                        ("UV1", _SECOND_UV[vertex]),
                    ):
                        self.assert_close(
                            (u, 1.0 - v if flip_uv_v else v),
                            mesh.uv_layers[name].data[loop.index].uv,
                        )

    def assert_close(self, expected, observed) -> None:
        for wanted, value in zip(expected, observed, strict=True):
            self.assertAlmostEqual(wanted, value, places=5)

    def test_mesh_keeps_only_the_vertices_it_draws(self) -> None:
        mesh = self.build_mesh(
            "shared_array_test",
            _vertex_array(
                unused_before=50,
                POSITION=_POSITIONS,
                NORMAL=_NORMALS,
                UV0=_SECOND_UV,
            ),
            (3, 2, 1),
            base_vertex=50,
            global_scale=2.0,
        )
        self.assertEqual(3, len(mesh.vertices))
        polygon = mesh.polygons[0]
        for vertex, loop_index, source in zip(
            polygon.vertices, polygon.loop_indices, (3, 2, 1), strict=True
        ):
            self.assert_close(
                [2.0 * item for item in _POSITIONS[source]],
                mesh.vertices[vertex].co,
            )
            u, v = _SECOND_UV[source]
            # A two-component set feeds the diffuse layer as well.
            for name in ("UV0", "DiffuseUV"):
                self.assert_close((u, 1.0 - v), mesh.uv_layers[name].data[loop_index].uv)

    def test_mesh_rejects_indexes_outside_the_vertex_array(self) -> None:
        source = _vertex_array(POSITION=_POSITIONS)
        with self.assertRaisesRegex(ValueError, "exceeds 4 vertices"):
            self.build_mesh("range_test", source, (0, 1, 4))
        with self.assertRaisesRegex(ValueError, "not divisible by 3"):
            self.build_mesh("count_test", source, (0, 1))

    def test_mesh_builder_repairs_duplicate_triangles(self) -> None:
        with self.assertLogs(self.import_scene._LOG, level="WARNING") as captured:
            mesh = self.build_mesh(
                "duplicate_test",
                _vertex_array(POSITION=_POSITIONS, NORMAL=_NORMALS),
                (0, 1, 2, 2, 0, 1, 1, 3, 2),
            )
        self.assertEqual(2, len(mesh.polygons))
        self.assertFalse(mesh.validate(clean_customdata=False))
        self.assertIn(
            "duplicate_test: repaired invalid or duplicate triangle geometry",
            captured.output[0],
        )

    def test_mesh_without_custom_normals_remains_flat_shaded(self) -> None:
        mesh = self.build_mesh(
            "flat_test",
            _vertex_array(POSITION=_POSITIONS),
            (0, 1, 2, 1, 3, 2),
        )
        self.assertTrue(all(not polygon.use_smooth for polygon in mesh.polygons))
        self.assertIsNotNone(mesh.attributes.get("sharp_face"))

    def test_armature_in_a_collection_outside_the_scene(self) -> None:
        template = bpy.data.collections.new("KZ2_Template")
        skeleton = types.SimpleNamespace(
            prefix=types.SimpleNamespace(name="Rig"),
            joints=(),
        )
        record = types.SimpleNamespace(
            index=1, display_id="rig", type_name="Skeleton"
        )
        armature = self.import_scene._create_armature(
            bpy.context,
            template,
            record,
            skeleton,
            self.import_scene.ImportOptions(),
        )
        self.assertEqual("OBJECT", armature.mode)
        self.assertEqual([armature], list(template.objects))
        self.assertNotIn(armature.name, bpy.context.scene.collection.objects)
        self.assertEqual(1, len(bpy.data.scenes))

    def test_level_entity_props_share_collection_template(self) -> None:
        from io_scene_killzone2.kz2_assets.core import CoreReference
        from io_scene_killzone2.kz2_assets.level import EntityPlaceHolder
        from io_scene_killzone2.kz2_assets.model import (
            EntityResource,
            ResourcePrefix,
        )
        from io_scene_killzone2.kz2_assets.resolver import ResolvedResource

        identity = (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        )
        translated = (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (2.0, 0.0, 0.0, 1.0),
        )
        null = CoreReference()
        entity_record = types.SimpleNamespace(
            index=99,
            display_id="entity-resource-id",
            type_name="EntityResource",
        )
        entity = ResolvedResource(
            types.SimpleNamespace(
                core=types.SimpleNamespace(source="entities.core")
            ),
            entity_record,
            EntityResource(
                ResourcePrefix("SharedCrate", 0),
                null,
                0,
                null,
                null,
                null,
                (),
                (),
                b"",
            ),
        )
        placeholders = (
            (
                types.SimpleNamespace(
                    index=1,
                    display_id="placement-a-id",
                    type_name="EntityPlaceHolder",
                ),
                EntityPlaceHolder(
                    "Crate A",
                    0,
                    identity,
                    "EntityResource",
                    "SharedCrate",
                    (),
                    (),
                    0,
                ),
            ),
            (
                types.SimpleNamespace(
                    index=2,
                    display_id="placement-b-id",
                    type_name="EntityPlaceHolder",
                ),
                EntityPlaceHolder(
                    "Crate B",
                    0,
                    translated,
                    "EntityResource",
                    "SharedCrate",
                    (),
                    (),
                    0,
                ),
            ),
        )
        collections = [
            bpy.data.collections.new("Section A"),
            bpy.data.collections.new("Section B"),
        ]
        for collection in collections:
            bpy.context.scene.collection.children.link(collection)

        original_resolve = self.import_scene._resolve_named_entity
        original_create = self.import_scene._create_entity_render_objects
        render_calls = 0

        def create_render_objects(collection, placement, *_args, **_kwargs):
            nonlocal render_calls
            render_calls += 1
            mesh = bpy.data.meshes.new("SharedCrateMesh")
            obj = bpy.data.objects.new("SharedCrateMesh", mesh)
            collection.objects.link(obj)
            obj.parent = placement
            return 1

        self.import_scene._resolve_named_entity = lambda *_args: entity
        self.import_scene._create_entity_render_objects = (
            create_render_objects
        )
        result = self.import_scene.ImportResult()
        templates = {}
        try:
            created = sum(
                self.import_scene._create_level_entity_instances(
                    collection,
                    types.SimpleNamespace(
                        core=types.SimpleNamespace(
                            source=f"section-{index}.core"
                        )
                    ),
                    [placeholder],
                    self.import_scene.ImportOptions(),
                    result,
                    None,
                    None,
                    entity_templates=templates,
                )
                for index, (collection, placeholder) in enumerate(
                    zip(collections, placeholders, strict=True)
                )
            )
        finally:
            self.import_scene._resolve_named_entity = original_resolve
            self.import_scene._create_entity_render_objects = original_create

        placements = [bpy.data.objects["Crate A"], bpy.data.objects["Crate B"]]
        self.assertEqual(2, created)
        self.assertEqual(1, render_calls)
        self.assertEqual(1, len(templates))
        self.assertTrue(
            all(obj.instance_type == "COLLECTION" for obj in placements)
        )
        self.assertIs(
            placements[0].instance_collection,
            placements[1].instance_collection,
        )
        self.assertEqual(
            2,
            placements[0].instance_collection[
                "kz2_entity_instance_count"
            ],
        )
        self.assertEqual(1, len(bpy.data.meshes))
        self.assertEqual(1, placements[0]["kz2_object_index"])
        self.assertEqual(2, placements[1]["kz2_object_index"])
        self.assertAlmostEqual(2.0, placements[1].location.x)
        template_root = next(
            obj
            for obj in placements[0].instance_collection.objects
            if obj.get("kz2_entity_template_root")
        )
        self.assertEqual(99, template_root["kz2_object_index"])

    def test_repeated_static_placement_promotes_singleton_to_template(
        self,
    ) -> None:
        from io_scene_killzone2.kz2_assets.core import CoreReference

        identity = (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        )
        translated = (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (3.0, 0.0, 0.0, 1.0),
        )
        model_reference = CoreReference(external_id="shared-model")
        instances = (
            (
                types.SimpleNamespace(
                    index=11,
                    display_id="static-placement-a",
                    type_name="StaticMeshInstance",
                ),
                types.SimpleNamespace(
                    name="Prop A",
                    flags=0,
                    geometry=types.SimpleNamespace(
                        drawable_state=b"",
                        world_node=types.SimpleNamespace(
                            parent=CoreReference(),
                            orientation=identity,
                        ),
                    ),
                    tail=b"",
                    static_model=model_reference,
                    shader_overrides=types.SimpleNamespace(
                        mesh_overrides=()
                    ),
                ),
            ),
            (
                types.SimpleNamespace(
                    index=12,
                    display_id="static-placement-b",
                    type_name="StaticMeshInstance",
                ),
                types.SimpleNamespace(
                    name="Prop B",
                    flags=0,
                    geometry=types.SimpleNamespace(
                        drawable_state=b"",
                        world_node=types.SimpleNamespace(
                            parent=CoreReference(),
                            orientation=translated,
                        ),
                    ),
                    tail=b"",
                    static_model=model_reference,
                    shader_overrides=types.SimpleNamespace(
                        mesh_overrides=()
                    ),
                ),
            ),
        )
        mesh_data = bpy.data.meshes.new("SharedStaticMesh")
        mesh_record = types.SimpleNamespace(index=21)
        mesh_value = types.SimpleNamespace(
            prefix=types.SimpleNamespace(name="SharedStaticMesh"),
            lighting=types.SimpleNamespace(cast_shadows=False),
        )
        leaf = self.import_scene._MeshLeaf(
            types.SimpleNamespace(
                core=types.SimpleNamespace(source="shared-mesh.core")
            ),
            mesh_record,
            mesh_value,
            (),
            None,
            None,
            None,
            (),
            None,
            None,
        )
        mesh_template = self.import_scene._MeshTemplate(
            mesh_data,
            CoreReference(),
            object(),
        )
        collections = [
            bpy.data.collections.new("Static Section A"),
            bpy.data.collections.new("Static Section B"),
        ]
        for collection in collections:
            bpy.context.scene.collection.children.link(collection)

        original_resolve = self.import_scene._resolve_mesh_leaves
        original_templates = self.import_scene._static_mesh_templates
        original_fake_shadow = self.import_scene._is_fake_shadow_mesh
        self.import_scene._resolve_mesh_leaves = (
            lambda *_args, **_kwargs: (leaf,)
        )
        self.import_scene._static_mesh_templates = (
            lambda *_args, **_kwargs: (mesh_template,)
        )
        self.import_scene._is_fake_shadow_mesh = (
            lambda *_args, **_kwargs: False
        )
        result = self.import_scene.ImportResult()
        templates = {}
        options = self.import_scene.ImportOptions()
        try:
            first_created = self.import_scene._create_level_static_instances(
                collections[0],
                object(),
                [instances[0]],
                options,
                result,
                None,
                None,
                instance_templates=templates,
            )
            first = bpy.data.objects["Prop A"]
            self.assertEqual(1, first_created)
            self.assertEqual("NONE", first.instance_type)
            self.assertEqual(2, len(collections[0].objects))

            second_created = self.import_scene._create_level_static_instances(
                collections[1],
                object(),
                [instances[1]],
                options,
                result,
                None,
                None,
                instance_templates=templates,
            )
        finally:
            self.import_scene._resolve_mesh_leaves = original_resolve
            self.import_scene._static_mesh_templates = original_templates
            self.import_scene._is_fake_shadow_mesh = original_fake_shadow

        second = bpy.data.objects["Prop B"]
        self.assertEqual(1, second_created)
        self.assertEqual(1, len(templates))
        self.assertEqual("COLLECTION", first.instance_type)
        self.assertEqual("COLLECTION", second.instance_type)
        self.assertIs(first.instance_collection, second.instance_collection)
        self.assertEqual(
            2,
            first.instance_collection["kz2_static_instance_count"],
        )
        self.assertEqual(1, len(collections[0].objects))
        self.assertEqual(1, len(collections[1].objects))
        self.assertEqual(1, len(bpy.data.meshes))
        shared_mesh_objects = [
            obj
            for obj in bpy.data.objects
            if obj.type == "MESH"
        ]
        self.assertEqual(1, len(shared_mesh_objects))
        self.assertTrue(
            shared_mesh_objects[0]["kz2_static_instance_template_object"]
        )
        self.assertFalse(shared_mesh_objects[0].visible_shadow)
        self.assertNotIn("kz2_object_index", shared_mesh_objects[0])
        self.assertEqual(11, first["kz2_object_index"])
        self.assertEqual(12, second["kz2_object_index"])
        self.assertAlmostEqual(3.0, second.location.x)

    def test_instance_material_override_keeps_object_attribution(self) -> None:
        from io_scene_killzone2.import_materials import MaterialOverride
        from io_scene_killzone2.kz2_assets.core import CoreReference

        base = bpy.data.materials.new("BaseMaterial")
        override = bpy.data.materials.new("SharedOverride")
        mesh = bpy.data.meshes.new("OverrideMesh")
        mesh.materials.append(base)
        obj = bpy.data.objects.new("OverrideObject", mesh)
        bpy.context.scene.collection.objects.link(obj)

        model_reference = CoreReference(local_index=3)
        effect_reference = CoreReference(local_index=7)
        effect_override = types.SimpleNamespace(
            render_effect=effect_reference,
            texture_overrides=(),
            variable_overrides=(object(),),
        )
        instance = types.SimpleNamespace(
            static_model=model_reference,
            shader_overrides=types.SimpleNamespace(
                mesh_overrides=(
                    types.SimpleNamespace(
                        mesh=model_reference,
                        hierarchy_path=(1, 2),
                        render_effect_overrides=(effect_override,),
                    ),
                )
            ),
        )
        material_builder = types.SimpleNamespace(
            material_with_overrides=lambda *_args, **_kwargs: MaterialOverride(
                override, (0.5, 0.25, 0.125, 0.75)
            )
        )

        def resolve(wrapper_path):
            return self.import_scene._resolve_instance_material_override(
                effect_reference,
                object(),
                instance,
                types.SimpleNamespace(wrapper_path=wrapper_path),
                42,
                material_builder,
            )

        self.assertIsNone(resolve((1, 3)))
        self.import_scene._assign_instance_material_override(
            obj, resolve((1, 2)), 42
        )

        self.assertEqual("OBJECT", obj.material_slots[0].link)
        self.assertIs(override, obj.material_slots[0].material)
        self.assertEqual(42, obj["kz2_material_override_instance"])
        self.assertEqual(
            override.name,
            obj["kz2_material_override_material"],
        )
        self.assertEqual([0.5, 0.25, 1.0], list(obj["kz2_lightmap_scale"]))
        self.assertEqual([0.125, 0.75, 0.0], list(obj["kz2_lightmap_offset"]))

    def test_skin_weights_are_batched_without_changing_values(self) -> None:
        mesh = bpy.data.meshes.new("skin_test")
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], (), [(0, 1, 2)])
        obj = bpy.data.objects.new("skin_test", mesh)
        vertex = types.SimpleNamespace
        vertices = (
            vertex(bone_indices=(0, 1, 2), weights=(0.5, 0.25, 0.25)),
            vertex(bone_indices=(1, 1, 0), weights=(0.5, 0.25, 0.0)),
            vertex(bone_indices=(2, 9, 0), weights=(1.0, 0.5, 0.0)),
        )
        result = self.import_scene.ImportResult()
        weighted_bones = self.import_scene._add_skin_weights(
            obj,
            vertices,
            types.SimpleNamespace(bone_names=("a", "b", "c")),
            result,
        )

        def weights(index: int) -> dict[str, float]:
            return {
                obj.vertex_groups[group.group].name: round(group.weight, 6)
                for group in mesh.vertices[index].groups
            }

        self.assertEqual({"a": 0.5, "b": 0.25, "c": 0.25}, weights(0))
        self.assertEqual({"b": 0.75}, weights(1))
        self.assertEqual({"c": 1.0}, weights(2))
        self.assertEqual({"a", "b", "c"}, weighted_bones)
        self.assertEqual(1, len(result.warnings))
        self.assertIn("[9]", result.warnings[0])

    def test_fake_shadow_mesh_import_is_disabled_by_default(self) -> None:
        self.assertFalse(
            self.import_scene.ImportOptions().import_fake_shadow_meshes
        )

    def test_long_warning_lists_are_kept_in_a_text_block(self) -> None:
        from io_scene_killzone2 import operators

        reports = []
        operator = types.SimpleNamespace(
            report=lambda level, message: reports.append((level, message))
        )
        result = self.import_scene.ImportResult(
            warnings=[f"warning {index}" for index in range(12)]
        )
        with self.assertLogs(operators._LOG, level="WARNING"):
            for _ in range(2):
                operators._report_import_result(operator, result)
        lines = bpy.data.texts["KZ2 Import Report"].as_string().split()
        self.assertEqual(12 * ["warning"], lines[::2])
        self.assertEqual(1, len(bpy.data.texts))
        self.assertEqual(12, len(reports) // 2)
        self.assertIn("2 more warnings", reports[10][1])

    def test_repeated_warnings_are_reported_once(self) -> None:
        from io_scene_killzone2 import operators

        reports = []
        operator = types.SimpleNamespace(
            report=lambda level, message: reports.append((level, message))
        )
        result = self.import_scene.ImportResult(
            warnings=["missing marker", "other", *["missing marker"] * 11]
        )
        with self.assertLogs(operators._LOG, level="WARNING"):
            operators._report_import_result(operator, result)
        self.assertEqual(
            ["missing marker (12 times)", "other"],
            [message for level, message in reports if level == {"WARNING"}],
        )
        self.assertNotIn("KZ2 Import Report", bpy.data.texts)

    def test_action_joint_mismatch_fails_before_creating_data(self) -> None:
        armature = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
        bpy.context.scene.collection.objects.link(armature)
        clip_type = type("FakeClip", (), {"joint_count": 2, "sample_frequency": 30.0})
        original = self.import_scene.EdgeAnimation
        self.import_scene.EdgeAnimation = clip_type
        try:
            with self.assertRaises(ValueError):
                self.import_scene._create_action(
                    armature,
                    (),
                    types.SimpleNamespace(index=0, display_id="00000000"),
                    types.SimpleNamespace(clip=clip_type(), prefix=None),
                    1.0,
                    24.0,
                )
        finally:
            self.import_scene.EdgeAnimation = original
        self.assertEqual(0, len(bpy.data.actions))
        self.assertIsNone(armature.animation_data)

    def test_generated_images_pack_in_memory(self) -> None:
        from io_scene_killzone2.import_materials import _pack_image

        for is_float, suffix, file_format in (
            (False, ".png", "PNG"),
            (True, ".exr", "OPEN_EXR"),
        ):
            image = bpy.data.images.new(
                f"pack_{suffix}",
                4,
                4,
                alpha=True,
                float_buffer=is_float,
            )
            image.alpha_mode = "CHANNEL_PACKED"
            image.pixels.foreach_set([0.5, 0.5, 0.5, 0.25] * 16)
            _pack_image(image, filename="KZ2_test", is_float=is_float)
            self.assertIsNotNone(image.packed_file)
            self.assertFalse(image.has_data)
            self.assertAlmostEqual(0.5, image.pixels[0], delta=0.01)
            self.assertAlmostEqual(0.25, image.pixels[3], delta=0.01)
            self.assertEqual(file_format, image.file_format)
            self.assertEqual(f"//KZ2_test{suffix}", image.filepath_raw)



def _light(**changes):
    from io_scene_killzone2.kz2_assets.core import CoreReference
    from io_scene_killzone2.kz2_assets.level import Light

    values = {
        "geometry": None,
        "name": "",
        "name_is_identifier": 0,
        "lit_flag": 2,
        "falloff_type": 0,
        "influence_accuracy": 0,
        "resource": CoreReference(),
        "diffuse": (255, 51, 0, 255),
        "intensity": 2.0,
        "emit_diffuse": True,
        "emit_specular": True,
        "cast_shadows": True,
        "corona": CoreReference(),
    }
    return Light(**(values | changes))


@unittest.skipUnless(bpy is not None, "requires Blender's bpy module")
class LevelLightTests(unittest.TestCase):
    def setUp(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        from io_scene_killzone2 import level_lights

        self.lights = level_lights
        self.record = types.SimpleNamespace(index=7, type_name="SpotLight")

    def create(self, decoded, matrix=None, *, scale=1.0, basis=None):
        from mathutils import Matrix

        obj = self.lights.create_level_light(
            bpy.context.scene.collection,
            self.record,
            decoded,
            matrix or Matrix.Identity(4),
            global_scale=scale,
            axis_basis=basis,
        )
        bpy.context.view_layer.update()
        return obj

    def direction(self, obj):
        from mathutils import Vector

        return tuple(
            round(item, 5)
            for item in obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))
        )

    def spot(self, light=None, **changes):
        from io_scene_killzone2.kz2_assets.core import CoreReference
        from io_scene_killzone2.kz2_assets.level import SpotLight

        values = {
            "light": light or _light(falloff_type=1),
            "shadow": None,
            "cone_angle": 90.0,
            "hotspot_angle": 60.0,
            "near_range": 1.0,
            "far_range": 9.0,
            "depth_fade_ratio": 0.95,
            "projector_texture": CoreReference(external_id="cookie"),
        }
        return SpotLight(**(values | changes))

    def test_attenuation_matches_the_retail_shaders(self) -> None:
        omni = self.lights.omni_attenuation
        self.assertEqual(1.0, omni(0.0, 4.0, 0.0))
        self.assertEqual(0.5, omni(2.0, 4.0, 0.0))
        self.assertEqual(1.0, omni(2.0, 4.0, 0.5))
        self.assertEqual(0.0, omni(5.0, 4.0, 0.0))
        self.assertEqual(1.0, omni(1.0, 4.0, 1.0))
        self.assertEqual(
            [1.0, 0.25, 0.0625],
            [self.lights.spot_attenuation(4.0, falloff) for falloff in range(3)],
        )

    def test_spot_light(self) -> None:
        obj = self.create(self.spot(), scale=2.0)
        light = obj.data
        self.assertEqual("SPOT", light.type)
        self.assertEqual("SpotLight_00007", obj.name)
        self.assertEqual((0.0, 1.0, 0.0), self.direction(obj))
        self.assertAlmostEqual(math.radians(90.0), light.spot_size, places=5)
        self.assertAlmostEqual(18.0, light.cutoff_distance, places=5)
        # At 3 m, the middle of 1..9 m, the shader gives 2.0 / 3.
        irradiance = light.energy / (4.0 * math.pi**2 * (3.0 * 2.0) ** 2)
        self.assertAlmostEqual(2.0 / 3.0, irradiance, places=5)
        # Blender's blend ends where the shader's hotspot cosine is reached.
        cone = math.cos(math.radians(45.0))
        self.assertAlmostEqual(
            math.cos(math.radians(30.0)),
            cone + light.spot_blend * (1.0 - cone),
            places=5,
        )
        self.assertEqual("cookie", obj["kz2_light_projector_texture"])
        for observed, expected in zip(light.color, (1.0, 0.2, 0.0), strict=True):
            self.assertAlmostEqual(expected, observed)

    def test_omni_light_fades_out_at_its_radius(self) -> None:
        from io_scene_killzone2.kz2_assets.level import OmniLight

        obj = self.create(
            OmniLight(_light(cast_shadows=False), None, 0.0, 4.0, 0.0, 0.0)
        )
        self.assertEqual("POINT", obj.data.type)
        self.assertFalse(obj.data.use_shadow)
        self.assertEqual(4.0, obj.data.cutoff_distance)
        self.assertAlmostEqual(
            2.0 * 0.5 * 4.0 * math.pi**2 * 2.0**2, obj.data.energy, places=3
        )

    def test_sun_light_and_axis_conversion(self) -> None:
        from mathutils import Matrix

        from io_scene_killzone2.kz2_assets.level import SunLight

        sun = SunLight(_light(lit_flag=1), 0.0, 100.0, 0.0, 0, b"")
        obj = self.create(sun)
        self.assertEqual("SUN", obj.data.type)
        self.assertAlmostEqual(2.0 * math.pi, obj.data.energy, places=5)
        # A light that the game only bakes stays available but hidden.
        self.assertTrue(obj.hide_render)

        from io_scene_killzone2.import_scene import (
            ImportOptions,
            _level_matrix,
            _map_coordinate_basis,
        )

        rows = Matrix.Rotation(math.radians(90.0), 4, "Z").transposed()
        basis = _map_coordinate_basis()
        plain = self.create(sun, _level_matrix(rows, ImportOptions()))
        converted = self.create(
            sun,
            _level_matrix(rows, ImportOptions(convert_map_axes=True)),
            basis=basis,
        )
        self.assertEqual((-1.0, 0.0, 0.0), self.direction(plain))
        from mathutils import Vector

        self.assertEqual(
            tuple(round(x, 5) for x in basis @ Vector(self.direction(plain))),
            self.direction(converted),
        )


if __name__ == "__main__":
    unittest.main()
