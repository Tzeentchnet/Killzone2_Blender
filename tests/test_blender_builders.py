"""Synthetic Blender-side builder tests.

These run under Blender's bundled Python or the ``bpy`` wheel from PyPI
(``pip install bpy==5.2.*``) and need no game data.
"""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


def _mesh_inputs(import_scene, vertex_semantic):
    positions = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)]
    normals = [(0.0, 0.0, 1.0)] * 4
    colors = [
        (0.1, 0.2, 0.3, 0.4),
        (0.5, 0.6, 0.7, 0.8),
        (0.9, 1.0, 0.1, 0.2),
        (0.3, 0.4, 0.5, 0.6),
    ]
    # Packed level UV0: lightmap XY plus a pre-flipped diffuse pair in ZW.
    uv0 = [(0.1, 0.2, 0.3, 0.4), (0.5, 0.6, 0.7, 0.8), (0.9, 0.1, 0.2, 0.3), (0.4, 0.5, 0.6, 0.7)]
    uv1 = [(0.25, 0.75), (0.5, 0.5), (0.75, 0.25), (1.0, 0.0)]
    streams = {
        vertex_semantic.POSITION: positions,
        vertex_semantic.NORMAL: normals,
        vertex_semantic.COLOR: colors,
        vertex_semantic.UV0: uv0,
        vertex_semantic.UV1: uv1,
    }
    return streams, types.SimpleNamespace(base_vertex=0), types.SimpleNamespace(
        indexes=(0, 1, 2, 1, 3, 2)
    )


@unittest.skipUnless(bpy is not None, "requires Blender's bpy module")
class BlenderBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        from io_scene_killzone2 import import_scene

        self.import_scene = import_scene

    def test_mesh_uv_layers_match_per_loop_conversion(self) -> None:
        from io_scene_killzone2.kz2_assets.geometry import blender_uv_pairs
        from io_scene_killzone2.kz2_assets.model import VertexSemantic

        streams, primitive, index_array = _mesh_inputs(
            self.import_scene,
            VertexSemantic,
        )
        original = self.import_scene.decode_semantic
        self.import_scene.decode_semantic = lambda _array, semantic: streams.get(
            semantic
        )
        try:
            mesh = self.import_scene._create_mesh_data(
                "uv_test",
                primitive,
                object(),
                index_array,
                self.import_scene.ImportOptions(flip_uv_v=True),
            )
        finally:
            self.import_scene.decode_semantic = original

        self.assertEqual(
            ["UV0", "DiffuseUV", "UV1"],
            [layer.name for layer in mesh.uv_layers],
        )
        self.assertEqual("DiffuseUV", mesh.uv_layers.active.name)
        self.assertTrue(all(polygon.use_smooth for polygon in mesh.polygons))
        self.assertIsNone(mesh.attributes.get("sharp_face"))
        color_attribute = mesh.color_attributes["KZ2Color"]
        self.assertEqual("CORNER", color_attribute.domain)
        self.assertEqual("FLOAT_COLOR", color_attribute.data_type)
        for loop in mesh.loops:
            vertex = loop.vertex_index
            for observed, expected in zip(
                color_attribute.data[loop.index].color,
                streams[VertexSemantic.COLOR][vertex],
            ):
                self.assertAlmostEqual(expected, observed, places=6)
            lightmap, diffuse = blender_uv_pairs(streams[VertexSemantic.UV0][vertex], flip_v=True)
            secondary, _ = blender_uv_pairs(streams[VertexSemantic.UV1][vertex], flip_v=True)
            for name, expected in (("UV0", lightmap), ("DiffuseUV", diffuse), ("UV1", secondary)):
                observed = mesh.uv_layers[name].data[loop.index].uv
                self.assertAlmostEqual(expected[0], observed[0], places=6)
                self.assertAlmostEqual(expected[1], observed[1], places=6)

    def test_mesh_builder_repairs_duplicate_triangles(self) -> None:
        from io_scene_killzone2.kz2_assets.model import VertexSemantic

        streams, primitive, _index_array = _mesh_inputs(
            self.import_scene,
            VertexSemantic,
        )
        index_array = types.SimpleNamespace(
            indexes=(0, 1, 2, 2, 0, 1, 1, 3, 2)
        )
        original = self.import_scene.decode_semantic
        self.import_scene.decode_semantic = lambda _array, semantic: streams.get(
            semantic
        )
        try:
            with self.assertLogs(
                self.import_scene._LOG,
                level="WARNING",
            ) as captured:
                mesh = self.import_scene._create_mesh_data(
                    "duplicate_test",
                    primitive,
                    object(),
                    index_array,
                    self.import_scene.ImportOptions(),
                )
        finally:
            self.import_scene.decode_semantic = original

        self.assertEqual(2, len(mesh.polygons))
        self.assertFalse(mesh.validate(clean_customdata=False))
        self.assertIn(
            "duplicate_test: repaired invalid or duplicate triangle geometry",
            captured.output[0],
        )

    def test_mesh_without_custom_normals_remains_flat_shaded(self) -> None:
        from io_scene_killzone2.kz2_assets.model import VertexSemantic

        streams, primitive, index_array = _mesh_inputs(
            self.import_scene,
            VertexSemantic,
        )
        streams.pop(VertexSemantic.NORMAL)
        original = self.import_scene.decode_semantic
        self.import_scene.decode_semantic = lambda _array, semantic: streams.get(
            semantic
        )
        try:
            mesh = self.import_scene._create_mesh_data(
                "flat_test",
                primitive,
                object(),
                index_array,
                self.import_scene.ImportOptions(),
            )
        finally:
            self.import_scene.decode_semantic = original

        self.assertTrue(all(not polygon.use_smooth for polygon in mesh.polygons))
        self.assertIsNotNone(mesh.attributes.get("sharp_face"))

    def test_mesh_builder_retains_python_fallback(self) -> None:
        from io_scene_killzone2.kz2_assets.model import VertexSemantic

        streams, primitive, index_array = _mesh_inputs(
            self.import_scene,
            VertexSemantic,
        )
        original_decode = self.import_scene.decode_semantic
        original_numpy = self.import_scene._numpy
        self.import_scene.decode_semantic = lambda _array, semantic: streams.get(
            semantic
        )
        self.import_scene._numpy = None
        try:
            mesh = self.import_scene._create_mesh_data(
                "python_fallback_test",
                primitive,
                object(),
                index_array,
                self.import_scene.ImportOptions(),
            )
        finally:
            self.import_scene.decode_semantic = original_decode
            self.import_scene._numpy = original_numpy

        self.assertEqual(4, len(mesh.vertices))
        self.assertEqual(2, len(mesh.polygons))
        self.assertEqual(
            ["UV0", "DiffuseUV", "UV1"],
            [layer.name for layer in mesh.uv_layers],
        )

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
            prefix=types.SimpleNamespace(name="SharedStaticMesh")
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
        self.assertNotIn("kz2_object_index", shared_mesh_objects[0])
        self.assertEqual(11, first["kz2_object_index"])
        self.assertEqual(12, second["kz2_object_index"])
        self.assertAlmostEqual(3.0, second.location.x)

    def test_instance_material_override_keeps_object_attribution(self) -> None:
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
            material_with_overrides=lambda *_args, **_kwargs: override
        )

        self.import_scene._apply_instance_material_overrides(
            obj,
            effect_reference,
            object(),
            instance,
            types.SimpleNamespace(wrapper_path=(1, 2)),
            42,
            material_builder,
        )

        self.assertEqual("OBJECT", obj.material_slots[0].link)
        self.assertIs(override, obj.material_slots[0].material)
        self.assertEqual(42, obj["kz2_material_override_instance"])
        self.assertEqual(
            override.name,
            obj["kz2_material_override_material"],
        )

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
            image.pixels.foreach_set([0.5] * 64)
            _pack_image(image, filename="KZ2_test", is_float=is_float)
            self.assertIsNotNone(image.packed_file)
            self.assertEqual(file_format, image.file_format)
            self.assertEqual(f"//KZ2_test{suffix}", image.filepath_raw)


if __name__ == "__main__":
    unittest.main()
