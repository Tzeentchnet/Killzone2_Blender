"""Shader evaluator and analyzer tests with small hand-assembled programs."""

from __future__ import annotations

import struct
import unittest

import numpy as np

from io_scene_killzone2.kz2_assets.errors import FormatError
from io_scene_killzone2.kz2_assets.shader_analysis import (
    LIGHT_PROBE_SAMPLER,
    LIGHTMAP_SAMPLER,
    VERTEX_COLOR,
    ColorProduct,
    Factor,
    NormalMap,
    ScalarProduct,
    analyze_shader,
)
from io_scene_killzone2.kz2_assets.shader_program import (
    ATTRIBUTE_PREFIX,
    SHO_SIGNATURE,
    UnsupportedShaderError,
    as_lanes,
    pack_halves,
    parse_shader_object,
    run_fragment_program,
    shader_name_hash,
    uniform_hash,
    unpack_halves,
)

X, XY, XYZ, XYZW, Z, W = 1, 3, 7, 15, 4, 8

MOV, MUL, ADD, MAD, DP2, DIV = 0x01, 0x02, 0x03, 0x04, 0x38, 0x3A
SET_LESS, SET_GREATER, KILL, TEX = 0x0A, 0x0D, 0x12, 0x17
PACK_HALVES, UNPACK_BYTES, BRANCH = 0x24, 0x28, 0x40

ALWAYS, EQUAL, NOT_EQUAL = 7, 2, 5
VERTEX_COLOR_INPUT, UV_INPUT = 1, 4
#: Marks the literal that holds a material variable.
VARIABLE = "variable"


def swizzle(text: str) -> int:
    text = text + text[-1] * (4 - len(text))
    return sum("xyzw".index(item) << (9 + 2 * i) for i, item in enumerate(text))


def half(register: int, components: str = "xyzw", *, negate: bool = False) -> int:
    return (register << 2) | (1 << 8) | swizzle(components) | negate << 17


def full(register: int, components: str = "xyzw") -> int:
    return (register << 2) | swizzle(components)


def varying(components: str = "xyzw") -> int:
    return 1 | swizzle(components)


def literal(components: str = "xyzw") -> int:
    return 2 | swizzle(components)


def instruction(
    opcode: int,
    mask: int,
    target: int,
    *sources: int,
    constant: tuple[float, ...] | str | None = None,
    to_full: bool = False,
    discard_result: bool = False,
    set_condition: bool = False,
    test: int = ALWAYS,
    interpolant: int = 0,
    unit: int = 0,
    expand: bool = False,
    saturate: bool = False,
) -> tuple[tuple[int, int, int, int], tuple[float, ...] | str | None]:
    destination = (
        target << 1
        | (not to_full) << 7
        | set_condition << 8
        | mask << 9
        | interpolant << 13
        | unit << 17
        | expand << 21
        | (opcode & 0x3F) << 24
        | discard_result << 30
        | saturate << 31
    )
    operands = list(sources) + [0] * (3 - len(sources))
    # Condition swizzle xyzw and the test go into the first operand.
    operands[0] |= test << 18 | (0 | 1 << 2 | 2 << 4 | 3 << 6) << 21
    if opcode & BRANCH:
        operands[1] |= 1 << 31
    return (destination, *operands), constant


def container(
    kind: int,
    attributes: list[tuple[int, int]],
    parameters: list[tuple[int, int]],
    samplers: list[tuple[int, int]],
    program: bytes,
) -> bytes:
    """``parameters`` are (name hash, patch group) pairs."""

    attribute_offset = 24
    parameter_offset = attribute_offset + 8 * len(attributes)
    sampler_offset = parameter_offset + 12 * len(parameters)
    patch_offset = sampler_offset + 8 * len(samplers)
    program_offset = (patch_offset + 2 * len(parameters) + 3) & ~3
    blob = bytearray(SHO_SIGNATURE + struct.pack(">I", kind))
    blob += struct.pack(
        ">8H",
        0,
        len(attributes),
        len(parameters),
        len(samplers),
        attribute_offset,
        parameter_offset,
        sampler_offset,
        program_offset,
    )
    for item in attributes:
        blob += struct.pack(">II", *item)
    for index, (name_hash, _) in enumerate(parameters):
        blob += struct.pack(
            ">IBBHHH", name_hash, 0, 4, 1, 0xFFFF, patch_offset + 2 * index
        )
    for item in samplers:
        blob += struct.pack(">II", *item)
    for _, group in parameters:
        blob += struct.pack(">H", group)
    blob += bytes(program_offset - len(blob))
    return bytes(blob) + program


def vertex_container() -> bytes:
    """Pass position, vertex colour and the first UV set through."""

    code = b""
    routes = ((0, 0), (1, 3), (7, 8))
    for index, (output, slot) in enumerate(routes):
        operand = 2 | 0 << 14 | 1 << 12 | 2 << 10 | 3 << 8
        code += struct.pack(
            ">4I",
            1 << 30 | 0x3F << 15,
            1 << 22 | slot << 8 | operand >> 9,
            (operand & 0x1FF) << 23,
            0xF << 13 | 0x3F << 7 | output << 2 | (index == len(routes) - 1),
        )
    program = struct.pack(
        ">HHIIIHHI", len(routes), 0, 0, 0, 0, 24 + len(code), 24, 0
    )
    names = (("Position", 0), ("VertexColor", 3), ("UVCoords0", 8))
    return container(
        0,
        [(shader_name_hash(ATTRIBUTE_PREFIX + name), slot) for name, slot in names],
        [],
        [],
        program + code,
    )


def shader_object(samplers: tuple[str, ...], *instructions) -> bytes:
    """Assemble a shader whose texture units follow the order of samplers."""

    words: list[int] = []
    variable_quads: list[int] = []
    for index, (encoded, constant) in enumerate(instructions):
        encoded = (encoded[0] | (index == len(instructions) - 1), *encoded[1:])
        words += encoded
        if constant == VARIABLE:
            variable_quads.append(len(words) // 4)
            constant = (0.0,) * 4
        if constant is not None:
            constant = (*constant, 0.0, 0.0, 0.0, 0.0)[:4]
            words += struct.unpack(">4I", struct.pack(">4f", *constant))
    code = b"".join(
        struct.pack(">I", (word & 0xFFFF) << 16 | word >> 16) for word in words
    )
    group = struct.pack(f">H{len(variable_quads)}H", len(variable_quads), *variable_quads)
    group += bytes(-len(group) % 4)
    header = struct.pack(">6I", len(code), 0, 0, 0, 28 + len(group), 1)
    fragment = container(
        1,
        [],
        [(uniform_hash("inVariable0"), 0)],
        [(uniform_hash(name), unit) for unit, name in enumerate(samplers)],
        header + struct.pack(">I", 28) + group + code,
    )
    vertex = vertex_container()
    return (
        struct.pack(">II", 0, len(vertex))
        + vertex
        + struct.pack(">I", len(fragment))
        + fragment
    )


def sample(target: int, unit: int, *, expand: bool = False):
    return instruction(
        TEX,
        XYZW,
        target,
        varying("xyyy"),
        interpolant=UV_INPUT,
        unit=unit,
        expand=expand,
    )


def store_normal(source: int):
    """Write tangent X and Y as two half floats to G-buffer output 2."""

    return (
        instruction(PACK_HALVES, X, 5, half(source, "xyyy"), to_full=True),
        instruction(UNPACK_BYTES, XYZW, 14, full(5, "xxxx")),
        instruction(MOV, XYZW, 6, half(14, "zyxw")),
    )


def factor(source: str, channel: str) -> Factor:
    return Factor(source, channel, 1, 0.0, 1.0)


class ShaderProgramTests(unittest.TestCase):
    def run_fragment(self, *instructions, textures=(), uniforms=None, discards=None):
        program = parse_shader_object(
            shader_object(tuple(f"inSampler{i}" for i in range(len(textures))), *instructions)
        ).fragment
        return run_fragment_program(
            program,
            {UV_INPUT: as_lanes((0.25, 0.5, 0.0, 1.0), 2)},
            uniforms or {},
            lambda unit, _: as_lanes(textures[unit], 2),
            2,
            discards,
        )

    def test_container_lists_samplers_and_variables(self) -> None:
        programs = parse_shader_object(
            shader_object(
                ("inSampler0", "inSampler1"),
                instruction(MOV, XYZW, 0, literal(), constant=VARIABLE),
            )
        )
        self.assertEqual(1, programs.fragment.sampler_unit("inSampler1"))
        self.assertIsNone(programs.fragment.sampler_unit("inSampler2"))
        self.assertEqual(((1,),), programs.fragment.parameters[0].code_quads)
        self.assertFalse(programs.vertex.is_fragment)

    def test_size_mismatch_is_rejected(self) -> None:
        blob = shader_object((), instruction(MOV, XYZW, 0, literal(), constant=(1.0,)))
        with self.assertRaises(FormatError):
            parse_shader_object(blob + b"\0")
        with self.assertRaises(FormatError):
            parse_shader_object(blob[:20])

    def test_literals_variables_swizzles_and_masks(self) -> None:
        variable = {uniform_hash("inVariable0"): as_lanes((9.0, 8.0, 7.0, 6.0), 2)[None]}
        outputs = self.run_fragment(
            instruction(MOV, XYZW, 0, literal("wzyx"), constant=(0.1, 0.2, 0.3, 0.4)),
            instruction(ADD, X, 0, half(0), literal("y"), constant=VARIABLE),
            uniforms=variable,
        )
        np.testing.assert_allclose([8.4, 0.3, 0.2, 0.1], outputs[0][:, 0], rtol=1e-3)

    def test_half_registers_share_storage_with_full_registers(self) -> None:
        low, high = np.float32([0.5]), np.float32([-3.0])
        self.assertEqual(
            [[0.5], [-3.0]],
            [item.tolist() for item in unpack_halves(pack_halves(low, high))],
        )
        outputs = self.run_fragment(
            instruction(PACK_HALVES, X, 2, literal(), constant=(0.5, -3.0), to_full=True),
        )
        # R2.x is made of H4.x and H4.y.
        self.assertEqual([0.5, -3.0], outputs[1][:2, 0].tolist())

    def test_condition_selects_written_lanes(self) -> None:
        program = parse_shader_object(
            shader_object(
                ("inSampler0",),
                sample(1, 0),
                instruction(
                    SET_LESS, X, 0, half(1), literal("x"),
                    constant=(0.5,), set_condition=True, discard_result=True,
                ),
                instruction(MOV, X, 0, literal(), constant=(2.0,), test=NOT_EQUAL),
            )
        ).fragment
        texel = np.float32([[0.25, 0.75], [0, 0], [0, 0], [0, 0]])
        outputs = run_fragment_program(program, {}, {}, lambda *_: texel, 2)
        self.assertEqual([2.0, 0.0], outputs[0][0].tolist())

    def test_kill_records_which_side_survives(self) -> None:
        cases = (
            (SET_LESS, NOT_EQUAL, False),
            (SET_LESS, EQUAL, True),
            (SET_GREATER, NOT_EQUAL, True),
            (SET_GREATER, EQUAL, False),
        )
        for comparison, test, keep_below in cases:
            with self.subTest(comparison=comparison, test=test):
                discards = []
                self.run_fragment(
                    sample(1, 0),
                    instruction(
                        comparison, X, 0, half(1, "wwww"), literal("x"),
                        constant=(0.4,), set_condition=True, discard_result=True,
                    ),
                    instruction(KILL, X, 0, test=test),
                    textures=((0.0, 0.0, 0.0, 0.75),),
                    discards=discards,
                )
                self.assertEqual(1, len(discards))
                self.assertAlmostEqual(0.75, float(discards[0].value[0]), places=5)
                self.assertAlmostEqual(0.4, float(discards[0].reference[0]), places=5)
                self.assertEqual(keep_below, discards[0].keep_below)

    def test_branches_are_not_guessed(self) -> None:
        with self.assertRaises(UnsupportedShaderError):
            self.run_fragment(instruction(BRANCH, X, 0))


class ShaderAnalysisTests(unittest.TestCase):
    def test_deferred_material(self) -> None:
        samplers = ("inSampler0", "inSampler1", "inSampler2", LIGHTMAP_SAMPLER)
        blob = shader_object(
            samplers,
            sample(0, 0),
            instruction(
                SET_LESS, X, 0, half(0, "wwww"), literal("x"),
                constant=(0.3,), set_condition=True, discard_result=True,
            ),
            instruction(KILL, X, 0, test=NOT_EQUAL),
            instruction(
                MUL, XYZ, 0, half(0), varying(), interpolant=VERTEX_COLOR_INPUT
            ),
            sample(2, 1, expand=True),
            *store_normal(2),
            sample(1, 2),
            instruction(MOV, XYZW, 8, literal(), constant=(0.0,)),
            instruction(MUL, Z, 8, half(1, "yyyy"), literal("x"), constant=VARIABLE),
            instruction(MOV, W, 8, half(1, "xxxx")),
        )
        analysis = analyze_shader(
            blob,
            samplers,
            {"inVariable0": (0.5,)},
            deferred=True,
            blended=False,
        )
        self.assertEqual(("inSampler0",), analysis.color_sources)
        self.assertEqual(
            ColorProduct(
                (1.0, 1.0, 1.0),
                (factor("inSampler0", "RGB"), factor(VERTEX_COLOR, "RGB")),
            ),
            analysis.base_color,
        )
        self.assertEqual((0.0, 0.0, 0.0), analysis.emission.tint)
        self.assertEqual(
            (NormalMap("inSampler1", "RG", 1.0, False, False),), analysis.normals
        )
        self.assertEqual(
            ScalarProduct(0.5, (factor("inSampler2", "G"),)),
            analysis.specular_intensity,
        )
        self.assertEqual(
            ScalarProduct(1.0, (factor("inSampler2", "R"),)), analysis.specular_gloss
        )
        self.assertEqual("inSampler0", analysis.cutout.mask.factors[0].source)
        self.assertEqual("A", analysis.cutout.mask.factors[0].channel)
        self.assertAlmostEqual(0.3, analysis.cutout.threshold, places=3)
        self.assertFalse(analysis.cutout.keep_below)
        coordinates = analysis.coordinates_for("inSampler0")
        self.assertEqual((0, False), (coordinates.uv_set, coordinates.second_pair))
        self.assertEqual(((1.0, 0.0), (0.0, 1.0)), coordinates.matrix)
        self.assertEqual((0.0, 0.0), coordinates.offset)
        # Declared by the material but never sampled by the program.
        self.assertIsNone(analysis.coordinates_for(LIGHTMAP_SAMPLER))

    def test_green_alpha_normal_with_inverted_y(self) -> None:
        blob = shader_object(
            ("inSampler0",),
            sample(3, 0, expand=True),
            instruction(MOV, X, 2, half(3, "yyyy")),
            instruction(MOV, 2, 2, half(3, "wwww", negate=True)),
            *store_normal(2),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=True, blended=False)
        self.assertEqual(
            (NormalMap("inSampler0", "GA", 1.0, False, True),), analysis.normals
        )
        self.assertEqual((), analysis.color_sources)

    def test_scrolled_second_uv_pair(self) -> None:
        blob = shader_object(
            ("inSampler0",),
            instruction(
                MAD, XY, 4, varying("zwww"), literal("xxxx"), literal("yzzz"),
                constant=(2.0, 0.25, -0.5), interpolant=UV_INPUT, to_full=True,
            ),
            instruction(TEX, XYZW, 0, full(4), unit=0),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=True, blended=False)
        coordinates = analysis.coordinates_for("inSampler0")
        self.assertTrue(coordinates.second_pair)
        self.assertEqual(((2.0, 0.0), (0.0, 2.0)), coordinates.matrix)
        self.assertEqual((0.25, -0.5), coordinates.offset)

    def test_forward_pass_separates_emission_from_albedo(self) -> None:
        samplers = ("inSampler0", "inSampler1", LIGHT_PROBE_SAMPLER)
        blob = shader_object(
            samplers,
            sample(1, 0),
            sample(2, 1),
            sample(3, 2),
            # albedo * (4 * probe) + glow
            instruction(MUL, XYZ, 3, half(3), literal("xxxx"), constant=(4.0,)),
            instruction(MAD, XYZ, 0, half(1), half(3), half(2)),
            instruction(MOV, W, 0, half(1, "wwww")),
        )
        analysis = analyze_shader(blob, samplers[:2], deferred=False, blended=True)
        self.assertEqual(
            ColorProduct((1.0, 1.0, 1.0), (factor("inSampler0", "RGB"),)),
            analysis.base_color,
        )
        self.assertEqual(
            ColorProduct((1.0, 1.0, 1.0), (factor("inSampler1", "RGB"),)),
            analysis.emission,
        )
        self.assertEqual(
            ScalarProduct(1.0, (factor("inSampler0", "A"),)), analysis.opacity
        )
        self.assertIsNone(analysis.specular_intensity)
        self.assertFalse(analysis.opacity_estimated)

    def test_dissolve_is_one_minus_a_ratio(self) -> None:
        blob = shader_object(
            ("inSampler0",),
            sample(1, 0),
            instruction(MOV, XYZW, 0, half(1)),
            instruction(
                DIV, W, 1, varying(), half(1, "wwww"), interpolant=VERTEX_COLOR_INPUT
            ),
            instruction(
                ADD, W, 0, half(1, negate=True), literal("xxxx"), constant=(1.0,)
            ),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=False, blended=True)
        self.assertFalse(analysis.opacity_estimated)
        self.assertEqual(
            ScalarProduct(
                1.0,
                (
                    Factor("inSampler0", "A", -1, 0.0, 1.0),
                    factor("vertex color", "A"),
                ),
                complement=True,
            ),
            analysis.opacity,
        )

    def test_opacity_without_a_simple_form_is_estimated(self) -> None:
        # A hard-edged mask: saturate(4 * a - 1.5) * vertex alpha.
        blob = shader_object(
            ("inSampler0",),
            sample(1, 0),
            instruction(MOV, XYZ, 0, half(1)),
            instruction(
                MAD,
                W,
                1,
                half(1),
                literal("xxxx"),
                literal("yyyy"),
                constant=(4.0, -1.5),
                saturate=True,
            ),
            instruction(MUL, W, 0, half(1), varying(), interpolant=VERTEX_COLOR_INPUT),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=False, blended=True)
        self.assertTrue(analysis.opacity_estimated)
        self.assertEqual(
            {("inSampler0", "A"), ("vertex color", "A")},
            {(item.source, item.channel) for item in analysis.opacity.factors},
        )
        self.assertTrue(all(item.scale > 0.0 for item in analysis.opacity.factors))

    def test_reduced_resolution_passes_store_a_square_root(self) -> None:
        blob = shader_object(
            ("inSampler0",), sample(1, 0), instruction(MOV, XYZW, 0, half(1))
        )
        for square_root, exponent in ((False, 1), (True, 2)):
            with self.subTest(square_root=square_root):
                analysis = analyze_shader(
                    blob,
                    ("inSampler0",),
                    deferred=False,
                    blended=False,
                    square_root=square_root,
                )
                self.assertEqual(
                    ColorProduct(
                        (1.0, 1.0, 1.0),
                        (Factor("inSampler0", "RGB", exponent, 0.0, 1.0),),
                    ),
                    analysis.emission,
                )

    def test_faint_light_beam_is_still_measured(self) -> None:
        blob = shader_object(
            ("inSampler0",),
            sample(1, 0),
            instruction(MUL, XYZ, 0, half(1), literal("xxxx"), constant=(0.006,)),
            instruction(MOV, W, 0, half(1)),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=False, blended=True)
        self.assertEqual((factor("inSampler0", "RGB"),), analysis.emission.factors)
        for value in analysis.emission.tint:
            self.assertAlmostEqual(0.006, value, places=5)

    def test_forward_colour_without_a_simple_form_is_estimated(self) -> None:
        # A texture whose brightness is masked by a hard-edged vertex colour.
        blob = shader_object(
            ("inSampler0",),
            sample(1, 0),
            instruction(
                MAD,
                W,
                2,
                varying(),
                literal("xxxx"),
                literal("yyyy"),
                constant=(4.0, -1.5),
                saturate=True,
                interpolant=VERTEX_COLOR_INPUT,
            ),
            instruction(MUL, XYZ, 0, half(1), half(2, "wwww")),
            instruction(MOV, W, 0, half(1)),
        )
        analysis = analyze_shader(blob, ("inSampler0",), deferred=False, blended=True)
        self.assertTrue(analysis.emission_estimated)
        self.assertEqual(
            {("inSampler0", "RGB"), ("vertex color", "A")},
            {(item.source, item.channel) for item in analysis.emission.factors},
        )

    def test_ramp_lookups_that_ignore_the_mesh_keep_their_position(self) -> None:
        def ramp(*lookup):
            blob = shader_object(
                ("inRampSampler0",),
                *lookup,
                instruction(TEX, XYZW, 1, full(4), unit=0),
                instruction(MOV, XYZW, 0, half(1)),
            )
            return analyze_shader(
                blob, ("inRampSampler0",), deferred=False, blended=True
            ).coordinates_for("inRampSampler0")

        heat = ramp(
            instruction(MOV, XYZW, 4, literal(), constant=(0.25, 0.5), to_full=True)
        )
        self.assertEqual((0.25, 0.5), heat.offset)
        self.assertEqual(((0.0, 0.0), (0.0, 0.0)), heat.matrix)
        self.assertFalse(heat.estimated)

        # The window position stands for anything that depends on the view.
        screen = ramp(
            instruction(
                MUL,
                XYZW,
                4,
                varying(),
                literal(),
                constant=(1.0 / 1280.0, 0.0),
                to_full=True,
                interpolant=0,
            )
        )
        self.assertEqual((0.5, 0.0), screen.offset)
        self.assertTrue(screen.estimated)

    def test_blend_that_is_not_a_product_is_reported_as_unknown(self) -> None:
        blob = shader_object(
            ("inSampler0", "inSampler1"),
            sample(1, 0),
            sample(2, 1),
            instruction(ADD, XYZ, 0, half(1), half(2)),
        )
        analysis = analyze_shader(
            blob,
            ("inSampler0", "inSampler1"),
            deferred=True,
            blended=False,
        )
        self.assertIsNone(analysis.base_color)
        self.assertEqual({"inSampler0", "inSampler1"}, set(analysis.color_sources))

    def test_unsupported_program_returns_none(self) -> None:
        blob = shader_object((), instruction(BRANCH, X, 0))
        self.assertIsNone(analyze_shader(blob, (), deferred=True, blended=False))


if __name__ == "__main__":
    unittest.main()
