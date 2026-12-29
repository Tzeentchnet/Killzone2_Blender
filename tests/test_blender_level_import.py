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
        self.assertEqual(221, result.lights)
        self.assertGreater(result.meshes, 0)
        self.assertGreater(result.materials, 0)
        self.assertGreater(result.images, 0)

        ship_materials = {
            "KZ2_b84dd80684c0_T00": ("inSampler0, inSampler1", ""),
            "KZ2_f4420075d2bb_T00": (
                "inSampler0, inSampler1, inSampler2",
                "inSampler5, inSampler6",
            ),
            "KZ2_deb08015ce36_T00": (
                "inSampler1, inSampler0, inSampler2",
                "inSampler5, inSampler6",
            ),
            "KZ2_b932de375550_T00": (
                "inSampler0, inSampler1, inSampler2",
                "inSampler5, inSampler6",
            ),
        }
        for material_name, (colors, normals) in ship_materials.items():
            with self.subTest(material=material_name):
                material = bpy.data.materials[material_name]
                self.assertEqual("measured", material["kz2_preview_status"])
                self.assertEqual(colors, material["kz2_color_samplers"])
                self.assertEqual(
                    normals,
                    material.get("kz2_normal_samplers", ""),
                )
                nodes = material.node_tree.nodes
                surface = nodes["KZ2_Surface"]
                for name in ("Base Color", "Roughness", "Specular IOR Level"):
                    self.assertTrue(surface.inputs[name].is_linked, name)
                self.assertEqual(
                    bool(normals),
                    surface.inputs["Normal"].is_linked,
                )
                # The dirt mask uses the first UV pair, the panels the second.
                for sampler, uv_map in (
                    ("inSampler0", "UV0"),
                    ("inSampler1", "DiffuseUV"),
                ):
                    texture = next(
                        node for node in nodes if node.get("kz2_sampler") == sampler
                    )
                    self.assertEqual(
                        uv_map,
                        texture.inputs["Vector"].links[0].from_node.uv_map,
                    )

        # The sky is unlit: colour is emitted and opacity is blended.
        sky_materials = {
            "StaticMeshResource_12_P00": (
                "KZ2_00_inSampler0",
                "KZ2_00_inSampler0",
                False,
            ),
            "StaticMeshResource_17_P00": (
                "KZ2_00_inSampler0",
                "KZ2_Opacity_Multiply",
                True,
            ),
            "StaticMeshResource_25_P00": (
                "KZ2_00_inSampler0",
                "KZ2_Opacity_Multiply",
                True,
            ),
            "StaticMeshResource_37_P01": (
                "KZ2_NewSunSkyFinalColor",
                "KZ2_NewSunSkyAlpha",
                True,
            ),
            "StaticMeshResource_47_P00": (
                "KZ2_Emission_Multiply",
                "KZ2_InverseOpacity",
                True,
            ),
        }
        for mesh_name, (
            color_node,
            alpha_node,
            has_vertex_color,
        ) in sky_materials.items():
            with self.subTest(mesh=mesh_name):
                mesh = bpy.data.meshes[mesh_name]
                self.assertEqual(
                    has_vertex_color,
                    mesh.color_attributes.get("KZ2Color") is not None,
                )
                self.assertEqual(1, len(mesh.materials))
                material = mesh.materials[0]
                self.assertTrue(material["kz2_unlit"])
                self.assertEqual("BLENDED", material.surface_render_method)
                surface = material.node_tree.nodes["KZ2_Surface"]
                self.assertEqual(
                    color_node,
                    surface.inputs["Emission Color"].links[0].from_node.name,
                )
                self.assertEqual(
                    alpha_node,
                    surface.inputs["Alpha"].links[0].from_node.name,
                )

        layered = bpy.data.meshes["StaticMeshResource_37_P01"].materials[0]
        self.assertEqual(
            "new_sun_layered_sky",
            layered["kz2_preview_composition"],
        )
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

        self.assertEqual(67, result.lights)
        lights = [obj for obj in bpy.data.objects if obj.type == "LIGHT"]
        self.assertEqual(
            {"SPOT": 60, "POINT": 6, "SUN": 1},
            {
                kind: sum(obj.data.type == kind for obj in lights)
                for kind in ("SPOT", "POINT", "SUN")
            },
        )
        # The sky dome surrounds the map and must not block the sun.
        shadow_free = [
            obj
            for obj in bpy.data.objects
            if obj.type == "MESH" and not obj.visible_shadow
        ]
        self.assertTrue(shadow_free)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
