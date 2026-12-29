"""RSX shader containers and a small many-sample evaluator for them.

``ShaderResource`` objects store one vertex and one fragment program for the
PlayStation 3 RSX, each inside an ``SHO`` version 8 container. This module
decodes the containers and runs the programs on plain numbers. It never executes
machine code: every instruction is interpreted, only known opcodes are accepted,
and shipped programs are straight-line code, so evaluation always terminates.

All values are evaluated for several independent samples ("lanes") at once.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Final, TypeAlias

from .errors import FormatError

try:
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover - Blender bundles NumPy
    np = None

if TYPE_CHECKING:
    from numpy.typing import NDArray

    Lanes: TypeAlias = "NDArray[np.float32]"

SHO_SIGNATURE: Final = b"SHO\x08"
MAX_INSTRUCTIONS: Final = 4096
UNIFORM_PREFIX: Final = "inVU.m"
ATTRIBUTE_PREFIX: Final = "inV.m"

#: Fragment outputs in render-target order as (full, half) register numbers.
FRAGMENT_OUTPUTS: Final = ((0, 0), (2, 4), (3, 6), (4, 8))


class UnsupportedShaderError(FormatError):
    """The program uses something the evaluator does not model."""


@lru_cache(maxsize=4096)
def shader_name_hash(name: str) -> int:
    """Hash an engine shader-input name: CRC-32 without the final inversion."""

    return zlib.crc32(name.encode("utf-8")) ^ 0xFFFFFFFF


def uniform_hash(name: str) -> int:
    """Hash a sampler or variable name as render effects spell it."""

    return shader_name_hash(UNIFORM_PREFIX + name)


@dataclass(frozen=True, slots=True)
class ShaderParameter:
    name_hash: int
    columns: int
    row_count: int
    #: First constant register of a vertex-program parameter.
    register: int | None
    #: Code quads that hold each row of a fragment-program parameter.
    code_quads: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class ShaderContainer:
    is_fragment: bool
    attributes: tuple[tuple[int, int], ...]
    parameters: tuple[ShaderParameter, ...]
    samplers: tuple[tuple[int, int], ...]
    code: bytes
    control: int
    literals: tuple[tuple[int, tuple[float, float, float, float]], ...]

    def sampler_unit(self, name: str) -> int | None:
        wanted = uniform_hash(name)
        return next(
            (unit for name_hash, unit in self.samplers if name_hash == wanted),
            None,
        )


@dataclass(frozen=True, slots=True)
class ShaderProgramPair:
    vertex: ShaderContainer
    fragment: ShaderContainer


def parse_shader_object(
    shader_object: bytes,
    *,
    source: str = "<shader>",
) -> ShaderProgramPair:
    """Split a ``ShaderResource`` payload into its two programs."""

    try:
        _, vertex_size = struct.unpack_from(">2I", shader_object, 0)
        fragment_start = 8 + vertex_size + 4
        (fragment_size,) = struct.unpack_from(
            ">I",
            shader_object,
            8 + vertex_size,
        )
        if fragment_start + fragment_size != len(shader_object):
            raise FormatError(
                "shader program sizes do not cover the shader object",
                source=source,
                expected=len(shader_object),
                observed=fragment_start + fragment_size,
            )
        vertex = _parse_container(shader_object[8 : 8 + vertex_size], source)
        fragment = _parse_container(shader_object[fragment_start:], source)
    except struct.error as exc:
        raise FormatError(
            "shader object is truncated",
            source=source,
            observed=str(exc),
        ) from exc
    if vertex.is_fragment or not fragment.is_fragment:
        raise FormatError(
            "shader object does not hold a vertex and a fragment program",
            source=source,
        )
    return ShaderProgramPair(vertex, fragment)


def _parse_container(blob: bytes, source: str) -> ShaderContainer:
    if blob[:4] != SHO_SIGNATURE:
        raise FormatError(
            "invalid shader container signature",
            source=source,
            expected=SHO_SIGNATURE,
            observed=blob[:4],
        )
    (kind,) = struct.unpack_from(">I", blob, 4)
    if kind not in (0, 1):
        raise FormatError(
            "unknown shader container kind",
            source=source,
            expected="0 or 1",
            observed=kind,
        )
    (
        _,
        attribute_count,
        parameter_count,
        sampler_count,
        attribute_offset,
        parameter_offset,
        sampler_offset,
        program_offset,
    ) = struct.unpack_from(">8H", blob, 8)
    attributes = tuple(
        struct.unpack_from(">II", blob, attribute_offset + 8 * index)
        for index in range(attribute_count)
    )
    samplers = tuple(
        struct.unpack_from(">II", blob, sampler_offset + 8 * index)
        for index in range(sampler_count)
    )
    raw_parameters = [
        struct.unpack_from(">IBBHHH", blob, parameter_offset + 12 * index)
        for index in range(parameter_count)
    ]
    if kind == 0:
        code, literals = _vertex_code(blob, program_offset)
        control = 0
        patch_groups: tuple[tuple[int, ...], ...] = ()
    else:
        code, control, patch_groups = _fragment_code(blob, program_offset)
        literals = ()
    if len(code) % 16 or len(code) > MAX_INSTRUCTIONS * 16:
        raise FormatError(
            "invalid shader code size",
            source=source,
            observed=len(code),
        )

    parameters = []
    for name_hash, _, columns, rows, register, patch_list in raw_parameters:
        code_quads: tuple[tuple[int, ...], ...] = ()
        if patch_list != 0xFFFF:
            code_quads = tuple(
                patch_groups[group] if group < len(patch_groups) else ()
                for group in struct.unpack_from(f">{rows}H", blob, patch_list)
            )
        parameters.append(
            ShaderParameter(
                name_hash=name_hash,
                columns=columns,
                row_count=rows,
                register=None if register == 0xFFFF else register,
                code_quads=code_quads,
            )
        )
    return ShaderContainer(
        is_fragment=kind == 1,
        attributes=attributes,
        parameters=tuple(parameters),
        samplers=samplers,
        code=code,
        control=control,
        literals=literals,
    )


def _vertex_code(
    blob: bytes,
    offset: int,
) -> tuple[
    bytes,
    tuple[tuple[int, tuple[float, float, float, float]], ...],
]:
    instruction_count, _, _, _, _, end, code_offset, literal_count = (
        struct.unpack_from(">HHIIIHHI", blob, offset)
    )
    code = blob[offset + code_offset : offset + end]
    if len(code) != instruction_count * 16:
        raise FormatError(
            "vertex program size does not match its instruction count",
            expected=instruction_count * 16,
            observed=len(code),
        )
    if literal_count > 468:
        raise FormatError(
            "vertex program has too many literals",
            observed=literal_count,
        )
    registers = struct.unpack_from(f">{literal_count}I", blob, offset + 24)
    literal_start = offset + code_offset - 16 * literal_count
    return code, tuple(
        (register, struct.unpack_from(">4f", blob, literal_start + 16 * index))
        for index, register in enumerate(registers)
    )


def _fragment_code(
    blob: bytes,
    offset: int,
) -> tuple[bytes, int, tuple[tuple[int, ...], ...]]:
    code_size, _, control, _, code_offset, group_count = struct.unpack_from(
        ">6I",
        blob,
        offset,
    )
    if group_count > 0xFFFF:
        raise FormatError(
            "fragment program has too many patch groups",
            observed=group_count,
        )
    groups = []
    for index in range(group_count):
        (relative,) = struct.unpack_from(">I", blob, offset + 24 + 4 * index)
        start = offset + relative
        (quad_count,) = struct.unpack_from(">H", blob, start)
        groups.append(struct.unpack_from(f">{quad_count}H", blob, start + 2))
    code = blob[offset + code_offset : offset + code_offset + code_size]
    if len(code) != code_size:
        raise FormatError(
            "fragment program is truncated",
            expected=code_size,
            observed=len(code),
        )
    return code, control, tuple(groups)


# --------------------------------------------------------------------------
# Lane helpers


def _constant(value: float, lanes: int) -> Lanes:
    return np.full(lanes, value, dtype=np.float32)


def as_lanes(values, lanes: int) -> Lanes:
    """Broadcast four numbers or a ``(4, lanes)`` array to lane form."""

    array = np.asarray(values, dtype=np.float32)
    if array.ndim == 1:
        array = np.repeat(array[:, None], lanes, axis=1)
    if array.shape != (4, lanes):
        raise ValueError(f"expected shape (4, {lanes}), got {array.shape}")
    return array


def _test_condition(value: Lanes, tests: int) -> Lanes:
    """Apply an RSX condition mask: 1 is less, 2 equal, 4 greater than zero."""

    passes = np.zeros(value.shape, dtype=bool)
    if tests & 1:
        passes |= value < 0.0
    if tests & 2:
        passes |= value == 0.0
    if tests & 4:
        passes |= value > 0.0
    return passes


def _dot(left: Lanes, right: Lanes, count: int) -> Lanes:
    return (left[:count] * right[:count]).sum(axis=0)


def _splat(value: Lanes) -> Lanes:
    return np.broadcast_to(value, (4, value.shape[-1]))


def _reciprocal(value: Lanes) -> Lanes:
    return 1.0 / value


def _reciprocal_sqrt(value: Lanes) -> Lanes:
    return 1.0 / np.sqrt(np.abs(value))


def _log2(value: Lanes) -> Lanes:
    return np.log2(np.abs(value))


# --------------------------------------------------------------------------
# Vertex programs

_VERTEX_TEMPORARIES: Final = 48
_VERTEX_CONSTANTS: Final = 512


def run_vertex_program(
    program: ShaderContainer,
    attributes: Mapping[int, Lanes],
    uniforms: Mapping[int, Lanes],
    lanes: int,
) -> dict[int, Lanes]:
    """Run a vertex program and return its written output registers.

    ``attributes`` and ``uniforms`` are keyed by name hash. Uniform arrays have
    shape ``(rows, 4, lanes)``; anything missing reads as zero.
    """

    inputs = {
        slot: attributes[name_hash]
        for name_hash, slot in program.attributes
        if name_hash in attributes
    }
    constants: dict[int, Lanes] = {
        register: as_lanes(value, lanes) for register, value in program.literals
    }
    for parameter in program.parameters:
        value = uniforms.get(parameter.name_hash)
        if value is None or parameter.register is None:
            continue
        for row in range(min(parameter.row_count, len(value))):
            constants[parameter.register + row] = value[row]

    zero = np.zeros((4, lanes), dtype=np.float32)
    default_input = as_lanes((0.0, 0.0, 0.0, 1.0), lanes)
    temporaries: dict[int, Lanes] = {}
    outputs: dict[int, Lanes] = {}
    conditions: dict[int, Lanes] = {}

    def write(
        target: dict[int, Lanes],
        register: int,
        mask: tuple[int, ...],
        value: Lanes,
        passes: Lanes | None,
    ) -> None:
        current = target.get(register)
        updated = zero.copy() if current is None else current.copy()
        for component in mask:
            updated[component] = (
                value[component]
                if passes is None
                else np.where(
                    passes[component],
                    value[component],
                    updated[component],
                )
            )
        target[register] = updated

    words = struct.unpack(f">{len(program.code) // 4}I", program.code)
    for start in range(0, len(words), 4):
        d0, d1, d2, d3 = words[start : start + 4]
        condition_register = (d0 >> 25) & 1
        passes = None
        if (d0 >> 13) & 1 and (d0 >> 10) & 7 != 7:
            tested = conditions.get(condition_register, zero)[
                ((d0 >> 8) & 3, (d0 >> 6) & 3, (d0 >> 4) & 3, (d0 >> 2) & 3),
                :,
            ]
            passes = _test_condition(tested, (d0 >> 10) & 7)
        if (d3 >> 1) & 1 or (d0 >> 27) & 1:
            raise UnsupportedShaderError("indexed vertex operand")
        input_slot = (d1 >> 8) & 0xF
        constant_slot = (d1 >> 12) & 0x3FF
        vector_opcode = (d1 >> 22) & 0x1F
        scalar_opcode = (d1 >> 27) & 0x1F
        raw_operands = (
            ((d1 & 0xFF) << 9) | (d2 >> 23),
            (d2 >> 6) & 0x1FFFF,
            ((d2 & 0x3F) << 11) | (d3 >> 21),
        )

        def operand(
            index: int,
            raw_operands=raw_operands,
            input_slot=input_slot,
            constant_slot=constant_slot,
            absolute=(d0 >> 21) & 7,
        ) -> Lanes:
            raw = raw_operands[index]
            kind = raw & 3
            if kind == 1:
                value = temporaries.get((raw >> 2) & 0x3F, zero)
            elif kind == 2:
                value = inputs.get(input_slot, default_input)
            elif kind == 3:
                value = constants.get(constant_slot, zero)
            else:
                value = zero
            swizzle = (
                (raw >> 14) & 3,
                (raw >> 12) & 3,
                (raw >> 10) & 3,
                (raw >> 8) & 3,
            )
            value = value[swizzle, :]
            if (absolute >> index) & 1:
                value = np.abs(value)
            return -value if (raw >> 16) & 1 else value

        vector_result = _vertex_vector_operation(vector_opcode, operand)
        scalar_result = _vertex_scalar_operation(scalar_opcode, operand)
        if (d0 >> 26) & 1:
            if vector_result is not None:
                vector_result = np.clip(vector_result, 0.0, 1.0)
            if scalar_result is not None:
                scalar_result = np.clip(scalar_result, 0.0, 1.0)

        output_register = (d3 >> 2) & 0x1F
        vector_mask = tuple(
            component for component in range(4) if (d3 >> (16 - component)) & 1
        )
        scalar_mask = tuple(
            component for component in range(4) if (d3 >> (20 - component)) & 1
        )
        vector_to_output = bool((d0 >> 30) & 1)
        if vector_result is not None and vector_mask:
            temporary = (d0 >> 15) & 0x3F
            if temporary != 0x3F:
                write(temporaries, temporary, vector_mask, vector_result, passes)
            if vector_to_output and output_register != 0x1F:
                write(
                    outputs,
                    output_register,
                    vector_mask,
                    vector_result,
                    passes,
                )
            if (d0 >> 14) & 1:
                write(
                    conditions,
                    condition_register,
                    vector_mask,
                    vector_result,
                    passes,
                )
        if scalar_result is not None and scalar_mask:
            temporary = (d3 >> 7) & 0x3F
            if temporary != 0x3F:
                write(temporaries, temporary, scalar_mask, scalar_result, passes)
            elif not vector_to_output and output_register != 0x1F:
                write(
                    outputs,
                    output_register,
                    scalar_mask,
                    scalar_result,
                    passes,
                )
        if d3 & 1:
            break
    return outputs


def _vertex_vector_operation(
    opcode: int,
    operand: Callable[[int], Lanes],
) -> Lanes | None:
    if opcode == 0x00:
        return None
    a = operand(0)
    if opcode == 0x01:
        return a
    if opcode == 0x02:
        return a * operand(1)
    if opcode == 0x03:
        return a + operand(2)
    if opcode == 0x04:
        return a * operand(1) + operand(2)
    if opcode == 0x05:
        return _splat(_dot(a, operand(1), 3))
    if opcode == 0x06:
        b = operand(1)
        return _splat(_dot(a, b, 3) + b[3])
    if opcode == 0x07:
        return _splat(_dot(a, operand(1), 4))
    if opcode == 0x09:
        return np.minimum(a, operand(1))
    if opcode == 0x0A:
        return np.maximum(a, operand(1))
    if opcode == 0x0E:
        return a - np.floor(a)
    if opcode == 0x0F:
        return np.floor(a)
    comparison = _COMPARISONS.get(
        {
            0x0B: "lt",
            0x0C: "ge",
            0x10: "eq",
            0x11: "false",
            0x12: "gt",
            0x13: "le",
            0x14: "ne",
            0x15: "true",
        }.get(opcode, "")
    )
    if comparison is not None:
        return comparison(a, operand(1)).astype(np.float32)
    if opcode == 0x16:
        return np.sign(a)
    raise UnsupportedShaderError(
        "vertex vector opcode is not modelled",
        observed=f"{opcode:#x}",
    )


def _vertex_scalar_operation(
    opcode: int,
    operand: Callable[[int], Lanes],
) -> Lanes | None:
    if opcode == 0x00:
        return None
    a = operand(2)
    if opcode == 0x01:
        return a
    x = a[0]
    operation = {
        0x02: _reciprocal,
        0x03: _reciprocal,
        0x04: _reciprocal_sqrt,
        0x0D: _log2,
        0x0E: np.exp2,
        0x0F: np.sin,
        0x10: np.cos,
    }.get(opcode)
    if operation is not None:
        return _splat(operation(x))
    if opcode == 0x07:
        return _lit(a)
    raise UnsupportedShaderError(
        "vertex scalar opcode is not modelled",
        observed=f"{opcode:#x}",
    )


def _lit(value: Lanes) -> Lanes:
    x = np.maximum(value[0], 0.0)
    y = np.maximum(value[1], 0.0)
    result = np.ones_like(value)
    result[1] = x
    result[2] = np.where(x > 0.0, np.power(y, value[3]), 0.0)
    return result


# --------------------------------------------------------------------------
# Fragment programs


_COMPARISONS = {
    "lt": lambda a, b: a < b,
    "ge": lambda a, b: a >= b,
    "le": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "ne": lambda a, b: a != b,
    "eq": lambda a, b: a == b,
    "true": lambda a, b: np.ones_like(a, dtype=bool),
    "false": lambda a, b: np.zeros_like(a, dtype=bool),
}

_FRAGMENT_COMPARISONS = {
    0x0A: "lt",
    0x0B: "ge",
    0x0C: "le",
    0x0D: "gt",
    0x0E: "ne",
    0x0F: "eq",
    0x20: "true",
    0x21: "false",
}

_TEXTURE_OPCODES = frozenset({0x17, 0x18, 0x19, 0x2F, 0x31})
_KILL = 0x12
_SET_LESS = 0x0A
_SET_GREATER = 0x0D
_RESULT_SCALES = (1.0, 2.0, 4.0, 8.0, 1.0, 0.5, 0.25, 0.125)

TextureFetch: TypeAlias = "Callable[[int, Lanes], Lanes]"


class _FragmentRegisters:
    """Full and half registers sharing storage, converted only when needed.

    ``H2n`` and ``H2n+1`` are the two halves of ``Rn``. Shipped G-buffer shaders
    write a normal as two half floats and read the same bits back as one word.
    """

    __slots__ = ("_full", "_half", "_lanes")

    def __init__(self, lanes: int) -> None:
        self._lanes = lanes
        self._full: dict[tuple[int, int], Lanes] = {}
        self._half: dict[tuple[int, int], Lanes] = {}

    def read(self, register: int, half: bool) -> Lanes:
        reader = self._read_half if half else self._read_full
        return np.stack([reader(register, component) for component in range(4)])

    def _read_full(self, register: int, component: int) -> Lanes:
        value = self._full.get((register, component))
        if value is not None:
            return value
        half_register = register * 2 + (component >> 1)
        low = self._half.get((half_register, (component & 1) * 2))
        high = self._half.get((half_register, (component & 1) * 2 + 1))
        if low is None and high is None:
            return np.zeros(self._lanes, dtype=np.float32)
        return pack_halves(
            np.zeros(self._lanes, dtype=np.float32) if low is None else low,
            np.zeros(self._lanes, dtype=np.float32) if high is None else high,
        )

    def _read_half(self, register: int, component: int) -> Lanes:
        value = self._half.get((register, component))
        if value is not None:
            return value
        full = self._full.get(
            (register >> 1, (register & 1) * 2 + (component >> 1))
        )
        if full is None:
            return np.zeros(self._lanes, dtype=np.float32)
        return unpack_halves(full)[component & 1]

    def write(
        self,
        register: int,
        half: bool,
        component: int,
        value: Lanes,
    ) -> None:
        if half:
            partner = component ^ 1
            if (register, partner) not in self._half:
                self._half[(register, partner)] = self._read_half(
                    register,
                    partner,
                )
            self._half[(register, component)] = value.astype(np.float16).astype(
                np.float32
            )
            self._full.pop(
                (register >> 1, (register & 1) * 2 + (component >> 1)),
                None,
            )
            return
        self._full[(register, component)] = value
        half_register = register * 2 + (component >> 1)
        self._half.pop((half_register, (component & 1) * 2), None)
        self._half.pop((half_register, (component & 1) * 2 + 1), None)


def pack_halves(low: Lanes, high: Lanes) -> Lanes:
    """Store two half floats in the bits of one single float."""

    bits = low.astype(np.float16).view(np.uint16).astype(np.uint32)
    bits |= high.astype(np.float16).view(np.uint16).astype(np.uint32) << 16
    return bits.view(np.float32)


def unpack_halves(value: Lanes) -> tuple[Lanes, Lanes]:
    bits = np.ascontiguousarray(value, dtype=np.float32).view(np.uint32)
    return (
        (bits & 0xFFFF).astype(np.uint16).view(np.float16).astype(np.float32),
        (bits >> 16).astype(np.uint16).view(np.float16).astype(np.float32),
    )


@dataclass(frozen=True, slots=True)
class Discard:
    """One conditional ``KIL``: the pixel survives while the test holds.

    The test is ``value > reference``, or ``value < reference`` when
    ``keep_below`` is set. Whether equality survives is not tracked.
    """

    value: Lanes
    reference: Lanes
    keep_below: bool


def run_fragment_program(
    program: ShaderContainer,
    varyings: Mapping[int, Lanes],
    uniforms: Mapping[int, Lanes],
    fetch: TextureFetch,
    lanes: int,
    discards: list[Discard] | None = None,
) -> tuple[Lanes, ...]:
    """Run a fragment program and return its four render-target colours.

    ``varyings`` is keyed by RSX fragment-input number, ``uniforms`` by name
    hash with arrays of shape ``(rows, 4, lanes)``. ``fetch`` receives the
    texture unit and coordinates of every sample. Discarded lanes still get a
    colour; the tests that would drop them are appended to ``discards``.
    """

    words = struct.unpack(f">{len(program.code) // 4}I", program.code)
    words = tuple(((word & 0xFFFF) << 16) | (word >> 16) for word in words)
    patched: dict[int, Lanes] = {}
    for parameter in program.parameters:
        value = uniforms.get(parameter.name_hash)
        if value is None:
            continue
        for row, quads in enumerate(parameter.code_quads):
            if row < len(value):
                for quad in quads:
                    patched[quad] = value[row]

    registers = _FragmentRegisters(lanes)
    condition = [
        np.zeros((4, lanes), dtype=np.float32),
        np.zeros((4, lanes), dtype=np.float32),
    ]
    # Operands of the comparison that last set each condition register.
    compared: list[tuple[int, Lanes, Lanes] | None] = [None, None]
    default_varying = as_lanes((0.0, 0.0, 0.0, 1.0), lanes)
    quad = 0
    quad_count = len(words) // 4
    while quad < quad_count:
        destination, *sources = words[quad * 4 : quad * 4 + 4]
        quad += 1
        if (sources[1] >> 31) & 1:
            raise UnsupportedShaderError("fragment program branches")
        opcode = (destination >> 24) & 0x3F
        literal = None
        if any(source & 3 == 2 for source in sources[: _operand_count(opcode)]):
            if quad >= quad_count:
                raise FormatError("fragment program constant is truncated")
            literal = patched.get(quad)
            if literal is None:
                raw = struct.pack(">4I", *words[quad * 4 : quad * 4 + 4])
                literal = as_lanes(struct.unpack(">4f", raw), lanes)
            quad += 1

        def operand(
            index: int,
            sources=sources,
            literal=literal,
            input_index=(destination >> 13) & 0xF,
        ) -> Lanes:
            raw = sources[index]
            kind = raw & 3
            if kind == 0:
                value = registers.read((raw >> 2) & 0x3F, bool((raw >> 8) & 1))
            elif kind == 1:
                value = varyings.get(input_index, default_varying)
            elif literal is not None:
                value = literal
            else:
                raise UnsupportedShaderError("invalid fragment operand")
            swizzle = tuple((raw >> (9 + 2 * item)) & 3 for item in range(4))
            value = value[swizzle, :]
            if (raw >> (29 if index == 0 else 18)) & 1:
                value = np.abs(value)
            return -value if (raw >> 17) & 1 else value

        if opcode == _KILL and discards is not None:
            discard = _discard(condition, compared, destination, sources[0])
            if discard is not None:
                discards.append(discard)
        if (destination >> 8) & 1:
            compared[(sources[0] >> 30) & 1] = (
                (opcode, operand(0), operand(1))
                if opcode in (_SET_LESS, _SET_GREATER)
                else None
            )

        if opcode in _TEXTURE_OPCODES:
            coordinates = operand(0)
            if opcode == 0x18:
                coordinates = coordinates / coordinates[3]
            result = fetch((destination >> 17) & 0xF, coordinates)
            if (destination >> 21) & 1:
                result = result * 2.0 - 1.0
        else:
            result = _fragment_operation(opcode, operand, lanes)
        if result is not None:
            scale = _RESULT_SCALES[(sources[1] >> 28) & 7]
            if scale != 1.0:
                result = result * scale
            if (destination >> 31) & 1:
                result = np.clip(result, 0.0, 1.0)
            elif (destination >> 22) & 3 == 2 and opcode not in _TEXTURE_OPCODES:
                result = np.clip(result, -2.0, 2.0)
            _write_fragment_result(
                registers,
                condition,
                destination,
                sources[0],
                result,
            )
        if destination & 1:
            break

    use_full = bool(program.control & 0x40)
    return tuple(
        registers.read(full if use_full else half, not use_full)
        for full, half in FRAGMENT_OUTPUTS
    )


def _discard(
    condition: list[Lanes],
    compared: list[tuple[int, Lanes, Lanes] | None],
    destination: int,
    source: int,
) -> Discard | None:
    tests = (source >> 18) & 7
    if tests in (0, 7):
        return None
    component = next(
        (
            (source >> (21 + 2 * item)) & 3
            for item in range(4)
            if (destination >> (9 + item)) & 1
        ),
        None,
    )
    if component is None:
        return None
    register = (source >> 31) & 1
    comparison = compared[register]
    if comparison is None:
        # The tested register holds a plain value; bits are lt, eq and gt.
        if tests not in (1, 3, 4, 6):
            return None
        value = condition[register][component]
        return Discard(value, np.zeros_like(value), tests >= 4)
    opcode, left, right = comparison
    if tests not in (2, 5):
        return None
    # The register is one where the comparison held and zero elsewhere.
    kills_when_true = tests == 5
    return Discard(
        left[component],
        right[component],
        (opcode == _SET_LESS) != kills_when_true,
    )


def _write_fragment_result(
    registers: _FragmentRegisters,
    condition: list[Lanes],
    destination: int,
    source: int,
    result: Lanes,
) -> None:
    tests = (source >> 18) & 7
    register = (destination >> 1) & 0x3F
    half = bool((destination >> 7) & 1)
    writes_register = not (destination >> 30) & 1
    updates_condition = bool((destination >> 8) & 1)
    condition_read = condition[(source >> 31) & 1]
    condition_write = (source >> 30) & 1
    current = (
        registers.read(register, half)
        if writes_register and tests != 7
        else None
    )
    updated_condition = condition[condition_write].copy()
    for component in range(4):
        if not (destination >> (9 + component)) & 1:
            continue
        value = np.ascontiguousarray(result[component], dtype=np.float32)
        passes = None
        if tests != 7:
            passes = _test_condition(
                condition_read[(source >> (21 + 2 * component)) & 3],
                tests,
            )
        if writes_register:
            registers.write(
                register,
                half,
                component,
                value
                if passes is None or current is None
                else np.where(passes, value, current[component]),
            )
        if updates_condition:
            updated_condition[component] = (
                value
                if passes is None
                else np.where(passes, value, updated_condition[component])
            )
    if updates_condition:
        condition[condition_write] = updated_condition


def _operand_count(opcode: int) -> int:
    if opcode in (0x04, 0x19, 0x1F, 0x2E, 0x2B):
        return 3
    if opcode in (0x00, 0x20, 0x21):
        return 0
    if opcode in (
        0x01,
        0x10,
        0x11,
        0x12,
        0x13,
        0x14,
        0x15,
        0x16,
        0x17,
        0x18,
        0x1A,
        0x1B,
        0x1C,
        0x1D,
        0x1E,
        0x22,
        0x23,
        0x24,
        0x25,
        0x27,
        0x28,
        0x29,
        0x2A,
        0x2C,
        0x2D,
        0x39,
        0x3C,
    ):
        return 1
    return 2


def _fragment_operation(
    opcode: int,
    operand: Callable[[int], Lanes],
    lanes: int,
) -> Lanes | None:
    if opcode in (0x00, _KILL, 0x3D, 0x3E):
        # NOP, KIL and pipeline fences do not produce a colour.
        return None
    if opcode in (0x20, 0x21):
        return as_lanes((float(opcode == 0x20),) * 4, lanes)
    a = operand(0)
    single = _FRAGMENT_SINGLE.get(opcode)
    if single is not None:
        return single(a)
    if opcode in (0x15, 0x16):
        # Every lane is an isolated sample, so screen derivatives are zero.
        return np.zeros((4, lanes), dtype=np.float32)
    if opcode not in _FRAGMENT_DOUBLE and opcode not in (0x04, 0x1F, 0x2E):
        comparison = _FRAGMENT_COMPARISONS.get(opcode)
        if comparison is None:
            raise UnsupportedShaderError(
                "fragment opcode is not modelled",
                observed=f"{opcode:#x}",
            )
        return _COMPARISONS[comparison](a, operand(1)).astype(np.float32)
    b = operand(1)
    if opcode == 0x04:
        return a * b + operand(2)
    if opcode == 0x1F:
        return a * b + (1.0 - a) * operand(2)
    if opcode == 0x2E:
        return _splat(_dot(a, b, 2) + operand(2)[0])
    return _FRAGMENT_DOUBLE[opcode](a, b)


def _normalize(value: Lanes) -> Lanes:
    length = np.sqrt(_dot(value, value, 3))
    return np.where(length > 0.0, value / np.where(length > 0.0, length, 1.0), 0.0)


def _reflect(incident: Lanes, normal: Lanes) -> Lanes:
    return incident - 2.0 * _dot(incident, normal, 3) * normal


def _unpack_unsigned_bytes(value: Lanes) -> Lanes:
    bits = np.ascontiguousarray(value[0], dtype=np.float32).view(np.uint32)
    return np.stack(
        [
            ((bits >> shift) & 0xFF).astype(np.float32) / 255.0
            for shift in (0, 8, 16, 24)
        ]
    )


def _pack_unsigned_bytes(value: Lanes) -> Lanes:
    encoded = np.rint(np.clip(np.nan_to_num(value), 0.0, 1.0) * 255.0).astype(
        np.uint32
    )
    bits = encoded[0] | encoded[1] << 8 | encoded[2] << 16 | encoded[3] << 24
    return _splat(bits.view(np.float32))


def _unpack_half_pair(value: Lanes) -> Lanes:
    low, high = unpack_halves(value[0])
    return np.stack([low, high, low, high])


_FRAGMENT_SINGLE: dict[int, Callable[[Lanes], Lanes]] = {
    0x01: lambda a: a,
    0x10: lambda a: a - np.floor(a),
    0x11: lambda a: np.floor(a),
    0x1A: lambda a: _splat(_reciprocal(a[0])),
    0x1B: lambda a: _splat(_reciprocal_sqrt(a[0])),
    0x1C: lambda a: _splat(np.exp2(a[0])),
    0x1D: lambda a: _splat(_log2(a[0])),
    0x1E: _lit,
    0x22: lambda a: _splat(np.cos(a[0])),
    0x23: lambda a: _splat(np.sin(a[0])),
    0x24: lambda a: _splat(pack_halves(a[0], a[1])),
    0x25: _unpack_half_pair,
    0x27: _pack_unsigned_bytes,
    0x28: _unpack_unsigned_bytes,
    0x39: _normalize,
}

_FRAGMENT_DOUBLE: dict[int, Callable[[Lanes, Lanes], Lanes]] = {
    0x02: lambda a, b: a * b,
    0x03: lambda a, b: a + b,
    0x05: lambda a, b: _splat(_dot(a, b, 3)),
    0x06: lambda a, b: _splat(_dot(a, b, 4)),
    0x08: np.minimum,
    0x09: np.maximum,
    0x26: lambda a, b: _splat(np.power(np.abs(a[0]), b[0])),
    0x36: _reflect,
    0x38: lambda a, b: _splat(_dot(a, b, 2)),
    0x3A: lambda a, b: a / b[0],
    0x3B: lambda a, b: a * _reciprocal_sqrt(b[0]),
}
