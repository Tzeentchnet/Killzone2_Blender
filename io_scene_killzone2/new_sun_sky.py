"""The eight-layer sky dome of the New Sun level.

Its shader blends layers with thresholds and dependent texture reads, which no
product of factors can express, so the graph is written out by hand from the
decompiled program.
"""

from __future__ import annotations

from collections.abc import Mapping

import bpy

SKY_SAMPLERS = tuple(f"inSampler{index}" for index in range(8))


def build_new_sun_sky(
    node_tree: bpy.types.NodeTree,
    texture_nodes: Mapping[str, bpy.types.ShaderNodeTexImage],
    vertex_color_layer: str,
) -> tuple[bpy.types.NodeSocket, bpy.types.NodeSocket]:
    """Create the sky's colour and opacity from its eight samplers."""

    nodes = node_tree.nodes

    def math_node(
        name,
        label,
        operation,
        left,
        right,
        location,
        *,
        clamp=False,
    ):
        node = nodes.new("ShaderNodeMath")
        node.name = name
        node.label = label
        node.operation = operation
        node.use_clamp = clamp
        node.location = location
        for socket, value in zip(node.inputs[:2], (left, right)):
            if isinstance(value, (int, float)):
                socket.default_value = value
            else:
                node_tree.links.new(value, socket)
        return node.outputs[0]

    def vector_node(name, label, operation, left, right, location):
        node = nodes.new("ShaderNodeVectorMath")
        node.name = name
        node.label = label
        node.operation = operation
        node.location = location
        for socket, value in zip(node.inputs[:2], (left, right)):
            if isinstance(value, tuple):
                socket.default_value = value
            else:
                node_tree.links.new(value, socket)
        return node.outputs["Vector"]

    def combine_node(name, label, values, location):
        node = nodes.new("ShaderNodeCombineXYZ")
        node.name = name
        node.label = label
        node.location = location
        for socket, value in zip(node.inputs, values):
            if isinstance(value, (int, float)):
                socket.default_value = value
            else:
                node_tree.links.new(value, socket)
        return node.outputs["Vector"]

    def separate_color(name, label, color, location):
        node = nodes.new("ShaderNodeSeparateColor")
        node.name = name
        node.label = label
        node.mode = "RGB"
        node.location = location
        node_tree.links.new(color, node.inputs["Color"])
        return node

    def mapping_node(name, label, texture, scale, offset, location):
        node = nodes.new("ShaderNodeMapping")
        node.name = name
        node.label = label
        node.location = location
        node.inputs["Scale"].default_value = (*scale, 1.0)
        node.inputs["Location"].default_value = (*offset, 0.0)
        node_tree.links.new(uv.outputs["UV"], node.inputs["Vector"])
        node_tree.links.new(
            node.outputs["Vector"],
            texture.inputs["Vector"],
        )

    uv = nodes.new("ShaderNodeUVMap")
    uv.name = "KZ2_NewSunSkyUV"
    uv.label = "New Sun source UV0"
    uv.uv_map = "UV0"
    uv.location = (-1450.0, 0.0)
    uv_channels = nodes.new("ShaderNodeSeparateXYZ")
    uv_channels.name = "KZ2_NewSunSkyUVChannels"
    uv_channels.location = (-1250.0, -760.0)
    node_tree.links.new(uv.outputs["UV"], uv_channels.inputs["Vector"])

    sampler1 = texture_nodes["inSampler1"]
    sampler1_secondary = nodes.new("ShaderNodeTexImage")
    sampler1_secondary.name = "KZ2_NewSunSampler1Secondary"
    sampler1_secondary.label = "inSampler1 (secondary coordinate)"
    sampler1_secondary.location = (-650.0, -1880.0)
    sampler1_secondary.image = sampler1.image
    sampler1_secondary.interpolation = sampler1.interpolation
    sampler1_secondary.extension = sampler1.extension
    sampler1_secondary.projection = sampler1.projection
    sampler1_secondary["kz2_sampler"] = "inSampler1"
    sampler1_secondary["kz2_secondary_sample"] = True
    for key in (
        "kz2_mip_bias",
        "kz2_mip_bias_bits",
        "kz2_sampler_state",
    ):
        if key in sampler1:
            sampler1_secondary[key] = sampler1[key]

    mapping_node(
        "KZ2_NewSunSampler1PrimaryUV",
        "TC3.zw",
        sampler1,
        (-0.35, 0.525),
        (-0.35, 0.475),
        (-1050.0, sampler1.location.y),
    )
    mapping_node(
        "KZ2_NewSunSampler1SecondaryUV",
        "TC3.xy",
        sampler1_secondary,
        (0.35, 0.0),
        (-0.35, 1.0),
        (-1050.0, sampler1_secondary.location.y),
    )
    mapping_node(
        "KZ2_NewSunSampler2UV",
        "TC5.zw",
        texture_nodes["inSampler2"],
        (-0.35, -0.35),
        (-0.35, 1.35),
        (-1050.0, texture_nodes["inSampler2"].location.y),
    )
    mapping_node(
        "KZ2_NewSunSampler3UV",
        "TC4.zw",
        texture_nodes["inSampler3"],
        (1.05, -1.05),
        (-0.35, 2.575),
        (-1050.0, texture_nodes["inSampler3"].location.y),
    )
    mapping_node(
        "KZ2_NewSunSampler4UV",
        "TC4.xy",
        texture_nodes["inSampler4"],
        (-2.8, -3.15),
        (-0.35, 4.15),
        (-1050.0, texture_nodes["inSampler4"].location.y),
    )
    mapping_node(
        "KZ2_NewSunSampler7UV",
        "TC5.xy",
        texture_nodes["inSampler7"],
        (-1.05, 0.7),
        (-0.35, 0.3),
        (-1050.0, texture_nodes["inSampler7"].location.y),
    )

    sampler0_coordinates = combine_node(
        "KZ2_NewSunSampler0UV",
        "TC2.xy default",
        (-0.35, 1.175, 0.0),
        (-1050.0, texture_nodes["inSampler0"].location.y),
    )
    node_tree.links.new(
        sampler0_coordinates,
        texture_nodes["inSampler0"].inputs["Vector"],
    )

    sampler1_primary_channels = separate_color(
        "KZ2_NewSunSampler1PrimaryChannels",
        "Primary cloud-coordinate mask",
        sampler1.outputs["Color"],
        (-420.0, -1050.0),
    )
    sampler1_secondary_channels = separate_color(
        "KZ2_NewSunSampler1SecondaryChannels",
        "Secondary opacity mask",
        sampler1_secondary.outputs["Color"],
        (-420.0, -1840.0),
    )
    sampler2_channels = separate_color(
        "KZ2_NewSunSampler2Channels",
        "Primary sky channels",
        texture_nodes["inSampler2"].outputs["Color"],
        (-420.0, 260.0),
    )
    sampler5_channels = separate_color(
        "KZ2_NewSunSampler5Channels",
        "Sky blend factor",
        texture_nodes["inSampler5"].outputs["Color"],
        (-420.0, -720.0),
    )
    sampler7_channels = separate_color(
        "KZ2_NewSunSampler7Channels",
        "Primary sky modulation",
        texture_nodes["inSampler7"].outputs["Color"],
        (-420.0, -1380.0),
    )
    sampler0_channels = separate_color(
        "KZ2_NewSunSampler0Channels",
        "Animated opacity threshold",
        texture_nodes["inSampler0"].outputs["Color"],
        (-420.0, -2160.0),
    )

    sampler5_y = math_node(
        "KZ2_NewSunSampler5V",
        "1.02 - UV.y",
        "SUBTRACT",
        1.02,
        uv_channels.outputs["Y"],
        (-1050.0, -720.0),
    )
    sampler5_coordinates = combine_node(
        "KZ2_NewSunSampler5UV",
        "Fragment-derived sampler5 coordinates",
        (
            sampler1_primary_channels.outputs["Red"],
            sampler5_y,
            0.0,
        ),
        (-850.0, -720.0),
    )
    node_tree.links.new(
        sampler5_coordinates,
        texture_nodes["inSampler5"].inputs["Vector"],
    )

    sampler6_x_offset = math_node(
        "KZ2_NewSunSampler6XOffset",
        "Sampler2.R * 0.1",
        "MULTIPLY",
        sampler2_channels.outputs["Red"],
        0.1,
        (-1050.0, -1120.0),
    )
    sampler6_x = math_node(
        "KZ2_NewSunSampler6U",
        "UV.x + cloud offset",
        "ADD",
        uv_channels.outputs["X"],
        sampler6_x_offset,
        (-850.0, -1120.0),
    )
    sampler6_y_scaled = math_node(
        "KZ2_NewSunSampler6VScale",
        "UV.y * -4",
        "MULTIPLY",
        uv_channels.outputs["Y"],
        -4.0,
        (-1050.0, -1240.0),
    )
    sampler6_y = math_node(
        "KZ2_NewSunSampler6V",
        "4.008 - 4 * UV.y",
        "ADD",
        sampler6_y_scaled,
        4.008,
        (-850.0, -1240.0),
    )
    sampler6_coordinates = combine_node(
        "KZ2_NewSunSampler6UV",
        "Fragment-derived sampler6 coordinates",
        (sampler6_x, sampler6_y, 0.0),
        (-650.0, -1200.0),
    )
    node_tree.links.new(
        sampler6_coordinates,
        texture_nodes["inSampler6"].inputs["Vector"],
    )

    vertex_color = nodes.new("ShaderNodeVertexColor")
    vertex_color.name = "KZ2_VertexColor"
    vertex_color.label = "Vertex color"
    vertex_color.layer_name = vertex_color_layer
    vertex_color.location = (-420.0, 860.0)
    vertex_squared = vector_node(
        "KZ2_NewSunVertexColorSquared",
        "Source vertex RGB squared",
        "MULTIPLY",
        vertex_color.outputs["Color"],
        vertex_color.outputs["Color"],
        (-360.0, 820.0),
    )
    vertex_channels = nodes.new("ShaderNodeSeparateXYZ")
    vertex_channels.name = "KZ2_NewSunVertexChannels"
    vertex_channels.location = (-140.0, 820.0)
    node_tree.links.new(
        vertex_squared,
        vertex_channels.inputs["Vector"],
    )

    sampler7_green_scale = math_node(
        "KZ2_NewSunSampler7GreenScale",
        "Sampler7.R * 0.563833",
        "MULTIPLY",
        sampler7_channels.outputs["Red"],
        0.563833,
        (-140.0, 640.0),
    )
    sampler7_green = math_node(
        "KZ2_NewSunSampler7Green",
        "1 - green modulation",
        "SUBTRACT",
        1.0,
        sampler7_green_scale,
        (40.0, 640.0),
    )
    sampler7_blue = math_node(
        "KZ2_NewSunSampler7Blue",
        "1 - blue modulation",
        "SUBTRACT",
        1.0,
        sampler7_channels.outputs["Red"],
        (40.0, 560.0),
    )
    primary_tint = combine_node(
        "KZ2_NewSunPrimaryTint",
        "Primary sky tint",
        (1.0, sampler7_green, sampler7_blue),
        (220.0, 620.0),
    )
    primary_tinted = vector_node(
        "KZ2_NewSunPrimaryTinted",
        "Sampler2 * primary tint",
        "MULTIPLY",
        texture_nodes["inSampler2"].outputs["Color"],
        primary_tint,
        (420.0, 620.0),
    )
    primary_weight = math_node(
        "KZ2_NewSunPrimaryWeight",
        "1 - squared vertex green",
        "SUBTRACT",
        1.0,
        vertex_channels.outputs["Y"],
        (220.0, 500.0),
    )
    primary_weight_vector = combine_node(
        "KZ2_NewSunPrimaryWeightVector",
        "Primary sky weight",
        (primary_weight, primary_weight, primary_weight),
        (420.0, 500.0),
    )
    primary_color = vector_node(
        "KZ2_NewSunPrimaryColor",
        "Weighted primary sky",
        "MULTIPLY",
        primary_tinted,
        primary_weight_vector,
        (620.0, 600.0),
    )

    secondary_product = vector_node(
        "KZ2_NewSunSecondaryProduct",
        "Sampler3 * sampler4",
        "MULTIPLY",
        texture_nodes["inSampler3"].outputs["Color"],
        texture_nodes["inSampler4"].outputs["Color"],
        (220.0, 300.0),
    )
    secondary_color = vector_node(
        "KZ2_NewSunSecondaryColor",
        "Secondary sky + source bias",
        "ADD",
        secondary_product,
        (0.3, 0.2378, 0.0),
        (420.0, 300.0),
    )

    sampler5_scale = math_node(
        "KZ2_NewSunSampler5Scale",
        "Sampler5.R * 20",
        "MULTIPLY",
        sampler5_channels.outputs["Red"],
        20.0,
        (40.0, 160.0),
    )
    sampler1_scale = math_node(
        "KZ2_NewSunSampler1Scale",
        "Sampler1.R * 0.04",
        "MULTIPLY",
        sampler1_primary_channels.outputs["Red"],
        0.04,
        (40.0, 80.0),
    )
    blend_sum = math_node(
        "KZ2_NewSunBlendSum",
        "Sky blend response",
        "ADD",
        sampler5_scale,
        sampler1_scale,
        (220.0, 120.0),
    )
    blend_factor = math_node(
        "KZ2_NewSunBlendFactor",
        "Vertex alpha * sky blend response",
        "MULTIPLY",
        vertex_color.outputs["Alpha"],
        blend_sum,
        (420.0, 120.0),
    )
    inverse_blend = math_node(
        "KZ2_NewSunInverseBlend",
        "1 - sky blend factor",
        "SUBTRACT",
        1.0,
        blend_factor,
        (600.0, 80.0),
    )
    blend_vector = combine_node(
        "KZ2_NewSunBlendVector",
        "Sky blend factor",
        (blend_factor, blend_factor, blend_factor),
        (620.0, 180.0),
    )
    inverse_blend_vector = combine_node(
        "KZ2_NewSunInverseBlendVector",
        "Inverse sky blend factor",
        (inverse_blend, inverse_blend, inverse_blend),
        (780.0, 80.0),
    )
    primary_blend = vector_node(
        "KZ2_NewSunPrimaryBlend",
        "Primary * (1 - factor)",
        "MULTIPLY",
        primary_color,
        inverse_blend_vector,
        (820.0, 520.0),
    )
    secondary_blend = vector_node(
        "KZ2_NewSunSecondaryBlend",
        "Secondary * factor",
        "MULTIPLY",
        secondary_color,
        blend_vector,
        (820.0, 300.0),
    )
    layered_color = vector_node(
        "KZ2_NewSunLayeredColor",
        "Primary + secondary sky",
        "ADD",
        primary_blend,
        secondary_blend,
        (1020.0, 420.0),
    )

    inverse_red = math_node(
        "KZ2_NewSunInverseVertexRed",
        "1 - squared vertex red",
        "SUBTRACT",
        1.0,
        vertex_channels.outputs["X"],
        (600.0, -100.0),
    )
    inverse_red_vector = combine_node(
        "KZ2_NewSunInverseVertexRedVector",
        "Inverse squared vertex red",
        (inverse_red, inverse_red, inverse_red),
        (780.0, -100.0),
    )
    modulated_color = vector_node(
        "KZ2_NewSunModulatedColor",
        "Sampler6 * inverse vertex red",
        "MULTIPLY",
        texture_nodes["inSampler6"].outputs["Color"],
        inverse_red_vector,
        (980.0, -60.0),
    )
    vertex_red_vector = combine_node(
        "KZ2_NewSunVertexRedVector",
        "Squared vertex red",
        (
            vertex_channels.outputs["X"],
            vertex_channels.outputs["X"],
            vertex_channels.outputs["X"],
        ),
        (980.0, -180.0),
    )
    final_modulation = vector_node(
        "KZ2_NewSunFinalModulation",
        "Vertex red + sampler6 modulation",
        "ADD",
        modulated_color,
        vertex_red_vector,
        (1180.0, -80.0),
    )
    final_color = vector_node(
        "KZ2_NewSunSkyFinalColor",
        "Layered sky * final modulation",
        "MULTIPLY",
        layered_color,
        final_modulation,
        (1260.0, 300.0),
    )

    opacity_mask_scale = math_node(
        "KZ2_NewSunOpacityMaskScale",
        "Sampler1.B * 14.2857",
        "MULTIPLY",
        sampler1_secondary_channels.outputs["Blue"],
        14.2857,
        (600.0, -360.0),
    )
    opacity_mask = math_node(
        "KZ2_NewSunOpacityMask",
        "Scaled sampler1 mask * squared vertex blue",
        "MULTIPLY",
        opacity_mask_scale,
        vertex_channels.outputs["Z"],
        (780.0, -360.0),
        clamp=True,
    )
    opacity_vertex_blue = math_node(
        "KZ2_NewSunOpacityVertexBlue",
        "Squared vertex blue * 1.02857",
        "MULTIPLY",
        vertex_channels.outputs["Z"],
        1.02857,
        (600.0, -460.0),
    )
    opacity_threshold = math_node(
        "KZ2_NewSunOpacityThreshold",
        "Sampler0.R + vertex threshold",
        "ADD",
        sampler0_channels.outputs["Red"],
        opacity_vertex_blue,
        (780.0, -460.0),
    )
    inverse_opacity_mask = math_node(
        "KZ2_NewSunInverseOpacityMask",
        "1 - opacity mask",
        "SUBTRACT",
        1.0,
        opacity_mask,
        (960.0, -420.0),
    )
    threshold_term = math_node(
        "KZ2_NewSunOpacityThresholdTerm",
        "Threshold * inverse mask",
        "MULTIPLY",
        opacity_threshold,
        inverse_opacity_mask,
        (1140.0, -460.0),
    )
    mask_term = math_node(
        "KZ2_NewSunOpacityMaskTerm",
        "Opacity mask * 4.32",
        "MULTIPLY",
        opacity_mask,
        4.32,
        (1140.0, -360.0),
    )
    opacity_sum = math_node(
        "KZ2_NewSunOpacitySum",
        "Source opacity response",
        "ADD",
        threshold_term,
        mask_term,
        (1320.0, -420.0),
    )
    opacity = math_node(
        "KZ2_NewSunSkyAlpha",
        "1 - source opacity response",
        "SUBTRACT",
        1.0,
        opacity_sum,
        (1500.0, -420.0),
        clamp=True,
    )

    return final_color, opacity
