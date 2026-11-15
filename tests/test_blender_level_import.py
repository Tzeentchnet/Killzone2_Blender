from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


@unittest.skipUnless(
    bpy is not None
    and os.environ.get("KZ2_PSARC")
    and os.environ.get("KZ2_RESOURCE_INDEX"),
    "requires Blender, KZ2_PSARC, and KZ2_RESOURCE_INDEX",
)
class BlenderLevelImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from io_scene_killzone2.kz2_assets.level_catalog import (
            scan_level_catalog,
        )

        cls.archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        cls.levels = {
            level.key: level
            for level in scan_level_catalog(cls.archive_path)
        }

    def setUp(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def tearDown(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_imports_campaign_section_from_psarc(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_level,
        )

        archive_path = self.archive_path
        level = self.levels["campaign:corinth_river"]
        section_index = next(
            index
            for index, section in enumerate(level.sections)
            if section.display_name == "07 Tunnel"
        )

        result = import_psarc_level(
            bpy.context,
            archive_path,
            level,
            section_index,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ["KZ2_RESOURCE_INDEX"],
                import_materials=False,
                import_level_entities=False,
            ),
        )

        self.assertEqual(252, result.level_instances)
        self.assertEqual(0, result.entity_instances)
        self.assertGreater(result.meshes, 0)
        collection = next(
            value
            for value in bpy.data.collections
            if value.get("kz2_level_key") == "campaign:corinth_river"
        )
        self.assertEqual(
            "LocalCachePS3/lumps/Levels.Single_Player.Optimized."
            "Corinth_River_Optimized.core",
            collection["kz2_level_root"],
        )
        self.assertIn("07 Tunnel", collection.children)

    def test_imports_entire_campaign_placement_hierarchy(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_level,
        )

        archive_path = self.archive_path
        level = self.levels["campaign:corinth_river"]

        result = import_psarc_level(
            bpy.context,
            archive_path,
            level,
            None,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ["KZ2_RESOURCE_INDEX"],
                import_static_meshes=False,
                import_skinned_meshes=False,
                import_skeletons=False,
                import_animations=False,
                import_materials=False,
                import_level_entities=False,
            ),
        )

        self.assertEqual(0, result.meshes)
        self.assertEqual(3379, result.level_instances)
        self.assertEqual(0, result.entity_instances)
        collection = next(
            value
            for value in bpy.data.collections
            if value.get("kz2_level_key") == level.key
        )
        children = {value.name: value for value in collection.children}
        self.assertEqual(
            {
                "01 Beach",
                "02 Facility",
                "04 Overlook",
                "05 Yard",
                "06 Dam",
                "07 Tunnel",
                "The New Sun",
                "The New Sun Mirror",
                "The New Sun Outro",
                "Shared",
            },
            set(children),
        )
        for section_name in (
            "01 Beach",
            "02 Facility",
            "04 Overlook",
            "05 Yard",
            "06 Dam",
            "07 Tunnel",
            "The New Sun",
            "The New Sun Mirror",
            "Shared",
        ):
            with self.subTest(section=section_name):
                self.assertGreater(len(children[section_name].objects), 0)
        self.assertEqual(0, len(children["The New Sun Outro"].objects))
        self.assertIn(
            "The New Sun Outro",
            children["Shared"]["kz2_level_sections"],
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_imports_dedicated_skybox_geometry(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_level,
        )
        from io_scene_killzone2.kz2_assets.level_catalog import (
            LEVEL_KIND_CAMPAIGN,
            CachedLevel,
            CachedLevelSection,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        skybox_path = (
            "LocalCachePS3/lumps/levels.single_player.corinth_river."
            "section_thenewsun.cutscenes.assets_optimized_skybox.core"
        )
        level = CachedLevel(
            key="campaign:corinth_river_skybox_test",
            kind=LEVEL_KIND_CAMPAIGN,
            display_name="Corinth River Skybox Test",
            root_path=skybox_path,
            sections=(
                CachedLevelSection(
                    key="skybox",
                    display_name="Skybox",
                    core_paths=(skybox_path,),
                ),
            ),
        )

        result = import_psarc_level(
            bpy.context,
            archive_path,
            level,
            0,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ["KZ2_RESOURCE_INDEX"],
            ),
        )

        self.assertEqual(217, result.level_instances)
        self.assertEqual(50, result.entity_instances)
        self.assertGreater(result.meshes, 0)
        self.assertGreater(result.materials, 0)
        self.assertGreater(result.images, 0)
        ship_materials = {
            "KZ2_b84dd80684c0_T00": (
                "isa_cruiser_masked_deferred",
                "DiffuseUV",
                "ea36ad5ebc9c883dc442af553dc533cf",
            ),
            "KZ2_f4420075d2bb_T00": (
                "isa_cruiser_layered_deferred",
                "DiffuseUV",
                "08c0617c2127c68dd66f08122aa60578",
            ),
            "KZ2_deb08015ce36_T00": (
                "isa_cruiser_layered_deferred",
                "DiffuseUV",
                "9b7294a2ef4914c199d3591d63d50bc0",
            ),
            "KZ2_b932de375550_T00": (
                "isa_cruiser_layered_deferred",
                "DiffuseUV",
                "ea36ad5ebc9c883dc442af553dc533cf",
            ),
        }
        for material_name, (
            profile_id,
            uv_map,
            texture_id,
        ) in ship_materials.items():
            with self.subTest(material=material_name):
                material = bpy.data.materials.get(material_name)
                self.assertIsNotNone(material)
                self.assertEqual(profile_id, material["kz2_profile_id"])
                self.assertEqual("proven", material["kz2_profile_status"])
                self.assertEqual(
                    "inSampler1",
                    material["kz2_preview_base_color"],
                )
                self.assertEqual(
                    "shader_profile",
                    material["kz2_preview_base_color_source"],
                )
                self.assertEqual(uv_map, material["kz2_preview_uv_map"])
                self.assertTrue(material["kz2_preview_diffuse_v_flip"])
                principled = next(
                    node
                    for node in material.node_tree.nodes
                    if node.bl_idname == "ShaderNodeBsdfPrincipled"
                )
                base_color = principled.inputs["Base Color"]
                self.assertTrue(base_color.is_linked)
                texture_node = base_color.links[0].from_node
                self.assertEqual("inSampler1", texture_node["kz2_sampler"])
                self.assertEqual(
                    texture_id,
                    texture_node.image["kz2_object_id"],
                )
                self.assertEqual(
                    texture_node,
                    material.node_tree.nodes.active,
                )
                mapping = texture_node.inputs["Vector"].links[0].from_node
                self.assertEqual("KZ2_DiffuseUVTransform", mapping.name)
                uv_node = mapping.inputs["Vector"].links[0].from_node
                self.assertEqual(
                    uv_map,
                    uv_node.uv_map,
                )
                if profile_id == "isa_cruiser_layered_deferred":
                    self.assertEqual(
                        "inSampler5",
                        material["kz2_profile_normal_sampler"],
                    )
                    self.assertEqual(
                        "inSampler6",
                        material["kz2_profile_detail_normal_sampler"],
                    )
                    self.assertEqual(
                        "inSampler3",
                        material["kz2_profile_material_sampler"],
                    )
                    self.assertEqual(
                        "inSampler4",
                        material["kz2_profile_reflection_sampler"],
                    )
                    self.assertEqual(
                        "KZ2_NormalMap",
                        principled.inputs["Normal"]
                        .links[0]
                        .from_node.name,
                    )
                    self.assertFalse(
                        principled.inputs["Roughness"].is_linked
                    )
                    self.assertFalse(
                        principled.inputs[
                            "Specular IOR Level"
                        ].is_linked
                    )
                    detail_node = next(
                        node
                        for node in material.node_tree.nodes
                        if node.get("kz2_sampler") == "inSampler6"
                    )
                    self.assertFalse(
                        any(
                            output.is_linked
                            for output in detail_node.outputs
                        )
                    )

        sky_materials = {
            "StaticMeshResource_12_P00": (
                "new_sun_billboard_alpha",
                "KZ2_00_inSampler0",
                "KZ2_00_inSampler0",
                False,
            ),
            "StaticMeshResource_17_P00": (
                "new_sun_vertex_alpha",
                "KZ2_00_inSampler0",
                "KZ2_NewSunVertexAlpha",
                True,
            ),
            "StaticMeshResource_25_P00": (
                "new_sun_vertex_alpha",
                "KZ2_00_inSampler0",
                "KZ2_NewSunVertexAlpha",
                True,
            ),
            "StaticMeshResource_37_P01": (
                "new_sun_layered_sky",
                "KZ2_NewSunSkyFinalColor",
                "KZ2_NewSunSkyAlpha",
                True,
            ),
            "StaticMeshResource_47_P00": (
                "new_sun_vertex_masked",
                "KZ2_NewSunVertexColorModulate",
                "KZ2_NewSunInverseAlpha",
                True,
            ),
        }
        for mesh_name, (
            profile_id,
            color_node,
            alpha_node,
            has_vertex_color,
        ) in sky_materials.items():
            with self.subTest(mesh=mesh_name):
                mesh = bpy.data.meshes.get(mesh_name)
                self.assertIsNotNone(mesh)
                self.assertEqual(
                    has_vertex_color,
                    mesh.color_attributes.get("KZ2Color") is not None,
                )
                self.assertEqual(1, len(mesh.materials))
                material = mesh.materials[0]
                self.assertEqual(profile_id, material["kz2_profile_id"])
                self.assertEqual("proven", material["kz2_profile_status"])
                self.assertEqual("BLENDED", material.surface_render_method)
                principled = next(
                    node
                    for node in material.node_tree.nodes
                    if node.bl_idname == "ShaderNodeBsdfPrincipled"
                )
                self.assertEqual(
                    color_node,
                    principled.inputs["Base Color"]
                    .links[0]
                    .from_node.name,
                )
                self.assertEqual(
                    alpha_node,
                    principled.inputs["Alpha"].links[0].from_node.name,
                )

        layered = bpy.data.meshes[
            "StaticMeshResource_37_P01"
        ].materials[0]
        self.assertEqual(
            {f"inSampler{index}" for index in range(8)},
            {
                node.get("kz2_sampler")
                for node in layered.node_tree.nodes
                if node.get("kz2_sampler") is not None
            },
        )
        self.assertEqual(
            "KZ2Color",
            layered.node_tree.nodes["KZ2_VertexColor"].layer_name,
        )

    def test_imports_multiplayer_map_placements_from_psarc(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_level,
        )

        archive_path = self.archive_path
        level = self.levels["multiplayer:mp_level_07"]

        result = import_psarc_level(
            bpy.context,
            archive_path,
            level,
            0,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ["KZ2_RESOURCE_INDEX"],
                import_static_meshes=False,
                import_skinned_meshes=False,
                import_skeletons=False,
                import_animations=False,
                import_materials=False,
                import_level_entities=False,
            ),
        )

        placements = [
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_type") == "StaticMeshInstance"
        ]
        self.assertEqual(0, result.meshes)
        self.assertEqual(295, result.level_instances)
        self.assertEqual(0, result.entity_instances)
        self.assertEqual(295, len(placements))
        self.assertTrue(all(obj.type == "EMPTY" for obj in placements))
        self.assertEqual(0, len(bpy.data.meshes))
        self.assertEqual(
            295,
            len(
                {
                    int(obj["kz2_object_index"])
                    for obj in placements
                }
            ),
        )
        self.assertTrue(
            all(
                "kz2_flags" in obj
                and "kz2_drawable_fields" in obj
                and "kz2_tail_fields" in obj
                for obj in placements
            )
        )
        self.assertTrue(
            any(
                collection.get("kz2_level_key") == level.key
                for collection in bpy.data.collections
            )
        )
        self.assertFalse(
            any(
                "no supported render placements" in warning
                for warning in result.warnings
            )
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_imports_multiplayer_map_geometry_from_psarc(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_level,
        )

        archive_path = self.archive_path
        level = self.levels["multiplayer:mp_level_07"]

        result = import_psarc_level(
            bpy.context,
            archive_path,
            level,
            0,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ["KZ2_RESOURCE_INDEX"],
                import_materials=False,
                import_level_entities=False,
            ),
        )

        self.assertEqual(295, result.level_instances)
        self.assertEqual(0, result.entity_instances)
        self.assertGreater(result.meshes, 0)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
