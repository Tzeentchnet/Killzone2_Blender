"""Blender node graphs that reproduce measured Killzone 2 shaders."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TypeAlias

import bpy

from .kz2_assets.materials import principled_specular
from .kz2_assets.model import BlendMode, CullMode, RenderState
from .kz2_assets.shader_analysis import (
    LIGHTMAP_SAMPLER,
    SPECULAR_POWER_EXPONENT,
    VERTEX_COLOR,
    ColorProduct,
    Factor,
    NormalMap,
    SamplerCoordinates,
    ScalarProduct,
    ShaderAnalysis,
)

KZ2_VERTEX_COLOR_ATTRIBUTE = "KZ2Color"
#: UV layer the engine builds its tangent basis from.
DIFFUSE_UV_LAYER = "DiffuseUV"

Color: TypeAlias = "tuple[float, float, float]"
ColorValue: TypeAlias = "bpy.types.NodeSocket | Color"
ScalarValue: TypeAlias = "bpy.types.NodeSocket | float"

_BLACK: Color = (0.0, 0.0, 0.0)
_WHITE: Color = (1.0, 1.0, 1.0)
_VISIBLE = 4.0e-3
#: Emission below this share of the albedo is the shaders' built-in ambient
#: term, which the lights of the scene replace.
_AMBIENT_SHARE = 0.25

_ADDITIVE = frozenset(
    {
        BlendMode.ADD,
        BlendMode.ALPHA_ADD,
        BlendMode.MASKED_ADD,
        BlendMode.GLOW,
    }
)
_FILTERS = {
    BlendMode.MULTIPLY: 1.0,
    BlendMode.MULTIPLY_2X: 2.0,
    BlendMode.ALPHA_MULTIPLY: 1.0,
    BlendMode.ALPHA_MULTIPLY_2X: 2.0,
}
_SUBTRACTIVE = frozenset({BlendMode.SUBTRACT, BlendMode.ALPHA_SUBTRACT})
#: Blend equations that do not read the alpha output.
_OPACITY_FREE = frozenset(
    {
        BlendMode.WRITE,
        BlendMode.ADD,
        BlendMode.MASKED_ADD,
        BlendMode.GLOW,
        BlendMode.MULTIPLY,
        BlendMode.MULTIPLY_2X,
        BlendMode.SUBTRACT,
    }
)


def uv_layer_name(uv_set: int, second_pair: bool) -> str:
    """Name of the mesh UV layer that holds one stored UV pair."""

    if not second_pair:
        return f"UV{uv_set}"
    return DIFFUSE_UV_LAYER if uv_set == 0 else f"UV{uv_set}ZW"


@dataclass(slots=True)
class MaterialGraph:
    """Builds one material's nodes from its samplers and shader analysis."""

    material: bpy.types.Material
    textures: Mapping[str, bpy.types.ShaderNodeTexImage]
    flip_uv_v: bool
    _channels: dict[str, bpy.types.Node] = field(default_factory=dict)
    _uv_layers: dict[str, bpy.types.Node] = field(default_factory=dict)
    _mappings: dict[tuple[object, ...], bpy.types.NodeSocket] = field(
        default_factory=dict
    )
    _rows: Counter[float] = field(default_factory=Counter)

    # ------------------------------------------------------------------
    # Nodes

    def _node(
        self,
        node_type: str,
        name: str,
        column: float,
        label: str | None = None,
    ) -> bpy.types.Node:
        node = self.material.node_tree.nodes.new(node_type)
        node.name = name
        node.label = label or name.removeprefix("KZ2_")
        node.location = (column, 900.0 - 220.0 * self._rows[column])
        self._rows[column] += 1
        return node

    def _link(self, output, target) -> None:
        self.material.node_tree.links.new(output, target)

    def _set(self, target, value) -> None:
        """Connect a socket, or store a constant in the input."""

        if isinstance(value, bpy.types.NodeSocket):
            self._link(value, target)
        elif isinstance(target.default_value, float):
            target.default_value = value
        else:
            color = value if isinstance(value, tuple) else (value, value, value)
            alpha = (1.0,) if len(target.default_value) == 4 else ()
            target.default_value = (*color, *alpha)

    def _math(
        self,
        name: str,
        operation: str,
        *operands: ScalarValue,
        column: float = 0.0,
        label: str | None = None,
    ) -> bpy.types.NodeSocket:
        node = self._node("ShaderNodeMath", name, column, label)
        node.operation = operation
        for target, value in zip(node.inputs, operands):
            self._set(target, value)
        return node.outputs["Value"]

    def _vector_math(
        self,
        name: str,
        operation: str,
        *operands: ColorValue | ScalarValue,
        column: float = 0.0,
        label: str | None = None,
    ) -> bpy.types.NodeSocket:
        node = self._node("ShaderNodeVectorMath", name, column, label)
        node.operation = operation
        for target, value in zip(node.inputs, operands):
            self._set(target, value)
        return node.outputs["Vector"]

    # ------------------------------------------------------------------
    # Texture coordinates

    def connect_coordinates(self, analysis: ShaderAnalysis | None) -> None:
        """Give every sampler the UV layer and transform its shader uses."""

        default = SamplerCoordinates(0, True, ((1.0, 0.0), (0.0, -1.0)), (0.0, 1.0))
        if analysis is not None:
            color = next(
                (
                    mapping
                    for name in analysis.color_sources
                    if (mapping := analysis.coordinates_for(name)) is not None
                ),
                None,
            )
            default = color or default
        for sampler, node in self.textures.items():
            if sampler == LIGHTMAP_SAMPLER:
                continue
            measured = analysis and analysis.coordinates_for(sampler)
            coordinates = self._coordinates(measured or default)
            self._link(coordinates, node.inputs["Vector"])
            if not measured or measured.estimated:
                node["kz2_coordinates"] = "assumed"

    def _coordinates(self, mapping: SamplerCoordinates) -> bpy.types.NodeSocket:
        layer = uv_layer_name(mapping.uv_set, mapping.second_pair)
        source = self._uv_layer(layer)
        # The mesh stores (u, 1 - v) when V is flipped, so undo that first.
        sign = -1.0 if self.flip_uv_v else 1.0
        (a, b), (c, d) = mapping.matrix
        matrix = ((a, b * sign), (c, d * sign))
        offset = mapping.offset
        if self.flip_uv_v:
            offset = (offset[0] + b, offset[1] + d)
        if _is_identity(matrix, offset):
            return source
        key = (layer, matrix, offset)
        existing = self._mappings.get(key)
        if existing is not None:
            return existing
        node = self._node(
            "ShaderNodeMapping",
            "KZ2_TextureTransform",
            -1250.0,
            "Shader texture transform",
        )
        location, rotation, scale = _decompose(matrix, offset)
        node.inputs["Location"].default_value = (*location, 0.0)
        node.inputs["Rotation"].default_value = (0.0, 0.0, rotation)
        node.inputs["Scale"].default_value = (*scale, 1.0)
        self._link(source, node.inputs["Vector"])
        self._mappings[key] = node.outputs["Vector"]
        return node.outputs["Vector"]

    def _uv_layer(self, layer: str) -> bpy.types.NodeSocket:
        node = self._uv_layers.get(layer)
        if node is None:
            node = self._node("ShaderNodeUVMap", f"KZ2_{layer}", -1500.0, layer)
            node.uv_map = layer
            self._uv_layers[layer] = node
        return node.outputs["UV"]

    # ------------------------------------------------------------------
    # Products

    def _usable(self, factor: Factor) -> bool:
        if factor.source == VERTEX_COLOR:
            return True
        texture = self.textures.get(factor.source)
        return texture is not None and texture.image is not None

    def _texture_or_vertex_color(self, source: str) -> bpy.types.Node:
        if source != VERTEX_COLOR:
            return self.textures[source]
        node = self._channels.get("vertex color node")
        if node is None:
            node = self._node(
                "ShaderNodeVertexColor",
                "KZ2_VertexColor",
                -950.0,
                "Vertex color",
            )
            node.layer_name = KZ2_VERTEX_COLOR_ATTRIBUTE
            self._channels["vertex color node"] = node
        return node

    def channel(self, source: str, channel: str) -> bpy.types.NodeSocket:
        node = self._texture_or_vertex_color(source)
        if channel == "A":
            return node.outputs["Alpha"]
        separate = self._channels.get(source)
        if separate is None:
            separate = self._node(
                "ShaderNodeSeparateColor",
                f"KZ2_Channels_{source}",
                -600.0,
                f"{source} channels",
            )
            separate.mode = "RGB"
            self._link(node.outputs["Color"], separate.inputs["Color"])
            self._channels[source] = separate
        return separate.outputs[{"R": "Red", "G": "Green", "B": "Blue"}[channel]]

    def _factor(self, factor: Factor) -> bpy.types.NodeSocket:
        affine = factor.offset != 0.0 or factor.scale != 1.0
        name = f"KZ2_{factor.source}_{factor.channel}"
        if factor.channel == "RGB":
            value = self._texture_or_vertex_color(factor.source).outputs["Color"]
            if factor.exponent != 1:
                gamma = self._node(
                    "ShaderNodeGamma",
                    f"{name}_Power",
                    -400.0,
                    f"{factor.source} ^ {factor.exponent}",
                )
                gamma.inputs["Gamma"].default_value = factor.exponent
                self._link(value, gamma.inputs["Color"])
                value = gamma.outputs["Color"]
            if affine:
                value = self._vector_math(
                    f"{name}_Range",
                    "MULTIPLY_ADD",
                    value,
                    factor.scale,
                    factor.offset,
                    column=-200.0,
                    label=f"{factor.offset:g} + {factor.scale:g} * {factor.source}",
                )
            return value
        value = self.channel(factor.source, factor.channel)
        if factor.exponent < 0:
            # Dividing by an empty texel has to saturate, not fail.
            value = self._math(
                f"{name}_Floor",
                "MAXIMUM",
                value,
                1.0e-4,
                column=-500.0,
            )
        if factor.exponent != 1:
            value = self._math(
                f"{name}_Power",
                "POWER",
                value,
                float(factor.exponent),
                column=-400.0,
            )
        if affine:
            value = self._math(
                f"{name}_Range",
                "MULTIPLY_ADD",
                value,
                factor.scale,
                factor.offset,
                column=-200.0,
                label=f"{factor.offset:g} + {factor.scale:g} * {factor.source}",
            )
        return value

    def color(
        self,
        product: ColorProduct,
        name: str,
        *,
        limit: bool = False,
    ) -> ColorValue:
        """Multiply the factors of a colour; ``limit`` caps it at one."""

        value: ColorValue | None = None
        for factor in product.factors:
            if not self._usable(factor):
                continue
            term = self._factor(factor)
            value = (
                term
                if value is None
                else self._vector_math(f"{name}_Multiply", "MULTIPLY", value, term)
            )
        if value is None:
            if limit:
                return tuple(min(1.0, item) for item in product.tint)
            return product.tint
        if any(abs(item - 1.0) > 1.0e-3 for item in product.tint):
            value = self._vector_math(
                f"{name}_Tint",
                "MULTIPLY",
                value,
                product.tint,
                column=100.0,
                label="Shader tint",
            )
            if limit and max(product.tint) > 1.0:
                value = self._vector_math(
                    f"{name}_Limit",
                    "MINIMUM",
                    value,
                    _WHITE,
                    column=200.0,
                    label="G-buffer range",
                )
        return value

    def scalar(
        self,
        product: ScalarProduct,
        name: str,
        *,
        limit: bool = False,
    ) -> ScalarValue:
        """Multiply the factors of a value; ``limit`` keeps it in 0 to 1."""

        value: ScalarValue = product.scale
        terms = [
            self._factor(factor) for factor in product.factors if self._usable(factor)
        ]
        if terms:
            value = terms[0]
            for term in terms[1:]:
                value = self._math(f"{name}_Multiply", "MULTIPLY", value, term)
            if abs(product.scale - 1.0) > 1.0e-3:
                value = self._math(
                    f"{name}_Scale",
                    "MULTIPLY",
                    value,
                    product.scale,
                    column=100.0,
                )
        if product.complement:
            value = self._inverse(value)
        if limit and (product.complement or product.scale > 1.0):
            if isinstance(value, float):
                return min(1.0, max(0.0, value))
            value.node.use_clamp = True
        return value

    # ------------------------------------------------------------------
    # Surface terms

    def normal(self, normals: tuple[NormalMap, ...]) -> bpy.types.NodeSocket | None:
        """Add up the slopes of all maps and rebuild one tangent normal."""

        slope = None
        used = []
        for normal in normals:
            texture = self.textures.get(normal.sampler)
            if texture is None or texture.image is None:
                continue
            stored_z = len(normal.channels) == 3
            group = self._node(
                "ShaderNodeGroup",
                f"KZ2_NormalSlope_{normal.sampler}",
                -300.0,
                f"{normal.sampler} normal ({normal.channels})",
            )
            group.node_tree = _node_group(
                "KZ2_NormalSlopeStoredZ" if stored_z else "KZ2_NormalSlopeRebuiltZ"
            )
            for axis, channel in zip("XYZ", normal.channels):
                self._link(self.channel(normal.sampler, channel), group.inputs[axis])
            # Tangent-space Y follows the stored V, which the mesh may flip.
            invert_y = normal.invert_y != self.flip_uv_v
            group.inputs["X Strength"].default_value = (
                -normal.strength if normal.invert_x else normal.strength
            )
            group.inputs["Y Strength"].default_value = (
                -normal.strength if invert_y else normal.strength
            )
            if slope is not None:
                self._link(slope, group.inputs["Slope"])
            slope = group.outputs["Slope"]
            used.append(normal.sampler)
        if slope is None:
            return None
        encode = self._node("ShaderNodeGroup", "KZ2_NormalEncode", 0.0)
        encode.node_tree = _node_group("KZ2_NormalEncode")
        self._link(slope, encode.inputs["Slope"])
        normal_map = self._node(
            "ShaderNodeNormalMap",
            "KZ2_NormalMap",
            200.0,
            "Tangent-space normal",
        )
        normal_map.space = "TANGENT"
        normal_map.uv_map = DIFFUSE_UV_LAYER
        self._link(encode.outputs["Color"], normal_map.inputs["Color"])
        self.material["kz2_normal_samplers"] = ", ".join(used)
        return normal_map.outputs["Normal"]

    def _specular(
        self,
        principled: bpy.types.Node,
        intensity: ScalarProduct | None,
        gloss: ScalarProduct | None,
    ) -> None:
        if intensity is None or gloss is None:
            return
        strength = self.scalar(intensity, "KZ2_SpecularIntensity")
        width = self.scalar(gloss, "KZ2_SpecularGloss")
        if isinstance(strength, float) and isinstance(width, float):
            roughness, level = principled_specular(strength, width)
        else:
            group = self._node(
                "ShaderNodeGroup",
                "KZ2_GBufferSpecular",
                200.0,
                "G-buffer specular to Principled",
            )
            group.node_tree = _node_group("KZ2_GBufferSpecular")
            self._set(group.inputs["Intensity"], strength)
            self._set(group.inputs["Gloss"], width)
            roughness = group.outputs["Roughness"]
            level = group.outputs["Specular IOR Level"]
        self._set(principled.inputs["Roughness"], roughness)
        self._set(principled.inputs["Specular IOR Level"], level)

    def _cutout(
        self,
        analysis: ShaderAnalysis,
        opacity: ScalarValue,
    ) -> ScalarValue:
        cutout = analysis.cutout
        if cutout is None or not all(map(self._usable, cutout.mask.factors)):
            return opacity
        visible = self._math(
            "KZ2_Cutout",
            "LESS_THAN" if cutout.keep_below else "GREATER_THAN",
            self.scalar(cutout.mask, "KZ2_CutoutMask"),
            cutout.threshold,
            column=300.0,
            label="Shader pixel discard",
        )
        self.material["kz2_cutout_threshold"] = cutout.threshold
        if opacity == 1.0:
            return visible
        return self._math("KZ2_VisibleOpacity", "MULTIPLY", visible, opacity)

    # ------------------------------------------------------------------
    # Surface

    def build(
        self,
        analysis: ShaderAnalysis | None,
        state: RenderState,
        fallback_color: str | None,
        lightmap: Callable[[], bpy.types.NodeSocket | None],
        composition: tuple[bpy.types.NodeSocket, bpy.types.NodeSocket] | None = None,
    ) -> None:
        """Create the complete surface.

        ``fallback_color`` names the sampler to show when the colour could not
        be measured. ``lightmap`` creates the decoded indirect light.
        ``composition`` replaces the measurement with a finished unlit colour
        and opacity.
        """

        principled = self._node("ShaderNodeBsdfPrincipled", "KZ2_Surface", 500.0)
        principled.location = (500.0, 300.0)
        output = self._node("ShaderNodeOutputMaterial", "KZ2_Output", 1100.0)
        output.location = (1100.0, 300.0)

        base, emission = self._colors(analysis, state, fallback_color)
        opacity: ScalarValue = 1.0
        if composition is not None:
            base, emission = _BLACK, composition[0]
            opacity = composition[1]
        elif analysis is not None and analysis.opacity is not None:
            opacity = self.scalar(analysis.opacity, "KZ2_Opacity", limit=True)
        blend = state.blend_mode
        if blend == BlendMode.WRITE:
            # The alpha output of an opaque pass is not transparency.
            opacity = 1.0
        elif (
            analysis is not None
            and composition is None
            and blend not in _OPACITY_FREE
            and (analysis.opacity is None or analysis.opacity_estimated)
        ):
            self.material["kz2_preview_status"] = "approximate"
        if analysis is not None:
            opacity = self._cutout(analysis, opacity)

        self._set(principled.inputs["Base Color"], base)
        unlit = base == _BLACK
        if unlit:
            principled.inputs["Specular IOR Level"].default_value = 0.0
            principled.inputs["Roughness"].default_value = 1.0
        elif analysis is not None:
            self._specular(
                principled,
                analysis.specular_intensity,
                analysis.specular_gloss,
            )
        normal = self.normal(analysis.normals) if analysis is not None else None
        if normal is not None:
            self._link(normal, principled.inputs["Normal"])
        if emission != _BLACK:
            self._set(principled.inputs["Emission Color"], emission)
            principled.inputs["Emission Strength"].default_value = 1.0

        surface = principled.outputs["BSDF"]
        indirect = lightmap()
        if indirect is not None and not unlit:
            surface = self._add_indirect_light(surface, base, indirect)
        surface = self._blend(blend, principled, surface, emission, opacity)
        self._link(surface, output.inputs["Surface"])

        self.material.use_backface_culling = state.cull_mode == CullMode.CLOCKWISE
        self.material.surface_render_method = (
            "DITHERED" if blend == BlendMode.WRITE else "BLENDED"
        )

    def _colors(
        self,
        analysis: ShaderAnalysis | None,
        state: RenderState,
        fallback_color: str | None,
    ) -> tuple[ColorValue, ColorValue]:
        """Return albedo and emitted colour, and record how they were found."""

        material = self.material
        if analysis is None:
            material["kz2_preview_status"] = "assumed"
            return self._fallback(fallback_color), _BLACK

        base_product = analysis.base_color
        emitted = analysis.emission
        status = "measured"
        base: ColorValue
        if base_product is None:
            status = "approximate"
            base = self._fallback(
                next(iter(analysis.color_sources), None) or fallback_color
            )
        elif max(base_product.tint) <= _VISIBLE:
            base = _BLACK
        else:
            base = self.color(base_product, "KZ2_BaseColor", limit=True)

        emission: ColorValue = _BLACK
        if analysis.emission_estimated:
            status = "approximate"
        if emitted is None:
            if base == _BLACK:
                status = "approximate"
                emission = self._fallback(
                    next(iter(analysis.color_sources), None) or fallback_color
                )
        elif max(emitted.tint) > _VISIBLE and not _is_ambient(
            emitted,
            base_product,
        ):
            emission = self.color(emitted, "KZ2_Emission")

        sources = [
            factor.source
            for product in (base_product, emitted)
            if product is not None
            for factor in product.factors
        ]
        material["kz2_color_samplers"] = ", ".join(
            dict.fromkeys(sources or analysis.color_sources)
        )
        material["kz2_preview_status"] = status
        material["kz2_unlit"] = base == _BLACK
        return base, emission

    def _fallback(self, sampler: str | None) -> ColorValue:
        texture = self.textures.get(sampler) if sampler else None
        if texture is None or texture.image is None:
            return (0.8, 0.8, 0.8)
        return texture.outputs["Color"]

    def _add_indirect_light(self, surface, base, indirect):
        color = self._vector_math(
            "KZ2_IndirectColor",
            "MULTIPLY",
            base,
            indirect,
            column=300.0,
            label="Albedo * baked indirect light",
        )
        emission = self._node("ShaderNodeEmission", "KZ2_IndirectEmission", 500.0)
        self._link(color, emission.inputs["Color"])
        return self._add(surface, emission.outputs["Emission"])

    def _add(self, first, second):
        node = self._node("ShaderNodeAddShader", "KZ2_AddShader", 900.0)
        self._link(first, node.inputs[0])
        self._link(second, node.inputs[1])
        return node.outputs["Shader"]

    def _transparent(self, color: ColorValue | ScalarValue):
        node = self._node("ShaderNodeBsdfTransparent", "KZ2_Background", 700.0)
        self._set(node.inputs["Color"], color)
        return node.outputs["BSDF"]

    def _blend(
        self,
        blend: BlendMode,
        principled: bpy.types.Node,
        surface: bpy.types.NodeSocket,
        color: ColorValue,
        opacity: ScalarValue,
    ) -> bpy.types.NodeSocket:
        """Express the render state's blend equation with Blender shaders."""

        if blend in _FILTERS or blend in _SUBTRACTIVE:
            if blend in (BlendMode.ALPHA_MULTIPLY, BlendMode.ALPHA_MULTIPLY_2X):
                color = self._mix(_WHITE, color, opacity)
            if blend in _SUBTRACTIVE:
                if blend == BlendMode.ALPHA_SUBTRACT:
                    color = self._vector_math(
                        "KZ2_SubtractOpacity", "MULTIPLY", color, opacity
                    )
                color = self._vector_math(
                    "KZ2_Subtract", "SUBTRACT", _WHITE, color, column=500.0
                )
            elif _FILTERS[blend] != 1.0:
                color = self._vector_math(
                    "KZ2_Double", "MULTIPLY", color, _FILTERS[blend], column=500.0
                )
            return self._transparent(color)
        if blend in _ADDITIVE:
            if blend == BlendMode.ALPHA_ADD:
                self._set(principled.inputs["Emission Strength"], opacity)
            return self._add(surface, self._transparent(_WHITE))
        if blend == BlendMode.INVERSE_ALPHA_MULTIPLY:
            return self._transparent(self._inverse(opacity))
        if blend == BlendMode.PREMULTIPLIED_ALPHA_BLEND:
            return self._add(surface, self._transparent(self._inverse(opacity)))
        if opacity != 1.0:
            self._set(principled.inputs["Alpha"], opacity)
        return surface

    def _inverse(self, value: ScalarValue) -> ScalarValue:
        if isinstance(value, float):
            return 1.0 - value
        return self._math(
            "KZ2_InverseOpacity",
            "SUBTRACT",
            1.0,
            value,
            column=500.0,
        )

    def _mix(self, first: ColorValue, second: ColorValue, factor: ScalarValue):
        # first + factor * (second - first)
        difference = self._vector_math("KZ2_MixRange", "SUBTRACT", second, first)
        return self._vector_math(
            "KZ2_Mix",
            "MULTIPLY_ADD",
            difference,
            factor,
            first,
            column=300.0,
        )


def _is_ambient(emission: ColorProduct, base: ColorProduct | None) -> bool:
    if base is None or emission.factors != base.factors:
        return False
    return max(emission.tint) <= _AMBIENT_SHARE * max(base.tint)


def _is_identity(matrix, offset) -> bool:
    (a, b), (c, d) = matrix
    return (
        max(abs(a - 1.0), abs(b), abs(c), abs(d - 1.0)) < 2.0e-3
        and max(abs(offset[0]), abs(offset[1])) < 2.0e-3
    )


def _decompose(matrix, offset):
    """Split a 2D affine map into the Mapping node's scale, rotation, offset.

    The node scales before it rotates. Retail transforms rotate a uniformly
    scaled UV, which this represents exactly.
    """

    (a, b), (c, d) = matrix
    scale_x = math.hypot(a, c)
    if scale_x < 1.0e-9:
        return offset, 0.0, (a, d)
    if a < 0.0 and abs(c) < 1.0e-9:
        return offset, 0.0, (a, d)
    rotation = math.atan2(c, a)
    return offset, rotation, (scale_x, (a * d - b * c) / scale_x)


# ----------------------------------------------------------------------
# Shared node groups

_GROUP_VERSION = 1


class _GroupBuilder:
    def __init__(self, name: str) -> None:
        self.tree = bpy.data.node_groups.new(name, "ShaderNodeTree")
        self.tree["kz2_group_type"] = name
        self.tree["kz2_group_version"] = _GROUP_VERSION
        self.input = None
        self.output = None
        self.column = 0

    def sockets(
        self,
        inputs: tuple[tuple[str, str, float | None], ...],
        outputs: tuple[tuple[str, str], ...],
    ) -> None:
        for name, kind, default in inputs:
            socket = self.tree.interface.new_socket(
                name=name,
                in_out="INPUT",
                socket_type=kind,
            )
            if default is not None:
                socket.default_value = default
        for name, kind in outputs:
            self.tree.interface.new_socket(
                name=name,
                in_out="OUTPUT",
                socket_type=kind,
            )
        self.input = self.tree.nodes.new("NodeGroupInput")
        self.output = self.tree.nodes.new("NodeGroupOutput")
        self.output.is_active_output = True

    def _place(self, node_type: str, operation: str, operands, clamp=False):
        node = self.tree.nodes.new(node_type)
        node.operation = operation
        self.column += 1
        node.location = (200.0 * self.column, -120.0 * (self.column % 3))
        self.output.location = (200.0 * (self.column + 1), 0.0)
        if clamp:
            node.use_clamp = True
        for target, value in zip(node.inputs, operands):
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, target)
            else:
                target.default_value = value
        return node

    def math(self, operation: str, *operands, clamp: bool = False):
        return self._place(
            "ShaderNodeMath",
            operation,
            operands,
            clamp,
        ).outputs["Value"]

    def vector(self, operation: str, *operands):
        return self._place("ShaderNodeVectorMath", operation, operands).outputs[
            "Vector"
        ]

    def combine(self, x, y, z=0.0):
        node = self.tree.nodes.new("ShaderNodeCombineXYZ")
        self.column += 1
        node.location = (200.0 * self.column, 0.0)
        for target, value in zip(node.inputs, (x, y, z)):
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, target)
            else:
                target.default_value = value
        return node.outputs["Vector"]

    def finish(self, **outputs) -> bpy.types.NodeTree:
        for name, value in outputs.items():
            self.tree.links.new(value, self.output.inputs[name.replace("_", " ")])
        return self.tree


def _node_group(name: str) -> bpy.types.NodeTree:
    for tree in bpy.data.node_groups:
        if (
            tree.get("kz2_group_type") == name
            and tree.get("kz2_group_version") == _GROUP_VERSION
        ):
            return tree
    return _GROUPS[name](_GroupBuilder(name))


def _normal_slope_group(builder: _GroupBuilder, stored_z: bool) -> bpy.types.NodeTree:
    scalar = "NodeSocketFloat"
    builder.sockets(
        (
            ("X", scalar, 0.5),
            ("Y", scalar, 0.5),
            *((("Z", scalar, 1.0),) if stored_z else ()),
            ("X Strength", scalar, 1.0),
            ("Y Strength", scalar, 1.0),
            ("Slope", "NodeSocketVector", None),
        ),
        (("Slope", "NodeSocketVector"),),
    )
    source = builder.input.outputs
    x = builder.math("MULTIPLY_ADD", source["X"], 2.0, -1.0)
    y = builder.math("MULTIPLY_ADD", source["Y"], 2.0, -1.0)
    if stored_z:
        z = builder.math("MULTIPLY_ADD", source["Z"], 2.0, -1.0)
        z = builder.math("MAXIMUM", z, 0.02)
    else:
        squared = builder.math("MULTIPLY", x, x)
        squared = builder.math("MULTIPLY_ADD", y, y, squared)
        z = builder.math("SUBTRACT", 1.0, squared)
        z = builder.math("SQRT", builder.math("MAXIMUM", z, 4.0e-4))
    x = builder.math("DIVIDE", builder.math("MULTIPLY", x, source["X Strength"]), z)
    y = builder.math("DIVIDE", builder.math("MULTIPLY", y, source["Y Strength"]), z)
    slope = builder.vector("ADD", builder.combine(x, y), source["Slope"])
    return builder.finish(Slope=slope)


def _normal_encode_group(builder: _GroupBuilder) -> bpy.types.NodeTree:
    builder.sockets(
        (("Slope", "NodeSocketVector", None),),
        (("Color", "NodeSocketColor"),),
    )
    normal = builder.vector("ADD", builder.input.outputs["Slope"], (0.0, 0.0, 1.0))
    normal = builder.vector("NORMALIZE", normal)
    color = builder.vector("MULTIPLY_ADD", normal, (0.5,) * 3, (0.5,) * 3)
    return builder.finish(Color=color)


def _specular_group(builder: _GroupBuilder) -> bpy.types.NodeTree:
    """Node version of :func:`principled_specular`."""

    scalar = "NodeSocketFloat"
    builder.sockets(
        (("Intensity", scalar, 0.0), ("Gloss", scalar, 0.0)),
        (("Roughness", scalar), ("Specular IOR Level", scalar)),
    )
    source = builder.input.outputs
    gloss = builder.math("ADD", source["Gloss"], 0.0, clamp=True)
    intensity = builder.math("ADD", source["Intensity"], 0.0, clamp=True)
    power = builder.math(
        "POWER",
        2.0,
        builder.math("MULTIPLY", gloss, SPECULAR_POWER_EXPONENT),
    )
    denominator = builder.math("MULTIPLY_ADD", power, 4.0, 2.0)
    roughness = builder.math(
        "POWER",
        builder.math("DIVIDE", 2.0, denominator),
        0.25,
    )
    level = builder.math(
        "DIVIDE",
        builder.math("MULTIPLY", intensity, 100.0),
        denominator,
        clamp=True,
    )
    return builder.finish(Roughness=roughness, Specular_IOR_Level=level)


_GROUPS: dict[str, Callable[[_GroupBuilder], bpy.types.NodeTree]] = {
    "KZ2_NormalSlopeStoredZ": lambda builder: _normal_slope_group(builder, True),
    "KZ2_NormalSlopeRebuiltZ": lambda builder: _normal_slope_group(builder, False),
    "KZ2_NormalEncode": _normal_encode_group,
    "KZ2_GBufferSpecular": _specular_group,
}
