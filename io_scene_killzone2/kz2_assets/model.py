"""Blender-independent intermediate representations for decoded KZ2 assets."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import TypeAlias

from .core import CoreReference


class VertexSemantic(IntEnum):
    POSITION = 0
    POSITION4 = 1
    WEIGHTS = 2
    TANGENT_QUATERNION = 3
    TANGENT = 4
    BINORMAL = 5
    NORMAL = 6
    COLOR = 7
    UV0 = 8
    UV1 = 9
    UV2 = 10
    UV3 = 11
    UV4 = 12
    UV5 = 13
    UV6 = 14
    MOTION_VECTOR = 15
    VECTOR4_BYTE0 = 16


class VertexStorage(IntEnum):
    UNDEFINED = 0
    SIGNED_SHORT_NORMALIZED = 1
    FLOAT = 2
    HALF_FLOAT = 3
    UNSIGNED_BYTE_NORMALIZED = 4
    SIGNED_SHORT = 5
    X11Y11Z10_NORMALIZED = 6
    UNSIGNED_BYTE = 7


class TextureType(IntEnum):
    TEXTURE_2D = 0
    CUBEMAP = 2


class TextureFormat(IntEnum):
    RGBA_8888 = 5
    RGBA_8888_REV = 6
    S3TC1 = 19
    S3TC3 = 20
    S3TC5 = 21
    RGBA_FLOAT_16 = 31


class TextureColorSpace(IntEnum):
    LINEAR = 0
    SRGB = 1


class CullMode(IntEnum):
    OFF = 0
    CLOCKWISE = 1
    COUNTER_CLOCKWISE = 2


class BlendMode(IntEnum):
    WRITE = 0
    MULTIPLY = 1
    MULTIPLY_2X = 2
    ADD = 3
    SUBTRACT = 4
    ALPHA_BLEND = 5
    ALPHA_MULTIPLY = 6
    ALPHA_MULTIPLY_2X = 7
    ALPHA_ADD = 8
    ALPHA_SUBTRACT = 9
    INVERSE_ALPHA_MULTIPLY = 10
    PREMULTIPLIED_ALPHA_BLEND = 11
    WRITE_MASK = 12
    MASKED_WRITE = 13
    MASKED_ADD = 14
    MASKED_SUBTRACT = 15
    LIGHTMAP_0 = 16
    LIGHTMAP_1 = 17
    LIGHTMAP_2 = 18
    LIGHTMAP_3 = 19
    GLOW = 20
    LAYER_BUMP_0 = 21
    LAYER_BUMP_1 = 22
    LAYER_BUMP_2 = 23
    PROJECTIVE_SHADOW = 24
    PROJECTED_SHADOW = 25
    STENCIL_SHADOW = 26


class CompareFunction(IntEnum):
    NEVER = 0
    LESS = 1
    EQUAL = 2
    LESS_OR_EQUAL = 3
    GREATER = 4
    NOT_EQUAL = 5
    GREATER_OR_EQUAL = 6
    DISABLED = 7


class TechniqueType(IntEnum):
    """Pass in which the engine draws a technique."""

    DIRECT_LIT = 0
    DIRECT_UNLIT = 1
    DEFERRED_START = 2
    DEFERRED_LAYER_1 = 3
    DEFERRED_LAYER_2 = 4
    DEFERRED_LAYER_3 = 5
    DEFERRED_LAYER_4 = 6
    DEFERRED_LAYER_5 = 7
    DEFERRED_LAYER_6 = 8
    DEFERRED_LAYER_7 = 9
    DEFERRED_LAYER_8 = 10
    DEFERRED_LAYER_9 = 11
    DEFERRED_LAYER_10 = 12
    DEFERRED_LAYER_11 = 13
    DEFERRED_LAYER_12 = 14
    DEFERRED_LAYER_13 = 15
    DEFERRED_LAYER_14 = 16
    DEFERRED_END = 17
    POST_DEFERRED = 18
    HALF_RESOLUTION = 19
    QUARTER_RESOLUTION = 20
    FORWARD_MOTION_VECTORS = 21

    @property
    def writes_g_buffer(self) -> bool:
        return self.DEFERRED_START <= self <= self.DEFERRED_END

    @property
    def stores_square_root(self) -> bool:
        """The reduced-resolution passes store the square root of their colour."""

        return self in (self.HALF_RESOLUTION, self.QUARTER_RESOLUTION)


Vector: TypeAlias = tuple[float, ...]
Matrix4: TypeAlias = tuple[
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
]


@dataclass(frozen=True, slots=True)
class ResourcePrefix:
    name: str
    unknown: int


@dataclass(frozen=True, slots=True)
class EntityResource:
    prefix: ResourcePrefix
    animator: CoreReference
    lockable: int
    mover: CoreReference
    model: CoreReference
    destructibility: CoreReference
    child_entities: tuple[CoreReference, ...]
    body_variants: tuple[CoreReference, ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class AttachmentMover:
    prefix: ResourcePrefix
    local_matrix: Matrix4
    post_local_matrix: Matrix4
    align_to_world: int
    target_kind: str
    target_name: str
    trailing: bytes


@dataclass(frozen=True, slots=True)
class ModelResource:
    prefix: ResourcePrefix
    mesh: CoreReference
    trailing: bytes


@dataclass(frozen=True, slots=True)
class ModelProxy:
    prefix: ResourcePrefix
    header: bytes
    target_model: CoreReference
    parameter_mappings: tuple[tuple[str, str], ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class CreateEntityAction:
    prefix: ResourcePrefix
    header: bytes
    entity: CoreReference
    local_matrix: Matrix4
    trailing: bytes


@dataclass(frozen=True, slots=True)
class MultiAction:
    prefix: ResourcePrefix
    header: bytes
    actions: tuple[CoreReference, ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class ProbabilityAction:
    prefix: ResourcePrefix
    header: bytes
    primary_action: CoreReference
    secondary_action: CoreReference
    primary_probability: float
    trailing: bytes


@dataclass(frozen=True, slots=True)
class ModelPart:
    prefix: ResourcePrefix
    mesh: CoreReference
    trailing: bytes


@dataclass(frozen=True, slots=True)
class DestructibilityPartState:
    prefix: ResourcePrefix
    model_part: CoreReference
    header: bytes
    offset_matrix: Matrix4
    has_lock_position: bool
    trailing: bytes


@dataclass(frozen=True, slots=True)
class StateBasedDestructibility:
    prefix: ResourcePrefix
    header: bytes
    part_states: tuple[CoreReference, ...]
    part_ids: tuple[int, ...]
    part_enabled: tuple[bool, ...]
    part_bone_names: tuple[str, ...]
    part_local_matrices: tuple[Matrix4, ...]
    part_fields: tuple[tuple[bytes, bytes], ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class RsxTextureDescriptor:
    format: int
    mipmap: int
    dimension: int
    cubemap: int
    remap: int
    width: int
    height: int
    depth: int
    location: int
    padding: int
    pitch: int
    offset: int

    @property
    def is_linear(self) -> bool:
        return bool(self.format & 0x20)


@dataclass(frozen=True, slots=True)
class Texture:
    prefix: ResourcePrefix
    texture_type: int
    width: int
    height: int
    pixel_format: int
    memory_type: int
    mip_count: int
    color_space: int
    texcoord_type: int
    creation_flags: int
    allocation_size: int
    allocation_constant: int
    payload_size: int
    state_words: tuple[int, int, int, int]
    descriptor: RsxTextureDescriptor
    state_fill: bytes
    payload: bytes


@dataclass(frozen=True, slots=True)
class RenderState:
    use_stencil: bool
    cull_mode: CullMode
    blend_mode: BlendMode
    write_depth: int
    depth_test_func: CompareFunction
    alpha_test_func: CompareFunction
    alpha_test_value: int
    enable_depth_bias: int
    enable_depth_clamp: int
    color_mask: int
    technique_type: TechniqueType
    raw: bytes


@dataclass(frozen=True, slots=True)
class TextureBinding:
    sampler: str
    texture: CoreReference
    mip_bias: float
    mip_bias_bits: int
    packed_sampler_state: int

    @property
    def filter_mode(self) -> int:
        return self.packed_sampler_state & 0x000F

    @property
    def address_u(self) -> int:
        return (self.packed_sampler_state >> 4) & 0x000F

    @property
    def address_v(self) -> int:
        return (self.packed_sampler_state >> 8) & 0x000F

    @property
    def anisotropy(self) -> int:
        return (self.packed_sampler_state >> 12) & 0x000F


@dataclass(frozen=True, slots=True)
class ShaderVariable:
    name: str
    variable_type: int
    raw_value: bytes
    value: tuple[float, ...] | None
    animator: CoreReference
    shader_input: str


@dataclass(frozen=True, slots=True)
class RenderTechnique:
    render_state: RenderState
    shader: CoreReference
    texture_bindings: tuple[TextureBinding, ...]
    variable_bindings: tuple[ShaderVariable, ...]
    reflection_sampler_bias: float


@dataclass(frozen=True, slots=True)
class RenderEffect:
    prefix: ResourcePrefix
    animator: CoreReference
    techniques: tuple[RenderTechnique, ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class ShaderResource:
    prefix: ResourcePrefix
    ibl_shading_mode: int
    shader_object: bytes
    body_sha256: str


@dataclass(frozen=True, slots=True)
class VertexDeclaration:
    semantic: int
    byte_offset: int
    storage_type: int
    component_count: int
    unknown: int


@dataclass(frozen=True, slots=True)
class VertexStream:
    flags: int
    stride: int
    declarations: tuple[VertexDeclaration, ...]
    data: bytes


@dataclass(frozen=True, slots=True)
class VertexArray:
    prefix: ResourcePrefix
    vertex_count: int
    unknown: int
    streams: tuple[VertexStream, ...]


@dataclass(frozen=True, slots=True)
class IndexArray:
    prefix: ResourcePrefix
    indexes: tuple[int, ...]
    unknown: bytes


@dataclass(frozen=True, slots=True)
class Primitive:
    prefix: ResourcePrefix
    flags_or_unknown: bytes
    vertex_array: CoreReference
    index_array: CoreReference
    base_vertex: int
    spatial_tree: CoreReference
    render_unknown: bytes = b""
    render_effect: CoreReference = field(default_factory=CoreReference)


@dataclass(frozen=True, slots=True)
class MeshLighting:
    """Shadow settings shared by static and skinned meshes."""

    cast_shadows: bool = True
    cast_dynamic_shadows: bool = True
    occluder_only: bool = False
    shadow_depth_bias: float = 0.0
    adds_light_depth_bias: bool = False
    shadow_cull_mode: int = 0
    minimum_screen_size_for_shadows: int = 0


@dataclass(frozen=True, slots=True)
class StaticMesh:
    prefix: ResourcePrefix
    mesh_base_unknown: bytes
    primitives: tuple[CoreReference, ...]
    local_translate_scale: tuple[float, float, float, float]
    lighting: MeshLighting = field(default_factory=MeshLighting)


@dataclass(frozen=True, slots=True)
class LodMeshPart:
    mesh: CoreReference
    distance: float


@dataclass(frozen=True, slots=True)
class LodMesh:
    prefix: ResourcePrefix
    mesh_base_unknown: bytes
    parts: tuple[LodMeshPart, ...]
    max_distance: float


@dataclass(frozen=True, slots=True)
class MultiMeshPart:
    mesh: CoreReference
    local_transform: Matrix4


@dataclass(frozen=True, slots=True)
class MultiMesh:
    prefix: ResourcePrefix
    mesh_base_unknown: bytes
    parts: tuple[MultiMeshPart, ...]


@dataclass(frozen=True, slots=True)
class SwitchMeshPart:
    mesh: CoreReference
    key: str


@dataclass(frozen=True, slots=True)
class SwitchMesh:
    prefix: ResourcePrefix
    mesh_base_unknown: bytes
    name: str
    default_key: str
    parts_use_the_same_mesh: int
    parts: tuple[SwitchMeshPart, ...]


@dataclass(frozen=True, slots=True)
class SkinVertex:
    quantized_position: tuple[int, int, int]
    weights: tuple[float, float, float]
    normal: tuple[float, float, float]
    bone_indices: tuple[int, int, int]
    binormal: tuple[float, float, float] | None = None
    tangent: tuple[float, float, float] | None = None


@dataclass(frozen=True, slots=True)
class SkinPart:
    skin_info_type: int
    unknown: bytes
    basic_vertices: tuple[SkinVertex, ...]
    nbt_vertices: tuple[SkinVertex, ...]

    @property
    def vertices(self) -> tuple[SkinVertex, ...]:
        if self.skin_info_type == 1 and self.nbt_vertices:
            return self.nbt_vertices
        if self.basic_vertices:
            return self.basic_vertices
        return self.nbt_vertices


@dataclass(frozen=True, slots=True)
class SkinInfo:
    prefix: ResourcePrefix | None
    parts: tuple[SkinPart, ...]


@dataclass(frozen=True, slots=True)
class BoneBindings:
    prefix: ResourcePrefix | None
    bone_names: tuple[str, ...]
    inverse_bind_matrices: tuple[Matrix4, ...]


@dataclass(frozen=True, slots=True)
class SkinnedMesh:
    prefix: ResourcePrefix
    mesh_base_unknown: bytes
    skeleton: CoreReference
    bone_bindings: CoreReference
    skin_info: CoreReference
    primitives: tuple[CoreReference, ...]
    render_effects: tuple[CoreReference, ...]
    position_bounds_scale: tuple[float, float, float]
    position_bounds_offset: tuple[float, float, float]
    lighting: MeshLighting = field(default_factory=MeshLighting)


@dataclass(frozen=True, slots=True)
class IkControl:
    name: str
    channel_names: tuple[str, ...]
    start_joint_index: int
    mid_joint_index: int
    end_joint_index: int
    hinge_axis: tuple[float, float, float]
    hinge_max_limit: float
    hinge_min_limit: float


@dataclass(frozen=True, slots=True)
class EdgeSkeletonHeader:
    total_size: int
    joint_lookup_count: int
    user_channel_lookup_count: int
    unknown_count: int
    unknown_reserved: int
    offsets: tuple[int, int, int, int, int, int]


@dataclass(frozen=True, slots=True)
class EdgeJoint:
    rotation_xyzw: tuple[float, float, float, float]
    translation: tuple[float, float, float]
    scale: tuple[float, float, float]
    parent_index: int | None


@dataclass(frozen=True, slots=True)
class Joint:
    name: str
    parent_name: str
    rotation_xyzw: tuple[float, float, float, float]
    translation: tuple[float, float, float]
    unknown: bytes


@dataclass(frozen=True, slots=True)
class SkeletonHelper:
    name: str
    parent_index: int | None
    local_transform: Matrix4
    unknown: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Skeleton:
    prefix: ResourcePrefix
    bone_sets: tuple[str, ...]
    references: tuple[CoreReference, ...]
    unknown_records: tuple[bytes, ...]
    ik_controls: tuple[IkControl, ...]
    animation_channels: tuple[str, ...]
    edge_blob: bytes
    edge_header: EdgeSkeletonHeader
    edge_joints: tuple[EdgeJoint, ...]
    joints: tuple[Joint, ...]
    helpers: tuple[SkeletonHelper, ...]
    auxiliary_count: int
    secondary_count: int
    unknown_arrays: tuple[tuple[int, ...], tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class SkeletonAnimationBoneMap:
    bone_names: tuple[str, ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class AnimationState:
    prefix: ResourcePrefix
    animation: CoreReference
    trailing: bytes


@dataclass(frozen=True, slots=True)
class TimeMappedSkeletonAnimation:
    prefix: ResourcePrefix
    version: int
    wrapper_flags: int
    wrapper_index: int
    animation: CoreReference
    trailing: bytes


@dataclass(frozen=True, slots=True)
class DirectionalAnimationEntry:
    animation: CoreReference
    weight: float
    heading_degrees: float
    unknown: int


@dataclass(frozen=True, slots=True)
class DirectionalAnimation:
    prefix: ResourcePrefix
    version: int
    entries: tuple[DirectionalAnimationEntry, ...]
    trailing: bytes


@dataclass(frozen=True, slots=True)
class SkeletonAnimation:
    prefix: ResourcePrefix | None
    wrapper_version: int
    wrapper_flags: int
    wrapper_index: int
    duration_hint: float
    skeleton_reference: CoreReference
    trailing: bytes
    clip: object


@dataclass(frozen=True, slots=True)
class UnknownObject:
    type_name: str
    payload_size: int
