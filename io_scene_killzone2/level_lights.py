"""Blender lights for the light objects placed in Killzone 2 levels.

The retail light shaders add `albedo * color * N.L * attenuation` to the
frame. Attenuation depends on the light type:

* omni lights use only a smoothstep fade that ends at the radius
* spot lights use `1 / dot((1, d, d*d), K)`, where the falloff type picks the
  term, and a smoothstep between the cosines of the cone and the hotspot
* sun lights are not attenuated

Blender lights always fall off with the square of the distance. The imported
power therefore matches the game exactly at one distance inside the lit range,
and is an approximation closer to or farther from the light.
"""

from __future__ import annotations

import math

import bpy
from mathutils import Matrix

from .kz2_assets.core import CoreObject, CoreReference
from .kz2_assets.level import Light, OmniLight, SpotLight, SunLight

LevelLight = OmniLight | SpotLight | SunLight
LEVEL_LIGHT_TYPES = ("OmniLight", "SpotLight", "SunLight")

_LIT_PRELIT_ONLY = 1
_FALLOFF_LINEAR = 1
_FALLOFF_SQUARE = 2
_BLENDER_LIGHT_TYPES = {OmniLight: "POINT", SpotLight: "SPOT", SunLight: "SUN"}


def omni_attenuation(distance: float, radius: float, fade_ratio: float) -> float:
    """Return the smoothstep fade between `radius * fade_ratio` and `radius`."""
    fade_length = radius * (1.0 - fade_ratio)
    if fade_length <= 0.0:
        return float(distance < radius)
    fade = min(1.0, max(0.0, (radius - distance) / fade_length))
    return fade * fade * (3.0 - 2.0 * fade)


def spot_attenuation(distance: float, falloff_type: int) -> float:
    if falloff_type == _FALLOFF_LINEAR:
        return 1.0 / distance
    if falloff_type == _FALLOFF_SQUARE:
        return 1.0 / (distance * distance)
    return 1.0


def blender_light_power(irradiance: float, distance: float) -> float:
    """Return the power of a Blender lamp that gives this light at a distance.

    A white Lambertian surface that faces a Blender point or spot lamp of
    power P has radiance `P / (4 * pi^2 * d^2)`. The game writes the irradiance
    value itself.
    """
    return 4.0 * math.pi**2 * irradiance * distance * distance


def spot_blend(cone_angle: float, hotspot_angle: float) -> float:
    """Map the cosine range of the game's cone fade to Blender's blend."""
    cone = math.cos(cone_angle / 2.0)
    hotspot = math.cos(min(hotspot_angle, cone_angle) / 2.0)
    return (hotspot - cone) / (1.0 - cone) if cone < 1.0 else 0.0


def create_level_light(
    collection: bpy.types.Collection,
    record: CoreObject,
    decoded: LevelLight,
    matrix: Matrix,
    *,
    global_scale: float,
    axis_basis: Matrix | None,
) -> bpy.types.Object:
    light = decoded.light
    name = light.name or f"{record.type_name}_{record.index:05d}"
    data = bpy.data.lights.new(name, _BLENDER_LIGHT_TYPES[type(decoded)])
    data.color = tuple(channel / 255.0 for channel in light.diffuse[:3])
    data.diffuse_factor = float(light.emit_diffuse)
    data.specular_factor = float(light.emit_specular)
    data.use_shadow = light.cast_shadows
    if isinstance(decoded, SunLight):
        data.energy = math.pi * light.intensity
        data.angle = 0.0
    else:
        distance, reach, attenuation = _reference_sample(decoded)
        data.energy = blender_light_power(
            light.intensity * attenuation,
            distance * global_scale,
        )
        data.shadow_soft_size = 0.0
        data.use_custom_distance = True
        data.cutoff_distance = reach * global_scale
    if isinstance(decoded, SpotLight):
        cone = math.radians(decoded.cone_angle)
        data.spot_size = cone
        data.spot_blend = spot_blend(cone, math.radians(decoded.hotspot_angle))

    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    # Game lights shine along local +Y and Blender lights along local -Z.
    correction = Matrix.Rotation(math.pi / 2.0, 4, "X")
    if axis_basis is not None:
        correction = axis_basis.to_4x4() @ correction
    obj.matrix_world = matrix @ correction
    if light.lit_flag == _LIT_PRELIT_ONLY:
        # The lightmaps already hold this light and the game does not draw it.
        obj.hide_viewport = obj.hide_render = True
    _set_light_properties(obj, decoded)
    return obj


def _reference_sample(
    decoded: OmniLight | SpotLight,
) -> tuple[float, float, float]:
    """Return the matched distance, the light's reach, and its attenuation."""
    if isinstance(decoded, OmniLight):
        reach = max(decoded.radius, 0.0)
        distance = reach / 2.0
        return (
            distance,
            reach,
            omni_attenuation(distance, reach, decoded.fade_ratio),
        )
    reach = max(decoded.far_range, 0.0)
    # The middle of the lit range on a logarithmic scale splits the error of
    # the inverse square law evenly between the near and the far end.
    distance = math.sqrt(max(decoded.near_range, 1e-3) * max(reach, 1e-3))
    return (
        distance,
        reach,
        spot_attenuation(distance, decoded.light.falloff_type),
    )


def _set_light_properties(obj: bpy.types.Object, decoded: LevelLight) -> None:
    light: Light = decoded.light
    obj["kz2_light_intensity"] = light.intensity
    obj["kz2_light_diffuse"] = tuple(light.diffuse)
    obj["kz2_light_lit_flag"] = light.lit_flag
    obj["kz2_light_falloff_type"] = light.falloff_type
    if isinstance(decoded, OmniLight):
        obj["kz2_light_radius"] = decoded.radius
        obj["kz2_light_fade_ratio"] = decoded.fade_ratio
        return
    obj["kz2_light_near_range"] = decoded.near_range
    obj["kz2_light_far_range"] = decoded.far_range
    if isinstance(decoded, SpotLight):
        obj["kz2_light_cone_angle"] = decoded.cone_angle
        obj["kz2_light_hotspot_angle"] = decoded.hotspot_angle
        projector = _reference_text(decoded.projector_texture)
        if projector:
            obj["kz2_light_projector_texture"] = projector


def _reference_text(reference: CoreReference) -> str:
    if reference.external_id:
        return reference.external_id
    if reference.local_index is not None:
        return f"object {reference.local_index}"
    return ""
