"""Render-effect and shader-resource graph parsing."""

from __future__ import annotations

import hashlib
import struct
from enum import IntEnum
from typing import Final, TypeVar

from .binary import BinaryReader
from .geometry import read_resource_prefix
from .model import (
    BlendMode,
    CompareFunction,
    CullMode,
    RenderEffect,
    RenderState,
    RenderTechnique,
    ShaderResource,
    ShaderVariable,
    TechniqueType,
    TextureBinding,
)
from .shader_analysis import SPECULAR_POWER_EXPONENT


_State = TypeVar("_State", bound=IntEnum)

#: Shader whose eight blended layers need a hand-built Blender graph.
NEW_SUN_SKY_SHADER_ID: Final = "2da9b02ce6f215167b66522f0d88082b"


def principled_specular(intensity: float, gloss: float) -> tuple[float, float]:
    """Map G-buffer specular values to Principled roughness and IOR level.

    The engine decodes ``power = 2 ** (10.5 * gloss)`` and lights with
    ``intensity * dot(N, H) ** (4 * power)``. The roughness has the same lobe
    width, and the IOR level reflects the same energy at normal incidence.
    """

    exponent = 4.0 * 2.0 ** (SPECULAR_POWER_EXPONENT * _saturate(gloss))
    roughness = (2.0 / (exponent + 2.0)) ** 0.25
    reflectance = 8.0 * _saturate(intensity) / (exponent + 2.0)
    return roughness, _saturate(reflectance / 0.08)


def decode_packed_lightmap_sample(
    packed: tuple[float, float, float, float],
) -> tuple[tuple[float, float, float], float]:
    u, v, sun_occlusion, luminance = packed
    red = _saturate(luminance + 0.375 * u - 0.125 * v - 0.125)
    green = _saturate(luminance - 0.125 * u - 0.125 * v + 0.125)
    blue = _saturate(luminance - 0.125 * u + 0.375 * v - 0.125)
    return (
        (4.0 * red * red, 4.0 * green * green, 4.0 * blue * blue),
        _saturate(sun_occlusion),
    )


def _saturate(value: float) -> float:
    return min(1.0, max(0.0, value))


def blender_lightmap_uv_mapping(
    values: tuple[float, float, float, float],
    *,
    flip_v: bool,
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Map the mesh's UV0 layer to the lightmap atlas.

    The shader samples ``(u, 1 - v)`` of ``uv * scale + offset``. ``flip_v``
    tells whether the UV layer already stores ``1 - v``.
    """

    scale_u, scale_v, offset_u, offset_v = values
    if flip_v:
        offset_v = 1.0 - offset_v - scale_v
    else:
        offset_v = 1.0 - offset_v
        scale_v = -scale_v
    return (
        (offset_u, offset_v, 0.0),
        (scale_u, scale_v, 1.0),
    )


def parse_render_effect(decoder, obj, reader: BinaryReader) -> RenderEffect:
    prefix = read_resource_prefix(decoder, reader)
    animator = decoder.core.read_reference(reader)
    technique_count = reader.count("render-technique count")
    techniques = tuple(
        _read_render_technique(decoder, reader) for _ in range(technique_count)
    )
    return RenderEffect(prefix, animator, techniques, reader.read(reader.remaining))


def parse_shader_resource(decoder, obj, reader: BinaryReader) -> ShaderResource:
    prefix = read_resource_prefix(decoder, reader)
    ibl_shading_mode = reader.u32()
    shader_object_size = reader.u32()
    shader_object = reader.read(shader_object_size)
    if reader.remaining:
        reader.fail(
            "shader resource has trailing bytes",
            expected=0,
            observed=reader.remaining,
        )
    if len(shader_object) < 12 or shader_object[8:12] != b"SHO\x08":
        reader.fail(
            "invalid shader object signature",
            expected=b"SHO\x08",
            observed=shader_object[8:12],
        )
    return ShaderResource(
        prefix=prefix,
        ibl_shading_mode=ibl_shading_mode,
        shader_object=shader_object,
        body_sha256=hashlib.sha256(shader_object).hexdigest(),
    )


def _read_enum(reader: BinaryReader, enum: type[_State]) -> _State:
    value = reader.i32()
    try:
        return enum(value)
    except ValueError:
        reader.fail(
            f"unknown render-state {enum.__name__}",
            expected=f"0..{max(enum)}",
            observed=value,
        )


def _read_render_technique(decoder, reader: BinaryReader) -> RenderTechnique:
    raw_state = reader.read(27)
    state_reader = BinaryReader.from_bytes(raw_state, source=reader.source)
    use_stencil = state_reader.u8()
    if use_stencil > 1:
        reader.fail(
            "invalid render-state stencil flag",
            expected="0 or 1",
            observed=use_stencil,
        )
    render_state = RenderState(
        use_stencil=bool(use_stencil),
        cull_mode=_read_enum(state_reader, CullMode),
        blend_mode=_read_enum(state_reader, BlendMode),
        write_depth=state_reader.u8(),
        depth_test_func=_read_enum(state_reader, CompareFunction),
        alpha_test_func=_read_enum(state_reader, CompareFunction),
        alpha_test_value=state_reader.u8(),
        enable_depth_bias=state_reader.u8(),
        enable_depth_clamp=state_reader.u8(),
        color_mask=state_reader.u16(),
        technique_type=_read_enum(state_reader, TechniqueType),
        raw=raw_state,
    )
    shader = decoder.core.read_reference(reader)
    texture_count = reader.count("texture-binding count")
    texture_bindings = tuple(
        _read_texture_binding(decoder, reader) for _ in range(texture_count)
    )
    variable_count = reader.count("shader-variable count")
    variable_bindings = tuple(
        _read_shader_variable(decoder, reader) for _ in range(variable_count)
    )
    reflection_sampler_bias = reader.f32()
    return RenderTechnique(
        render_state=render_state,
        shader=shader,
        texture_bindings=texture_bindings,
        variable_bindings=variable_bindings,
        reflection_sampler_bias=reflection_sampler_bias,
    )


def _read_texture_binding(decoder, reader: BinaryReader) -> TextureBinding:
    sampler = decoder.core.read_string_index(reader, "String")
    texture = decoder.core.read_reference(reader)
    mip_bias_bits = reader.u16()
    mip_bias = struct.unpack(">e", mip_bias_bits.to_bytes(2, "big"))[0]
    packed_sampler_state = reader.u16()
    return TextureBinding(
        sampler=sampler,
        texture=texture,
        mip_bias=mip_bias,
        mip_bias_bits=mip_bias_bits,
        packed_sampler_state=packed_sampler_state,
    )


def _read_shader_variable(decoder, reader: BinaryReader) -> ShaderVariable:
    name = decoder.core.read_string_index(reader, "String")
    variable_type = reader.u32()
    raw_value = reader.read(16)
    value_count = {1: 1, 2: 2, 3: 3, 4: 4, 9: 1}.get(variable_type)
    value = (
        struct.unpack(">4f", raw_value)[:value_count]
        if value_count is not None
        else None
    )
    animator = decoder.core.read_reference(reader)
    shader_input = decoder.core.read_string_index(reader, "String")
    return ShaderVariable(
        name=name,
        variable_type=variable_type,
        raw_value=raw_value,
        value=value,
        animator=animator,
        shader_input=shader_input,
    )
