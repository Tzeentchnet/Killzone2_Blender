from __future__ import annotations

import struct
import unittest

import numpy as np

from io_scene_killzone2.kz2_assets.binary import BinaryReader
from io_scene_killzone2.kz2_assets.errors import FormatError
from io_scene_killzone2.kz2_assets.geometry import (
    _read_mesh_lighting,
    decode_semantic_array,
)
from io_scene_killzone2.kz2_assets.model import (
    MeshLighting,
    ResourcePrefix,
    VertexArray,
    VertexDeclaration,
    VertexSemantic,
    VertexStorage,
    VertexStream,
)


def vertex_array(
    storage: VertexStorage,
    components: int,
    rows: list[bytes],
    *,
    padding: int = 0,
) -> VertexArray:
    """One stream whose element follows ``padding`` unrelated bytes."""

    data = b"".join(b"\xaa" * padding + row for row in rows)
    declaration = VertexDeclaration(
        semantic=VertexSemantic.NORMAL,
        byte_offset=padding,
        storage_type=storage,
        component_count=components,
        unknown=0,
    )
    stream = VertexStream(
        flags=0,
        stride=padding + len(rows[0]),
        declarations=(declaration,),
        data=data,
    )
    return VertexArray(
        prefix=ResourcePrefix("", 0),
        vertex_count=len(rows),
        unknown=0,
        streams=(stream,),
    )


class VertexDecodingTests(unittest.TestCase):
    def decode(
        self,
        storage: VertexStorage,
        components: int,
        *rows: bytes,
        vertices: list[int] | None = None,
        padding: int = 0,
    ) -> list[list[float]]:
        values = decode_semantic_array(
            vertex_array(storage, components, list(rows), padding=padding),
            VertexSemantic.NORMAL,
            None if vertices is None else np.array(vertices),
        )
        self.assertIsNotNone(values)
        return values.tolist()

    def test_packed_normal_component_order_and_sign(self) -> None:
        low_x_high_z = (511 << 22) | (0 << 11) | 1023
        negative = ((-511 & 0x3FF) << 22) | ((-1023 & 0x7FF) << 11) | (-1023 & 0x7FF)
        minimum = (0x200 << 22) | (0x400 << 11) | 0x400
        values = self.decode(
            VertexStorage.X11Y11Z10_NORMALIZED,
            1,
            struct.pack(">I", low_x_high_z),
            struct.pack(">I", negative),
            struct.pack(">I", minimum),
        )
        self.assertEqual([1.0, 0.0, 1.0], values[0])
        self.assertEqual([-1.0, -1.0, -1.0], values[1])
        self.assertEqual([-1.0, -1.0, -1.0], values[2])

    def test_signed_short_normalized_clamps_minimum(self) -> None:
        values = self.decode(
            VertexStorage.SIGNED_SHORT_NORMALIZED,
            2,
            struct.pack(">2h", -32768, 32767),
        )
        self.assertEqual([[-1.0, 1.0]], values)

    def test_every_other_storage_type(self) -> None:
        cases = (
            (VertexStorage.FLOAT, struct.pack(">2f", 1.5, -2.0), [1.5, -2.0]),
            (VertexStorage.HALF_FLOAT, struct.pack(">2e", 0.5, -4.0), [0.5, -4.0]),
            (VertexStorage.UNSIGNED_BYTE_NORMALIZED, b"\xff\x00", [1.0, 0.0]),
            (VertexStorage.SIGNED_SHORT, struct.pack(">2h", -3, 7), [-3.0, 7.0]),
            (VertexStorage.UNSIGNED_BYTE, b"\x03\xfe", [3.0, 254.0]),
        )
        for storage, raw, expected in cases:
            with self.subTest(storage=storage.name):
                self.assertEqual([expected], self.decode(storage, 2, raw))

    def test_only_listed_vertices_are_decoded(self) -> None:
        rows = [struct.pack(">f", float(index)) for index in range(6)]
        self.assertEqual(
            [[5.0], [2.0], [2.0]],
            self.decode(
                VertexStorage.FLOAT,
                1,
                *rows,
                vertices=[5, 2, 2],
                padding=3,
            ),
        )

    def test_missing_semantic_returns_none(self) -> None:
        source = vertex_array(VertexStorage.FLOAT, 1, [bytes(4)])
        self.assertIsNone(decode_semantic_array(source, VertexSemantic.UV0))


class MeshLightingTests(unittest.TestCase):
    def read(self, payload: bytes) -> MeshLighting:
        reader = BinaryReader.from_bytes(payload, source="mesh")
        lighting = _read_mesh_lighting(reader)
        self.assertEqual(0, reader.remaining)
        return lighting

    def test_shadow_settings(self) -> None:
        lighting = self.read(
            b"\x01\x00" + struct.pack(">ifii", 0, 0.5, 1, 1) + b"\x10"
        )
        self.assertEqual(
            MeshLighting(
                cast_shadows=True,
                cast_dynamic_shadows=False,
                occluder_only=False,
                shadow_depth_bias=0.5,
                adds_light_depth_bias=True,
                shadow_cull_mode=1,
                minimum_screen_size_for_shadows=16,
            ),
            lighting,
        )

    def test_unknown_render_type_fails_closed(self) -> None:
        with self.assertRaisesRegex(FormatError, "mesh render type"):
            self.read(b"\x01\x01" + struct.pack(">ifii", 2, 0.0, 1, 1) + b"\x10")


if __name__ == "__main__":
    unittest.main()
