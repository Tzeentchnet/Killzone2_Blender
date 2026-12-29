from __future__ import annotations

import os
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


@unittest.skipUnless(
    bpy is not None and os.environ.get("KZ2_PSARC"),
    "requires Blender and KZ2_PSARC",
)
class BlenderEntityImportTests(unittest.TestCase):
    def setUp(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def tearDown(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def assert_measured_materials(
        self,
        expected: dict[str, tuple[str, str]],
        *,
        complete: bool = True,
        materials=None,
    ) -> None:
        """Compare colour and normal samplers, strongest first, per shader.

        ``complete`` requires that no other shader was imported.
        """

        materials_by_shader: dict[str, list] = {}
        for material in bpy.data.materials if materials is None else materials:
            shader_id = material.get("kz2_shader_object_id")
            if shader_id is not None:
                materials_by_shader.setdefault(shader_id, []).append(material)
        observed = set(materials_by_shader)
        self.assertEqual(
            set(expected),
            observed if complete else observed & set(expected),
        )
        for shader_id, (colors, normals) in expected.items():
            for material in materials_by_shader[shader_id]:
                with self.subTest(material=material.name, shader_id=shader_id):
                    self.assertEqual(colors, material["kz2_color_samplers"])
                    self.assertEqual(
                        normals,
                        material.get("kz2_normal_samplers", ""),
                    )
                    self.assert_surface(material, normals)

    def assert_surface(self, material, normals: str) -> None:
        self.assertIn(
            material["kz2_preview_status"],
            ("measured", "approximate"),
        )
        nodes = material.node_tree.nodes
        surface = nodes["KZ2_Surface"]
        self.assertEqual(bool(normals), surface.inputs["Normal"].is_linked)
        if not normals:
            return
        normal_map = surface.inputs["Normal"].links[0].from_node
        self.assertEqual("KZ2_NormalMap", normal_map.name)
        self.assertEqual("TANGENT", normal_map.space)
        self.assertEqual("DiffuseUV", normal_map.uv_map)
        for sampler in normals.split(", "):
            texture = next(
                node for node in nodes if node.get("kz2_sampler") == sampler
            )
            self.assertEqual(
                "Non-Color",
                texture.image.colorspace_settings.name,
            )
            slope = nodes[f"KZ2_NormalSlope_{sampler}"]
            # The mesh stores 1 - v, which turns the bitangent around.
            self.assertGreater(slope.inputs["X Strength"].default_value, 0.0)
            self.assertLess(slope.inputs["Y Strength"].default_value, 0.0)

    def test_dropship_imports_attached_turrets_and_materials(
        self,
    ) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "assets_description.vehicles.hgh_dropship_hgh_dropship.core"
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            45,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                flip_uv_v=True,
            ),
        )

        self.assertEqual(19, result.meshes)
        self.assertEqual(3, result.armatures)
        self.assertEqual(10, result.actions)
        self.assertEqual(3, result.entity_instances)
        self.assertEqual([], result.warnings)
        armatures = [
            obj for obj in bpy.data.objects if obj.type == "ARMATURE"
        ]
        self.assertEqual(3, len(armatures))
        root_armature = next(
            obj for obj in armatures if len(obj.data.bones) == 43
        )
        turret_armatures = [
            obj for obj in armatures if len(obj.data.bones) == 3
        ]
        self.assertEqual(2, len(turret_armatures))
        rigged_meshes = [
            obj
            for obj in bpy.data.objects
            if obj.type == "MESH"
            and any(
                modifier.type == "ARMATURE"
                and modifier.object == root_armature
                for modifier in obj.modifiers
            )
        ]
        self.assertEqual(16, len(rigged_meshes))
        self.assertTrue(
            all(len(obj.vertex_groups) == 43 for obj in rigged_meshes)
        )
        turret_placements = [
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_child_entity")
        ]
        self.assertEqual(2, len(turret_placements))
        self.assertEqual(
            {"Turret_Left", "Turret_Right"},
            {
                obj["kz2_attachment_target_name"]
                for obj in turret_placements
            },
        )
        self.assertTrue(
            all(obj.parent == root_armature for obj in turret_placements)
        )
        self.assertTrue(
            all(obj.parent_type == "BONE" for obj in turret_placements)
        )
        self.assertTrue(
            all(
                obj.parent_bone == "Body_Bone"
                for obj in turret_placements
            )
        )
        self.assertTrue(
            all(
                obj["kz2_attachment_target_kind"] == "helper"
                for obj in turret_placements
            )
        )
        self.assertTrue(
            all(
                armature.parent in turret_placements
                for armature in turret_armatures
            )
        )
        actions = [
            action
            for action in bpy.data.actions
            if action.get("kz2_entity_name") == "HGH_Dropship"
        ]
        self.assertEqual(
            {
                "HGH_Dropship - Approach",
                "HGH_Dropship - Fly Away",
                "HGH_Dropship - Hover",
                "HGH_Dropship - Neutral",
            },
            {action.name for action in actions},
        )
        self.assertTrue(all(action.use_fake_user for action in actions))
        expected_action_data = {
            "HGH_Dropship - Approach": (76, 121.0),
            "HGH_Dropship - Fly Away": (46, 73.0),
            "HGH_Dropship - Hover": (31, 49.0),
            "HGH_Dropship - Neutral": (2, 1.8),
        }
        for action in actions:
            native_frame_count, expected_end = expected_action_data[
                action.name
            ]
            self.assertTrue(action.use_frame_range)
            self.assertAlmostEqual(1.0, action.frame_start)
            self.assertAlmostEqual(expected_end, action.frame_end, places=4)
            slot = action.slots[0]
            strip = action.layers[0].strips[0]
            channelbag = strip.channelbag(slot)
            self.assertEqual(430, len(channelbag.fcurves))
            self.assertEqual(
                native_frame_count * 430,
                sum(
                    len(curve.keyframe_points)
                    for curve in channelbag.fcurves
                ),
            )
        self.assertTrue(
            all(
                action["kz2_target_armature"] == root_armature.name
                for action in actions
            )
        )
        self.assertTrue(all(action.layers for action in actions))
        self.assertEqual(
            "HGH_Dropship - Fly Away",
            root_armature.animation_data.action.name,
        )
        self.assertEqual(root_armature, bpy.context.active_object)
        self.assertTrue(root_armature.select_get())
        self.assertEqual(1, bpy.context.scene.frame_current)
        hover = bpy.data.actions["HGH_Dropship - Hover"]
        root_armature.animation_data.action = hover
        root_armature.animation_data.action_slot = hover.slots[0]
        bpy.context.scene.frame_set(round(hover.frame_range[0]))
        start_pose = tuple(
            value
            for bone in root_armature.pose.bones
            for row in bone.matrix_basis
            for value in row
        )
        bpy.context.scene.frame_set(round(hover.frame_range[1]))
        end_pose = tuple(
            value
            for bone in root_armature.pose.bones
            for row in bone.matrix_basis
            for value in row
        )
        self.assertTrue(
            any(
                abs(start - end) > 1e-5
                for start, end in zip(start_pose, end_pose, strict=True)
            )
        )
        turret_moved = False
        for action in actions:
            root_armature.animation_data.action = action
            root_armature.animation_data.action_slot = action.slots[0]
            bpy.context.scene.frame_set(round(action.frame_range[0]))
            start_transforms = tuple(
                tuple(value for row in obj.matrix_world for value in row)
                for obj in turret_placements
            )
            bpy.context.scene.frame_set(round(action.frame_range[1]))
            end_transforms = tuple(
                tuple(value for row in obj.matrix_world for value in row)
                for obj in turret_placements
            )
            turret_moved = any(
                abs(start - end) > 1e-5
                for start_matrix, end_matrix in zip(
                    start_transforms,
                    end_transforms,
                    strict=True,
                )
                for start, end in zip(
                    start_matrix,
                    end_matrix,
                    strict=True,
                )
            )
            if turret_moved:
                break
        self.assertTrue(turret_moved)

        self.assert_measured_materials(
            {
                "c54604143359f6cb1e7766c8fa2a3b38": (
                    "inSampler0",
                    "inSampler3",
                ),
                "0f8732ddf90aacb3a9f3b4c1e63fc752": (
                    "inSampler0, vertex color",
                    "",
                ),
                "8c77e857231655920b6e4835ab731d4b": (
                    "inSampler0, vertex color",
                    "inSampler3",
                ),
                "f33af2aa7a87628344572d581f1dda8f": (
                    "inSampler0, inRampSampler1, vertex color",
                    "",
                ),
                "6b2068005285c8ab951a526590a4d8a4": (
                    "inSampler0, inSampler1",
                    "inSampler3",
                ),
                "ed94308fbe5e1714583b41e9e0e7e3c0": (
                    "inSampler0",
                    "inSampler3",
                ),
            }
        )
        material = bpy.data.materials["KZ2_050b36ec20ad_T00"]
        specular = material.node_tree.nodes["KZ2_GBufferSpecular"]
        gloss = specular.inputs["Gloss"].links[0]
        self.assertEqual("KZ2_Channels_inSampler1", gloss.from_node.name)
        self.assertEqual("Red", gloss.from_socket.name)
        intensity = specular.inputs["Intensity"].links[0].from_node
        self.assertEqual(
            "Green",
            intensity.inputs[0].links[0].from_socket.name,
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_isa_intruder_layered_materials(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "assets_description.vehicles.isa_intruder_isa_intruder.core"
        )
        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            22,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                flip_uv_v=True,
            ),
        )

        self.assertEqual(17, result.meshes)
        self.assertEqual(1, result.armatures)
        self.assertEqual(1, result.actions)
        self.assertEqual(3, result.materials)
        self.assert_measured_materials(
            {
                "454c34802c8ecfd0f88b37607d5b615b": (
                    "inSampler0, inSampler1",
                    "inSampler3",
                ),
                "631dc38edec0712bbb2713bb8a048023": (
                    "inSampler0, inSampler1",
                    "inSampler3, inSampler4",
                ),
                "c69e155a3ee8bf78fb69eb313bd02765": (
                    "inSampler0, inSampler1",
                    "inSampler3, inSampler4",
                ),
            }
        )
        for material in bpy.data.materials:
            with self.subTest(material=material.name):
                layers = {
                    sampler: next(
                        node
                        for node in material.node_tree.nodes
                        if node.get("kz2_sampler") == sampler
                    )
                    .inputs["Vector"]
                    .links[0]
                    .from_node.uv_map
                    for sampler in ("inSampler0", "inSampler1")
                }
                self.assertEqual(
                    {"inSampler0": "DiffuseUV", "inSampler1": "UV0"},
                    layers,
                )
        for obj in bpy.data.objects:
            # The shadow-only meshes have neither materials nor UVs.
            if obj.type == "MESH" and obj.data.materials:
                self.assertLessEqual(
                    {"UV0", "DiffuseUV"},
                    set(obj.data.uv_layers.keys()),
                )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_retail_vehicle_materials(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        cases = (
            (
                "HGH AAPC",
                (
                    "LocalCachePS3/lumps/"
                    "assets_description.vehicles.hgh_aapc_hgh_aapc.core"
                ),
                564,
                48,
                {
                    "c1ad2d75a5e9d53144d03f7e7f0cd1f0": (
                        "inSampler0, inSampler1",
                        "inSampler3, inSampler4",
                    ),
                    "b0dd8ab243f2fca164a71515eae0d632": (
                        "inSampler0, inSampler2",
                        "inSampler3",
                    ),
                    "0890fcb06e287f8411043cff206489a5": (
                        "inSampler0, inSampler2",
                        "inSampler3",
                    ),
                    "b0a8b52eb0560707ecc42dc8c1ec7f88": (
                        "inSampler0",
                        "inSampler2",
                    ),
                    "a58e7b007d4d88e2ddfaa61af86a4ab7": (
                        "inSampler0",
                        "",
                    ),
                    "4e627d3e772982d7744b52997d7652d4": (
                        "",
                        "",
                    ),
                    "231c838d776735259ccce8f62ac1c3fd": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "5c879214cf2789ce4728d5de9d9cbc16": (
                        "inSampler0",
                        "",
                    ),
                    "9a0fa36f2abfa919579d6395db377b27": (
                        "inSampler0, inSampler1",
                        "inSampler3, inSampler4",
                    ),
                    "621754830acce3e2cc48c3d61013012b": (
                        "inSampler0, inSampler2",
                        "inSampler3",
                    ),
                    "c0d90d1ad5eaed9ee58cd8ab7dc82471": (
                        "inSampler0, inSampler1, inRampSampler2",
                        "",
                    ),
                },
            ),
            (
                "ISA Buggy",
                (
                    "LocalCachePS3/lumps/"
                    "assets_description.vehicles.isa_buggy_isa_buggy.core"
                ),
                892,
                72,
                {
                    "6f62459a7e6472f7e324bbfd6f863e9b": (
                        "inSampler0",
                        "inSampler2",
                    ),
                    "c0c99abb39f9e039272da739390ad8f9": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "4e627d3e772982d7744b52997d7652d4": (
                        "",
                        "",
                    ),
                    "ef63afc5d7b34083a33cd95d15f245e1": (
                        "inSampler0, inSampler1",
                        "inSampler4, inSampler5",
                    ),
                    "4f122b99db7e4223fd2865254cf1d158": (
                        "inSampler0, inSampler1",
                        "inSampler3",
                    ),
                    "84bf4d0f1cc0cfa07c99026d56dbc6a7": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "d88b4827b93df92d3d55a281ad3f80bd": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "6ecc1dabafc42f2a93c41a50df1b6687": (
                        "inSampler2, inSampler0",
                        "inSampler4, inSampler5",
                    ),
                    "68ae7bd3dc772eba0f771647de94cb4f": (
                        "inSampler0, inSampler1, inSampler2",
                        "inSampler3",
                    ),
                    "f8f6ce14f8ba83f5f28a17da586ce44a": (
                        "inSampler0, inRampSampler1",
                        "",
                    ),
                    "76ffdeeb808e529cf740647846a61a6a": (
                        "",
                        "inSampler3",
                    ),
                    "aab8fd8e71d04ac7493f3ce2ec02acb4": (
                        "inSampler0, inSampler1, inRampSampler2",
                        "",
                    ),
                    "ed0bf92f2fbcc1902857fbc6aabb9500": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                },
            ),
            (
                "ISA Exoskeleton",
                (
                    "LocalCachePS3/lumps/"
                    "assets_description.vehicles.isa_exoskeleton_"
                    "isa_exoskeleton.core"
                ),
                368,
                12,
                {
                    "6663cddd2e0e77f8f5122319895b05de": (
                        "",
                        "",
                    ),
                    "a61e51472c418e6f30154536683653fd": (
                        "inSampler0, inSampler1",
                        "inSampler3, inSampler4",
                    ),
                    "7de10c6edd018eeed89312a403ef4f83": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "a715f1d41d0e6be11eaea6d4071df562": (
                        "inSampler0, inSampler1",
                        "inSampler3, inSampler4",
                    ),
                },
            ),
            (
                "ISA AAPC",
                (
                    "LocalCachePS3/lumps/"
                    "levels.single_player.corinth_river."
                    "section_02_facility.assets_optimized_"
                    "sharedsharedwp_isaaapc.core"
                ),
                958,
                63,
                {
                    "dba9a590a94521dfe9d6c8bde893b51d": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "9226fca0d5b4e93ef67ad5ba9c9f4bc0": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "d8de6701c66b7caece3b70e3555b198b": (
                        "inSampler0",
                        "inSampler2",
                    ),
                    "8735cb04da386a30d617748a6c942f86": (
                        "inSampler0, inSampler1, inRampSampler2",
                        "",
                    ),
                    "4e627d3e772982d7744b52997d7652d4": (
                        "",
                        "",
                    ),
                    "4a209aac9aeef3306dce19e46527d0fa": (
                        "inSampler0",
                        "inSampler3, inSampler2",
                    ),
                    "b87a2ff0d9c2aad4cdbd231b0cc2b9d6": (
                        "inSampler0",
                        "inSampler3, inSampler2",
                    ),
                    "152325d374d7231cd503d72edc7e5de7": (
                        "inSampler0",
                        "inSampler2, inSampler3",
                    ),
                    "1ed8c531fb7f936c69492669042b94f0": (
                        "inSampler0",
                        "inSampler2, inSampler3",
                    ),
                    "616083d7b97f21c7175a098bbc01b493": (
                        "inSampler0, inRampSampler1",
                        "",
                    ),
                    "b70abca563d77e78e524175957fe9d76": (
                        "inSampler0",
                        "inSampler1",
                    ),
                    "406ed5c26dc5c3d5d3ed3fc501004304": (
                        "inSampler0, inSampler1",
                        "inSampler2",
                    ),
                    "9688112c2f4711397c49debe72fcd216": (
                        "inSampler0, inSampler1",
                        "inSampler2",
                    ),
                },
            ),
            (
                "HGH ATAC",
                (
                    "LocalCachePS3/lumps/"
                    "levels.single_player.blood_meridian."
                    "section_05_arctower.assets_optimized_"
                    "arctowergpseq_hghatac_hghsentrybot_"
                    "arctowerhi_mainsquareartbsp.core"
                ),
                20,
                21,
                {
                    "f8ad3999502f015448dce15888a17263": (
                        "inSampler0",
                        "inSampler2",
                    ),
                    "7b06954c0ebe23278db15f7ed72467bd": (
                        "inSampler0",
                        "inSampler2",
                    ),
                },
            ),
            (
                "HGH Cruiser",
                (
                    "LocalCachePS3/lumps/"
                    "levels.single_player.the_cruiser.section_outro."
                    "assets_optimized_outrogp_outrohi_isatemplar_"
                    "isaevelyn_hghradec.core"
                ),
                683,
                20,
                {
                    "41fbce422ba9b57233d82e90965cc6d7": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "7511eed9983ae59c434a301c52d28ccf": (
                        "inSampler0, inSampler1",
                        "inSampler4",
                    ),
                    "cfb995ef1c6f06bb97384e211a4d4b81": (
                        "",
                        "inSampler4",
                    ),
                    "def4c8fbe2b0ff5e5f00548cbb4ef0ea": (
                        "inSampler0, inSampler1",
                        "inSampler4",
                    ),
                    "1717d873cb90d6a8fc5cc44dac5d7fc8": (
                        "inSampler0, inSampler1",
                        "inSampler2",
                    ),
                },
            ),
            (
                "ISA Cruiser",
                (
                    "LocalCachePS3/lumps/"
                    "levels.single_player.corinth_river."
                    "section_thenewsun_mirror.assets_optimized_"
                    "isabridgecrew_isabridgecrew_gpshared_"
                    "artlaunchbayhigh_thenewsun_cutscenesnsoutra.core"
                ),
                603,
                16,
                {
                    "f1ef6049dec3cd24a903e307d77f0be4": (
                        "inSampler1, inSampler0, inSampler2",
                        "inSampler5, inSampler6",
                    ),
                    "c6dcc542d690fc4761ab407049ad4873": (
                        "inSampler0, inSampler1, inSampler2",
                        "inSampler5, inSampler6",
                    ),
                    "c4f7e7bcb20c3fc6c54b2e469dcb264b": (
                        "inSampler0, inSampler1",
                        "",
                    ),
                    "5b0789b6e9abb31163bdbe55a8111d99": (
                        "inSampler0, inSampler1, inSampler2",
                        "inSampler5, inSampler6",
                    ),
                },
            ),
        )
        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        for (
            vehicle,
            core_path,
            entity_id,
            expected_meshes,
            expected_materials,
        ) in cases:
            with self.subTest(vehicle=vehicle):
                bpy.ops.wm.read_factory_settings(use_empty=True)
                result = import_psarc_entity(
                    bpy.context,
                    archive_path,
                    core_path,
                    entity_id,
                    ImportOptions(
                        source_psarc=archive_path,
                        resource_index_path=os.environ.get(
                            "KZ2_RESOURCE_INDEX",
                            "",
                        ),
                        import_materials=True,
                        import_animations=False,
                        import_fake_shadow_meshes=True,
                        flip_uv_v=True,
                    ),
                )

                self.assertEqual(expected_meshes, result.meshes)
                self.assert_measured_materials(expected_materials)

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_hgh_tank_imports_destructibility_hull_and_cupola(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.corinth_river.section_06_dam."
            "assets_optimized_damgp_scriptedweaponartillery_isatank_"
            "hghtank_damart.core"
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            8393,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                import_animations=True,
                flip_uv_v=True,
            ),
        )

        meshes = [
            obj for obj in bpy.data.objects if obj.type == "MESH"
        ]
        part_meshes = [
            obj
            for obj in meshes
            if "kz2_destructibility_part_id" in obj
        ]
        child_entities = [
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_child_entity")
        ]
        actions = list(bpy.data.actions)
        self.assertEqual(53, result.meshes)
        self.assertEqual(2, result.armatures)
        self.assertEqual(40, result.actions)
        self.assertEqual(2, result.entity_instances)
        self.assertEqual(53, len(meshes))
        self.assertEqual(42, len(part_meshes))
        self.assertEqual(
            {
                1,
                2,
                3,
                4,
                5,
                6,
                8,
                9,
                10,
                11,
                12,
                13,
                14,
                15,
                16,
                17,
            },
            {
                int(obj["kz2_destructibility_part_id"])
                for obj in part_meshes
            },
        )
        self.assertNotIn(
            10292,
            {
                int(obj["kz2_mesh_object_index"])
                for obj in meshes
                if "kz2_mesh_object_index" in obj
            },
        )
        rigid_track = next(
            obj
            for obj in meshes
            if obj.get("kz2_mesh_object_index") == 613
        )
        self.assertEqual("ARMATURE", rigid_track.parent.type)
        self.assertEqual("BONE", rigid_track.parent_type)
        self.assertEqual(
            "wheel5_right_suspension",
            rigid_track.parent_bone,
        )
        self.assertTrue(
            rigid_track["kz2_destructibility_bone_inferred"]
        )
        before = rigid_track.matrix_world.translation.copy()
        rigid_track.parent.pose.bones[
            rigid_track.parent_bone
        ].location.x += 0.5
        bpy.context.view_layer.update()
        self.assertGreater(
            (rigid_track.matrix_world.translation - before).length,
            0.1,
        )
        self.assertEqual(40, len(actions))
        self.assertTrue(
            all(
                action.use_frame_range
                and action.frame_start == 1.0
                and action.frame_end >= action.frame_start
                for action in actions
            )
        )
        self.assertEqual(
            {
                "HGH_Tank": 21,
                "HGH_M1_LMG_Mounted": 19,
            },
            Counter(
                action.get("kz2_entity_name")
                for action in actions
            ),
        )
        self.assertEqual(
            {
                "Skeleton_11070": 21,
                "Skeleton_11067": 19,
            },
            Counter(
                action.get("kz2_target_armature")
                for action in actions
            ),
        )
        self.assertEqual(
            ["HGH_M1_LMG_Mounted"],
            [obj.name for obj in child_entities],
        )
        self.assertEqual("ARMATURE", child_entities[0].parent.type)
        self.assertEqual("BONE", child_entities[0].parent_type)
        self.assertEqual("gunner_bone", child_entities[0].parent_bone)
        self.assertEqual(
            "Gunner_Bone",
            child_entities[0]["kz2_attachment_target_name"],
        )
        self.assert_measured_materials(
            {
                "37118f7b07d5263cfeee4f6d6b6a7ba4": (
                    "inSampler0",
                    "inSampler3, inSampler4",
                ),
                "90f8c2677ed634533711eb2bfed57af0": (
                    "inSampler0",
                    "inSampler3, inSampler4",
                ),
                "6cf769273cef73fc83c4b5f780adfebc": (
                    "inSampler0",
                    "inSampler3, inSampler4",
                ),
                "e03466b9264b1c8a6e663a39cb0f511e": (
                    "inSampler0, inSampler1",
                    "inSampler4",
                ),
                "b0a8b52eb0560707ecc42dc8c1ec7f88": (
                    "inSampler0",
                    "inSampler2",
                ),
                "a58e7b007d4d88e2ddfaa61af86a4ab7": (
                    "inSampler0",
                    "",
                ),
                "5c879214cf2789ce4728d5de9d9cbc16": (
                    "inSampler0",
                    "",
                ),
            },
            complete=False,
        )
        self.assertEqual(2, len(result.warnings))
        self.assertTrue(
            all(
                "scalar/user channels" in warning
                for warning in result.warnings
            )
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_hgh_tank_fake_shadow_preference_restores_mesh(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.corinth_river.section_06_dam."
            "assets_optimized_damgp_scriptedweaponartillery_isatank_"
            "hghtank_damart.core"
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            8393,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_fake_shadow_meshes=True,
                import_materials=False,
                import_animations=False,
            ),
        )

        fake_shadow = next(
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_mesh_object_index") == 10292
        )
        self.assertEqual(54, result.meshes)
        self.assertTrue(fake_shadow["kz2_fake_shadow_mesh"])
        self.assertEqual(99, fake_shadow["kz2_destructibility_part_id"])

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_isa_tank_imports_initial_tracks_and_body_parts(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.corinth_river.section_06_dam."
            "assets_optimized_damgp_scriptedweaponartillery_isatank_"
            "hghtank_damart.core"
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            8392,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                import_animations=True,
                flip_uv_v=True,
            ),
        )

        meshes = [
            obj for obj in bpy.data.objects if obj.type == "MESH"
        ]
        armatures = {
            obj.name: obj
            for obj in bpy.data.objects
            if obj.type == "ARMATURE"
        }
        actions = list(bpy.data.actions)
        self.assertEqual(63, result.meshes)
        self.assertEqual(2, result.armatures)
        self.assertEqual(54, result.actions)
        self.assertEqual(2, result.entity_instances)
        self.assertEqual(63, len(meshes))
        self.assertNotIn(
            10317,
            {
                int(obj["kz2_mesh_object_index"])
                for obj in meshes
                if "kz2_mesh_object_index" in obj
            },
        )
        self.assertEqual(
            {
                "Skeleton_11068": "ISA_Tank",
                "Skeleton_90": "ISA_Tank_LMG_Mounted",
            },
            {
                name: armature["kz2_armature_owner"]
                for name, armature in armatures.items()
            },
        )
        self.assertTrue(
            {
                "thread",
                "body",
                "turret",
                "rack_bone",
                "Launcher1_Right",
                "wheel2_right_track",
                "Tank_Camera_Joint",
            }.issubset(armatures["Skeleton_11068"].data.bones.keys())
        )
        body_parts = [
            obj
            for obj in meshes
            if obj.get("kz2_destructibility_bone") == "Body"
        ]
        self.assertEqual(16, len(body_parts))
        self.assertTrue(
            all(
                obj.parent == armatures["Skeleton_11068"]
                and obj.parent_type == "BONE"
                and obj.parent_bone == "body"
                and obj["kz2_destructibility_bone_attached"]
                and obj["kz2_destructibility_parent_bone"] == "body"
                and obj.matrix_world.translation.length > 0.5
                for obj in body_parts
            )
        )
        for mesh_index in (631, 653, 698):
            part = next(
                obj
                for obj in meshes
                if obj.get("kz2_mesh_object_index") == mesh_index
            )
            self.assertEqual("body", part.parent_bone)
            self.assertGreater(part.matrix_world.translation.length, 0.5)
        track_expectations = {
            10301: (6, "LeftTrackInitialState", "Track_Left"),
            10303: (7, "RightTrackInitialState", "Track_Right"),
        }
        for mesh_index, expected in track_expectations.items():
            tracks = [
                obj
                for obj in meshes
                if obj.get("kz2_mesh_object_index") == mesh_index
            ]
            self.assertEqual(2, len(tracks))
            self.assertEqual(
                {"P00", "P01"},
                {obj.name.rsplit("_", 1)[-1] for obj in tracks},
            )
            self.assertTrue(
                all(
                    (
                        obj["kz2_destructibility_part_id"],
                        obj["kz2_destructibility_state_name"],
                        obj["kz2_destructibility_model_part_name"],
                    )
                    == expected
                    for obj in tracks
                )
            )
        self.assertEqual(
            {
                "ISA_Tank": 36,
                "ISA_Tank_LMG_Mounted": 18,
            },
            Counter(
                action.get("kz2_entity_name")
                for action in actions
            ),
        )
        self.assertEqual(
            {
                "Skeleton_11068": 36,
                "Skeleton_90": 18,
            },
            Counter(
                action.get("kz2_target_armature")
                for action in actions
            ),
        )
        self.assertTrue(
            all(
                action.use_frame_range
                and action.frame_start == 1.0
                and action.frame_end >= action.frame_start
                for action in actions
            )
        )
        self.assert_measured_materials(
            {
                "c4de041dda84841306f1f2921c995c89": (
                    "inSampler0",
                    "inSampler2, inSampler3",
                ),
                "7a83011fface8f01eca0b3604fb22f5a": (
                    "inSampler0",
                    "inSampler2, inSampler3",
                ),
                "710036fa5d9aaddd90279f934e1c7275": (
                    "inSampler0",
                    "inSampler2, inSampler3",
                ),
                "0a1b584d6a258c6dc25610e3289d5406": (
                    "inSampler0",
                    "inSampler2, inSampler3",
                ),
                "ef5c0a58695ab51ed3bd2e44d1ea0c91": (
                    "inSampler0",
                    "inSampler2, inSampler3",
                ),
                "2283f987591d17d65f60db32222736bb": (
                    "inSampler0, inSampler1",
                    "inSampler3",
                ),
                "d8de6701c66b7caece3b70e3555b198b": (
                    "inSampler0",
                    "inSampler2",
                ),
            },
            complete=False,
        )
        self.assertEqual(2, len(result.warnings))
        self.assertTrue(
            all(
                "scalar/user channels" in warning
                for warning in result.warnings
            )
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_static_tank_skips_unrelated_invalid_animation(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.tharsis_refinery.section_train."
            "assets_optimized_traingp_trainhi_hghtanktrtrain_"
            "hghcommando_hghsupporttrooper.core"
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            713,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=False,
            ),
        )

        self.assertEqual(36, result.meshes)
        self.assertEqual(1, result.armatures)
        self.assertEqual(22, result.actions)
        self.assertEqual(1, len(result.warnings))
        self.assertIn(
            "scalar/user channels",
            result.warnings[0],
        )
        actions = [
            action
            for action in bpy.data.actions
            if action.get("kz2_entity_name") == "HGH_Tank_STATIC"
        ]
        self.assertEqual(22, len(actions))
        self.assertTrue(all(action.use_frame_range for action in actions))
        self.assertNotIn(
            8859,
            {action["kz2_source_object"] for action in actions},
        )
        self.assertEqual("Skeleton_8972", bpy.context.active_object.name)

    def test_z_commando_head_uses_body_armature(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "assets_description.characters.hgh_commando_"
            "hgh_commando_character.core"
        )
        existing_objects = set(bpy.data.objects)

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            16,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                import_animations=True,
            ),
        )

        imported_objects = [
            obj for obj in bpy.data.objects if obj not in existing_objects
        ]
        armatures = [
            obj for obj in imported_objects if obj.type == "ARMATURE"
        ]
        self.assertEqual(1, result.armatures)
        self.assertEqual(1, len(armatures))
        self.assertEqual(91, len(armatures[0].data.bones))
        self.assertEqual(0, result.actions)
        self.assertTrue(
            armatures[0].animation_data is None
            or armatures[0].animation_data.action is None
        )
        head_mesh_indices = {216, 222, 225, 230}
        head_meshes = [
            obj
            for obj in imported_objects
            if obj.type == "MESH"
            and obj.get("kz2_mesh_object_index") in head_mesh_indices
        ]
        self.assertEqual(head_mesh_indices, {
            obj["kz2_mesh_object_index"] for obj in head_meshes
        })
        self.assertTrue(
            all(
                any(
                    modifier.type == "ARMATURE"
                    and modifier.object == armatures[0]
                    for modifier in obj.modifiers
                )
                for obj in head_meshes
            )
        )
        body_meshes = [
            obj
            for obj in imported_objects
            if obj.type == "MESH"
            and obj.get("kz2_mesh_object_index") not in head_mesh_indices
            and any(
                modifier.type == "ARMATURE"
                and modifier.object == armatures[0]
                for modifier in obj.modifiers
            )
        ]
        self.assertTrue(body_meshes)
        self.assertIn(
            220,
            {obj["kz2_mesh_object_index"] for obj in body_meshes},
        )
        helmet = next(
            obj
            for obj in imported_objects
            if obj.type == "MESH"
            and obj.get("kz2_mesh_object_index") == 18
            and not obj.hide_viewport
        )
        self.assertIs(armatures[0], helmet.parent)
        self.assertEqual("BONE", helmet.parent_type)
        self.assertEqual("neck", helmet.parent_bone)
        self.assertEqual(0, helmet["kz2_destructibility_part_id"])
        self.assertTrue(helmet["kz2_destructibility_bone_attached"])
        self.assertEqual(4, result.materials)
        self.assert_measured_materials(
            {
                shader_id: ("inSampler0", "inSampler3")
                for shader_id in (
                    "2ee5e3ff3a42dd5cd1f33374891901f0",
                    "3d23b1bce366078a44c0bfe6ac133f61",
                    "1de0cb0694403a758185efc552229c6d",
                    "ea746cea3656762cd8b70a78060d9654",
                )
            }
        )
        self.assertEqual(
            "ea746cea3656762cd8b70a78060d9654",
            helmet.data.materials[0]["kz2_shader_object_id"],
        )
        self.assertEqual([], result.warnings)

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_hgh_fighter_materials_debris_and_model_proxy(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.the_cruiser.section_landingbay."
            "assets_optimized_landingbaygpst_landingbayst_hghfighter.core"
        )
        options = ImportOptions(
            source_psarc=archive_path,
            resource_index_path=os.environ.get(
                "KZ2_RESOURCE_INDEX",
                "",
            ),
            import_materials=True,
            import_animations=False,
        )

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            1945,
            options,
        )

        self.assertEqual(4, result.meshes)
        self.assertEqual(4, result.entity_instances)
        self.assertEqual(2, result.materials)
        self.assertEqual([], result.warnings)
        root = next(
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_cached_entity")
            and obj.get("kz2_entity_resource_name") == "HGH_Fighter"
        )
        self.assertEqual(
            3,
            root["kz2_staged_destruction_debris_count"],
        )
        debris_collection = next(
            collection
            for collection in bpy.data.collections
            if collection.get("kz2_staged_destruction_debris")
        )
        self.assertTrue(debris_collection.hide_viewport)
        self.assertTrue(debris_collection.hide_render)
        self.assertEqual(
            (
                "0.5: HGH_Fighter_Left_Wing, HGH_Fighter_Nose, "
                "HGH_Fighter_Right_Wing; 0.25: HGH_Fighter_Left_Wing, "
                "HGH_Fighter_Nose; 0.25: HGH_Fighter_Left_Wing, "
                "HGH_Fighter_Right_Wing"
            ),
            debris_collection["kz2_creation_branches"],
        )
        debris = {
            obj["kz2_entity_resource_name"]: obj
            for obj in debris_collection.objects
            if obj.get("kz2_staged_destruction_debris")
        }
        self.assertEqual(
            {
                "HGH_Fighter_Left_Wing",
                "HGH_Fighter_Nose",
                "HGH_Fighter_Right_Wing",
            },
            debris.keys(),
        )
        expected_debris = {
            "HGH_Fighter_Left_Wing": (
                (-3.24705, -2.29214, 0.739711),
                1.0,
            ),
            "HGH_Fighter_Nose": (
                (0.0, 3.22095, 1.84452),
                0.75,
            ),
            "HGH_Fighter_Right_Wing": (
                (3.24705, -2.29214, 0.739711),
                0.75,
            ),
        }
        for name, (translation, probability) in expected_debris.items():
            with self.subTest(debris=name):
                placement = debris[name]
                for observed, expected in zip(
                    placement.matrix_basis.translation,
                    translation,
                    strict=True,
                ):
                    self.assertAlmostEqual(expected, observed, places=5)
                self.assertAlmostEqual(
                    probability,
                    placement["kz2_spawn_probability"],
                )
                self.assertEqual(
                    1,
                    len(
                        [
                            obj
                            for obj in debris_collection.all_objects
                            if obj.type == "MESH"
                            and obj.parent == placement
                        ]
                    ),
                )

        self.assert_measured_materials(
            {
                shader_id: ("inSampler0, vertex color", "")
                for shader_id in (
                    "8b87b9478d05f0dce11dc5c7be09a657",
                    "0baf0706e8b84648060ad143b16824ac",
                )
            }
        )
        materials = {
            material["kz2_shader_object_id"]: material
            for material in bpy.data.materials
        }
        for material in materials.values():
            surface = material.node_tree.nodes["KZ2_Surface"]
            # The baked vertex light is stored as a square root.
            squared = surface.inputs["Emission Color"].links[0].from_node
            self.assertEqual(2.0, squared.inputs["Gamma"].default_value)
            self.assertEqual(
                "KZ2Color",
                squared.inputs["Color"].links[0].from_node.layer_name,
            )
        fighter_mesh = next(
            obj.data
            for obj in bpy.data.objects
            if obj.type == "MESH"
            and list(obj.data.materials)
            == [materials["8b87b9478d05f0dce11dc5c7be09a657"]]
        )
        self.assertIsNotNone(fighter_mesh.color_attributes.get("KZ2Color"))

        turret_result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            1933,
            options,
        )
        self.assertEqual(0, turret_result.meshes)
        self.assertEqual([], turret_result.warnings)
        turret = next(
            obj
            for obj in bpy.data.objects
            if obj.get("kz2_cached_entity")
            and obj.get("kz2_entity_resource_name")
            == "HGH_Fighter_MG_Turret"
        )
        self.assertTrue(turret["kz2_model_proxy"])
        self.assertEqual(
            "HGH_Fighter_Model",
            turret["kz2_model_proxy_target_name"],
        )
        self.assertEqual(
            (
                "Aim Heading -> Turret Aim Heading; "
                "Aim Pitch -> Turret Aim Pitch"
            ),
            turret["kz2_model_proxy_parameter_mappings"],
        )

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_y_animated_commando_helmet_follows_neck(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "levels.single_player.tharsis_refinery.section_train."
            "assets_optimized_traingp_trainhi_hghtanktrtrain_"
            "hghcommando_hghsupporttrooper.core"
        )
        existing_objects = set(bpy.data.objects)

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            132,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=False,
                import_animations=True,
            ),
        )

        imported_objects = [
            obj for obj in bpy.data.objects if obj not in existing_objects
        ]
        armature = next(
            obj for obj in imported_objects if obj.type == "ARMATURE"
        )
        helmet = next(
            obj
            for obj in imported_objects
            if obj.type == "MESH"
            and obj.get("kz2_mesh_object_index") == 323
            and not obj.hide_viewport
        )
        action = next(
            action
            for action in bpy.data.actions
            if action.get("kz2_entity_name") == "HGH_Commando"
            and action.get("kz2_source_object") == 8897
        )

        self.assertEqual(9, result.actions)
        self.assertIs(armature, helmet.parent)
        self.assertEqual("BONE", helmet.parent_type)
        self.assertEqual("neck", helmet.parent_bone)
        armature.animation_data.action = action
        neck = armature.pose.bones["neck"]
        relative_matrices = []
        world_positions = []
        for frame in (1, 16, 31):
            bpy.context.scene.frame_set(frame)
            neck_world = armature.matrix_world @ neck.matrix
            relative_matrices.append(
                neck_world.inverted() @ helmet.matrix_world
            )
            world_positions.append(helmet.matrix_world.translation.copy())

        self.assertGreater(
            (world_positions[1] - world_positions[0]).length,
            0.5,
        )
        for matrix in relative_matrices[1:]:
            for row, expected_row in zip(
                matrix,
                relative_matrices[0],
                strict=True,
            ):
                for value, expected in zip(
                    row,
                    expected_row,
                    strict=True,
                ):
                    self.assertAlmostEqual(expected, value, places=5)

    @unittest.skipUnless(
        os.environ.get("KZ2_EXHAUSTIVE_E2E") == "1",
        "requires KZ2_EXHAUSTIVE_E2E=1",
    )
    def test_x_rifle_infantry_helmet_uses_declared_bone(self) -> None:
        from io_scene_killzone2.import_scene import (
            ImportOptions,
            import_psarc_entity,
        )

        archive_path = str(Path(os.environ["KZ2_PSARC"]).resolve())
        core_path = (
            "LocalCachePS3/lumps/"
            "assets_description.characters.hgh_rifle_infantry_"
            "hgh_rifle_infantry_character.core"
        )
        existing_objects = set(bpy.data.objects)

        result = import_psarc_entity(
            bpy.context,
            archive_path,
            core_path,
            15,
            ImportOptions(
                source_psarc=archive_path,
                resource_index_path=os.environ.get(
                    "KZ2_RESOURCE_INDEX",
                    "",
                ),
                import_materials=True,
                import_animations=False,
            ),
        )

        imported_objects = [
            obj for obj in bpy.data.objects if obj not in existing_objects
        ]
        armature = next(
            obj for obj in imported_objects if obj.type == "ARMATURE"
        )
        attached = [
            obj
            for obj in imported_objects
            if obj.type == "MESH"
            and obj.get("kz2_destructibility_bone_attached")
        ]

        self.assertEqual(
            {16, 17, 18, 19},
            {obj["kz2_mesh_object_index"] for obj in attached},
        )
        self.assertTrue(
            all(
                obj.parent == armature
                and obj.parent_type == "BONE"
                and obj.parent_bone == "neck"
                and obj["kz2_destructibility_part_id"] == 0
                for obj in attached
            )
        )
        self.assertEqual(4, result.materials)
        self.assert_measured_materials(
            {
                shader_id: ("inSampler0", "inSampler3")
                for shader_id in (
                    "b80f807760feca99a0e4c53ba91a6475",
                    "c1b648b75e0293d6900410fb35a360f2",
                    "42b632e84a4076e078327f99496fb80b",
                    "26fc5ce3f03d759bc972fc0298994324",
                )
            }
        )


if __name__ == "__main__":
    unittest.main(argv=[__file__])
