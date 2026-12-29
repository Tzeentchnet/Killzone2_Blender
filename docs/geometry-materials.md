# Geometry, textures, and materials

[Documentation index](./README.md) | [CORE format](./core.md) |
[Known unknowns](./known-unknowns.md)

This page describes registered CORE payloads used to construct visible
Blender assets. Unless noted otherwise, scalar fields and vertex components
are big-endian.

## Common resource and mesh prefixes

Most named resources begin with a `ResourcePrefix`:

1. adaptive index into the CORE `String` bank;
2. one unknown `u8`.

Mesh resources then carry another 29 bytes. The reflection data in the
executable names them:

| Size | Field |
|---:|---|
| 4 | `DrawableCullInfo` flags (`u32`) |
| 1 | `IsSkinned` (`bool`) |
| 24 | Local bounding box: minimum and maximum (`f32[6]`) |

The importer does not use these values and preserves the bytes as
`mesh_base_unknown`.

## Vertex arrays

A `VertexArrayResource` is decoded as:

1. resource prefix;
2. padding to a four-byte boundary;
3. signed `i32` vertex count;
4. unknown `i32`;
5. signed `i32` stream count;
6. all stream headers and declarations;
7. for each stream, four-byte alignment followed by
   `vertex_count * stride` bytes.

The importer bounds the vertex count to 20,000,000, the stream count to 64,
the declarations per stream to 64, and a stream stride to 1..4096 bytes.

Each stream header contains:

| Field | Encoding | Status |
|---|---|---|
| Flags | `i32` | Unknown/raw |
| Stride | `i32` | Enforced positive byte stride |
| Declaration count | `i32` | Enforced bounded count |

Each declaration is eight bytes:

| Relative offset | Size | Field |
|---:|---:|---|
| `0x00` | 4 | Semantic code (`u32`) |
| `0x04` | 1 | Byte offset in the stream record |
| `0x05` | 1 | Storage code |
| `0x06` | 1 | Component count |
| `0x07` | 1 | Unknown |

The declaration's decoded byte span must fit inside the stream stride.
Component counts from one through four are accepted. The packed
`X11Y11Z10` storage occupies four bytes and always decodes three values.

### Semantic codes

These names are the importer's current **interpretation** of the numeric
codes:

| Code | Name | Code | Name |
|---:|---|---:|---|
| 0 | `POSITION` | 9 | `UV1` |
| 1 | `POSITION4` | 10 | `UV2` |
| 2 | `WEIGHTS` | 11 | `UV3` |
| 3 | `TANGENT_QUATERNION` | 12 | `UV4` |
| 4 | `TANGENT` | 13 | `UV5` |
| 5 | `BINORMAL` | 14 | `UV6` |
| 6 | `NORMAL` | 15 | `MOTION_VECTOR` |
| 7 | `COLOR` | 16 | `VECTOR4_BYTE0` |
| 8 | `UV0` |  |  |

The parser can retain declarations with other semantic values, but the
Blender importer only has behavior for semantics it requests.

### Storage codes

| Code | Storage | Decode |
|---:|---|---|
| 0 | Undefined | Rejected when decoded |
| 1 | Signed short normalized | `i16 / 32767`, clamped to at least `-1` |
| 2 | Float | IEEE-754 `f32` |
| 3 | Half float | IEEE-754 `f16` |
| 4 | Unsigned byte normalized | `u8 / 255` |
| 5 | Signed short | `i16` converted to float |
| 6 | `X11Y11Z10` normalized | Signed packed 11/11/10-bit XYZ |
| 7 | Unsigned byte | `u8` converted to float |

For code 6, bits 0..10 are X, 11..21 are Y, and 22..31 are Z. X/Y divide by
1023 and Z divides by 511 after sign extension, with the minimum clamped to
`-1`.

## Index arrays and primitives

An `IndexArrayResource` contains a resource prefix, four-byte alignment, a
signed `i32` index count, eight unknown bytes, and `index_count` big-endian
`u16` indices. The count must be divisible by three. The importer therefore
supports 16-bit triangle lists only; it does not infer strips, fans, or 32-bit
index buffers.

After constructing Blender faces, the importer validates the resulting mesh
before assigning custom normals and UV layers. Invalid or exactly duplicated
triangle topology is repaired and logged. This prevents Blender exporters
from silently applying the same repair later; retail examples include one
duplicated face in an ISA Intruder skinned submesh.

`PrimitiveResource` contains:

1. resource prefix;
2. four raw flag/unknown bytes;
3. vertex-array reference;
4. index-array reference;
5. signed `i32` base vertex;
6. spatial-tree reference.

`RenderingPrimitiveResource` appends 16 raw bytes and a render-effect
reference.

## Static meshes and wrappers

### `StaticMeshResource`

After the common mesh prefix:

1. compact primitive-reference count and that many references;
2. exactly 35 tail bytes.

The first 16 bytes of that tail are interpreted as four `f32` values:
`translate_x`, `translate_y`, `translate_z`, and uniform `scale`. A source
position is reconstructed as:

```text
world_xyz = source_xyz * scale + translate_xyz
```

This interpretation is **retail-validated** for normalized positions in
optimized level chunks.

The remaining 19 tail bytes are the lighting settings that static and skinned
meshes share:

| Encoding | Field |
|---|---|
| `u8` | Cast shadows |
| `u8` | Cast dynamic shadows |
| `i32` | Render type: 0 normal, 1 occluder only |
| `f32` | Shadow depth bias |
| `i32` | Shadow bias mode: 0 replaces the light's bias, 1 adds to it |
| `i32` | Shadow cull mode, 0 to 2 |
| `u8` | Minimum screen size for shadows |

Meshes that do not cast shadows, such as every sky dome, have ray visibility
for shadows turned off in Blender.

### Wrapper resources

- `LodMeshResource`: mesh/distance pairs plus one maximum distance.
- `MultiMeshResource`: mesh references paired with row-major 4x4 local
  transforms.
- `SwitchMeshResource`: a name, default key, one unknown/boolean-like byte,
  and mesh/key pairs.

Source order, keys, transforms, and distances are preserved. The exact LOD
comparison rule, equality behavior, origin, and distance unit are not proven,
so Blender initially hides non-primary variants.

### Blender mesh construction

On Blender 5.2, vertices, triangle loops, and polygons are allocated in bulk
and populated with `foreach_set` from contiguous NumPy arrays, which Blender
bundles. Corner colors and UVs use the same bulk path after gathering values
by loop vertex. The importer still validates source topology before assigning
normals and attributes.

Optimized level chunks share one large vertex array between many primitives.
Each Blender mesh receives only the vertices that its own triangles use.
Without that step, the map `mp_level_05` alone creates more than 79 million
vertices instead of 0.66 million.

Meshes with valid source normals use those custom normals without allocating
Blender's redundant `sharp_face` attribute. Meshes without valid custom
normals retain flat shading.

## UV interpretation

Retail vertex programs sample textures at `(u, 1 - v)`. With the default V
flip, the importer therefore stores every UV pair as `(u, 1 - v)`.

A four-component UV declaration holds two pairs. Each pair becomes its own UV
layer:

| Declaration | First pair | Second pair |
|---|---|---|
| `UV0` | `UV0` | `DiffuseUV` |
| `UV1` | `UV1` | `UV1ZW` |
| `UV2` | `UV2` | `UV2ZW` |

A two-component `UV0` is copied to both `UV0` and `DiffuseUV`.

Which pair a texture uses is a property of the shader and not of the mesh.
Vehicles and level geometry mostly read the second pair, characters mostly the
first, and tiled detail maps scale either. The importer measures the pair, the
scale, the rotation, and the offset for every sampler, as described in
[Measured shaders](#measured-shaders), and connects a UV Map and a Mapping
node where they are needed.

Earlier versions assumed that the second pair was already flipped. That held
for some lightmapped level shaders only because the importer compensated
elsewhere, and it mirrored textures on several vehicles, for example the tyres
of the ISA buggy.

## Skinned geometry

`RegularSkinnedMeshResource` stores:

1. common mesh prefix;
2. skeleton reference;
3. 19 bytes of lighting settings, as in
   [`StaticMeshResource`](#staticmeshresource);
4. bone-bindings reference;
5. skin-info reference;
6. primitive references;
7. render-effect references;
8. position reconstruction scale (`f32[3]`);
9. position reconstruction offset (`f32[3]`).

Quantized skin positions are reconstructed component-wise:

```text
position = quantized_i16 * scale + offset
```

`SkinnedMeshBoneBindings` stores a compact count, that many `String` bank
indices, and one 4x4 matrix per name. The importer treats the matrices as
inverse bind matrices.

`RegularSkinnedMeshResourceSkinInfo` contains parts of type 0 or 1. Each part
has 16 unknown bytes, a basic-vertex array, and an NBT-vertex array. Other part
types are rejected.

### Compact skin vertex

| Field | Basic size | Decode |
|---|---:|---|
| Quantized position | 6 | Three `i16` |
| First two weights | 2 | Two `u8` |
| Normal | 3 | Three signed normalized `i8` |
| Bone indices | 3 | Three `u8` |
| Binormal | 3, NBT only | Three signed normalized `i8` |
| Tangent | 3, NBT only | Three signed normalized `i8` |

A basic record is 14 bytes and an NBT record is 20 bytes. The third weight is
implicit:

```text
w2 = 255 - w0 - w1
```

The sum of the first two stored weights may not exceed 255. All three weights
are divided by 255. Type 1 prefers NBT vertices when present; otherwise the
nonempty available array is used. The original semantic distinction between
skin-info types 0 and 1 is still unknown.

## Texture resource layout

A `Texture` payload begins with a resource prefix. Offsets in this table are
relative to the byte immediately after that prefix:

| Offset | Size | Field |
|---:|---:|---|
| `0x00` | 4 | Texture type (`i32`) |
| `0x04` | 4 | Width (`i32`) |
| `0x08` | 4 | Height (`i32`) |
| `0x0C` | 4 | Pixel-format code (`i32`) |
| `0x10` | 4 | Memory type (`i32`, must be 0) |
| `0x14` | 4 | Mip count (`i32`) |
| `0x18` | 4 | Color space (`i32`: 0 linear, 1 sRGB) |
| `0x1C` | 4 | Texture-coordinate type (`i32`, must be 0) |
| `0x20` | 4 | Creation flags (`u32`: 1 static, 3 dynamic) |
| `0x24` | 4 | Allocation size |
| `0x28` | 4 | Allocation constant, must be `0x01050000` |
| `0x2C` | 4 | Payload size |
| `0x30` | 16 | Four state words |
| `0x40` | 24 | RSX texture descriptor |
| `0x58` | 80 | Fill bytes, all `0x50` |
| `0xA8` | variable | Image payload |

Texture type 0 is 2D and type 2 is a cubemap. Dimensions are limited to
1..16384. The mip count must be at least one and no greater than
`bit_length(max(width, height))`.

The allocation size must be `payload_size + 128`. The first three state words
must be `(1, 0, 128)`. The fourth is the logical storage end described below.
No bytes may follow the declared payload.

### RSX descriptor

| Relative offset | Size | Field |
|---:|---:|---|
| `0x00` | 1 | RSX format |
| `0x01` | 1 | Mip count |
| `0x02` | 1 | Dimension, must be 2 |
| `0x03` | 1 | Cubemap flag |
| `0x04` | 4 | ARGB remap |
| `0x08` | 2 | Width |
| `0x0A` | 2 | Height |
| `0x0C` | 2 | Depth, must be 1 |
| `0x0E` | 1 | Location, must be 0 |
| `0x0F` | 1 | Padding, must be 0 |
| `0x10` | 4 | Pitch |
| `0x14` | 4 | Offset, must be 0 |

The descriptor dimensions, mip count, and cubemap flag must repeat the
serialized texture header.

### Decoded pixel formats

| CORE code | Name | RSX format | Remap | Bytes/layout |
|---:|---|---:|---:|---|
| 5 | `RGBA_8888`, static | `0x85` | `0x0000AA6C` | 4 bytes/texel, rectangular Morton order |
| 5 | `RGBA_8888`, dynamic | `0xA5` | `0x0000AA93` | 4 bytes/texel, linear, pitch = width * 4, one mip |
| 6 | `RGBA_8888_REV` | `0x85` | `0x0000AAE4` | 4 bytes/texel, rectangular Morton order |
| 19 | `S3TC1` / DXT1 | `0x86` | `0x0000AAE4` | 8 bytes per 4x4 block |
| 20 | `S3TC3` / DXT3 | `0x87` | `0x0000AAE4` | 16 bytes per 4x4 block |
| 21 | `S3TC5` / DXT5 | `0x88` | `0x0000AAE4` | 16 bytes per 4x4 block |
| 31 | `RGBA_FLOAT_16` | `0x9A` | `0x0000AAE4` | Four big-endian half floats per texel |

All profiles except dynamic RGBA8 require a zero pitch. Unknown pixel-format
codes can be structurally retained, but image decoding raises an unsupported
feature error.

S3TC color and alpha endpoint/index words use the standard little-endian DXT
block encoding even though their surrounding CORE fields are big-endian.

### Mips and cubemap faces

Mips are stored largest to smallest. A face's logical byte count is the sum of
its mip sizes. Each face starts on a 128-byte boundary:

```text
face_stride = align_up(sum(mip_sizes), 128)
payload_size = face_stride * face_count
```

A 2D texture has one face and a cubemap has six. The fourth state word equals
the end of the last face's logical mip data, excluding only the final
alignment padding. Face and mip order are preserved by the pure-Python API.
The cubemap face names and conversion from the game's basis to Blender's
environment convention are unknown.

Static uncompressed images use a rectangular Morton interleave based on the
number of bits needed by each dimension. Dynamic RGBA8 is linear. The RSX
ARGB remap selects or forces channels before the importer returns RGBA.

## Render effects and shader resources

### `RenderEffectResource`

After its resource prefix, a render effect contains an animator reference, a
compact technique count, and the techniques. The trailing bytes are preserved.
They hold the valid-technique bit field (`u32`), the sort mode (0 off, 1 front
to back, 2 back to front), the sort order, and the base vertex format.

Each technique contains:

1. 27-byte render state;
2. shader reference;
3. compact texture-binding count and bindings;
4. compact shader-variable count and variables;
5. one `f32` reflection sampler bias.

The 27-byte state is framed as:

```text
u8 use_stencil                # 0 or 1
i32 cull_mode                 # 0 off, 1 clockwise, 2 counter-clockwise
i32 blend_mode                # see below
u8 write_depth
i32 depth_test_func           # compare function
i32 alpha_test_func           # compare function
u8 alpha_test_value
u8 enable_depth_bias
u8 enable_depth_clamp
u16 color_mask
i32 technique_type            # see below
```

The enumerations come from the reflection data in the executable. A value
outside an enumeration is rejected.

- Compare functions 0 to 7 are never, less, equal, less or equal, greater, not
  equal, greater or equal, and disabled.
- The blend modes that retail materials use most are 0 write, 3 add, 5 alpha
  blend, 8 alpha add, and 11 premultiplied alpha blend.
  [model.py](../io_scene_killzone2/kz2_assets/model.py) lists all of them.
- Technique types 2 to 17 write the deferred G-buffer. Types 18, 19, and 20
  are forward passes at full, half, and quarter resolution.

A texture binding is a sampler-name index, texture reference, raw/decoded
`f16` mip bias, and packed `u16` sampler state. The importer exposes the
sampler-state nibbles as filter mode, address U, address V, and anisotropy,
from least to most significant nibble. Numeric enum meanings are only
partially interpreted for Blender.

A shader variable contains its name, `u32` type, 16 raw value bytes, animator
reference, and shader-input name. Types 1, 2, 3, 4, and 9 are exposed as the
first 1, 2, 3, 4, or 1 big-endian floats respectively. Other types remain
raw.

### `ShaderResource`

After the prefix:

1. `u32` IBL shading mode;
2. `u32` shader-object size;
3. compiled shader-object bytes.

Bytes 8..11 of the compiled object must equal `SHO\x08`. The complete object
is SHA-256 hashed, so that equal shaders are analyzed once. The hash is stored on
the Blender material as `kz2_shader_body_sha256`.

## Blender preview interpretation

The render graph is preserved more completely than it is reproduced.
Technique zero supplies the Blender preview nodes. Its material is not taken
from a table of known shaders: the importer runs the compiled shader and
measures what it does.

### The G-buffer

Every deferred material shader writes the same four outputs:

| Output | Contents |
|---:|---|
| 0 | Albedo in RGB |
| 1 | Light gathered so far, stored as a square root, in RGB |
| 2 | View-space normal X and Y as two half floats |
| 3 | Motion vector in RG, specular intensity in B, `log2(specular power) / 10.5` in A |

This layout was found in the notes of the
[K2XPC](https://github.com/dodoflump/K2XPC) project. It is
**retail-validated** here: the retail omni-light program expands output 3
alpha with `exp2(10.5 * a)`, and all deferred materials produce plausible
values in every output.

Forward passes write one finished color. Full-resolution passes store it
linearly. Half- and quarter-resolution passes store its square root.

### Measured shaders

Because an output means the same in every shader, the response of a shader to
its inputs identifies its material model:

1. [shader_program.py](../io_scene_killzone2/kz2_assets/shader_program.py)
   decodes the vertex and fragment microcode of a `SHO` object and evaluates
   it with NumPy for many inputs at once.
2. [shader_analysis.py](../io_scene_killzone2/kz2_assets/shader_analysis.py)
   changes one texture channel, vertex color channel, or UV component at a
   time. The change of each output shows which channel drives albedo,
   emission, opacity, normal, specular intensity, and gloss, and with which
   factor and exponent.
3. The model that results is compared with the shader for independent random
   inputs. A term that does not match is reported as unknown.
4. [material_graph.py](../io_scene_killzone2/material_graph.py) builds the
   Blender nodes from the measured terms.

The material property `kz2_preview_status` tells how far to trust a preview:

| Value | Meaning |
|---|---|
| `measured` | Color, emission, and opacity match the shader for random inputs |
| `approximate` | At least one of them is only the closest simple product, or shows one texture of a blend that the model cannot express |
| `assumed` | The shader could not be evaluated; the first sRGB texture is shown |

`kz2_color_samplers` and `kz2_normal_samplers` name the textures that were
used. A texture node without a connection is an input that no measured term
needs, such as a light-probe cubemap.

The analysis covers these forms:

- **Color** is a tint times any number of factors. A factor is
  `offset + scale * source ^ exponent`, where the source is the RGB or one
  channel of a texture or of the vertex color.
- **Opacity** is a scalar product of the same form, or one minus it.
  `1 - vertexAlpha / textureAlpha` is a common dissolve.
- **Cutouts** compare a scalar product with a threshold. They reproduce the
  `KIL` instructions of foliage, fences, and hair.
- **Normals** add the slopes of all contributing maps. Both RGB maps and maps
  that store only X and Y in two channels are supported, with the measured
  strength and sign of each axis.
- **Ramps** that depend on the view or on engine values are sampled at one
  neutral position.

Effects are often too complex for this model. A fully opaque sheet is a worse
preview than an estimate, so the opacity and color of blended materials fall
back to the closest product of up to four factors, and the material is marked
`approximate`. In a census of the 752 blended retail effects, 444 opacity terms
matched exactly and 57 were estimated.

### Specular

The engine lights with `intensity * dot(N, H) ^ (4 * power)`, where
`power = 2 ^ (10.5 * gloss)`. A Principled BSDF has the same lobe width and
the same energy at normal incidence with:

```text
p = 2 ^ (10.5 * gloss)
roughness = (2 / (4p + 2)) ^ 0.25
specular_ior_level = clamp(100 * intensity / (4p + 2))
```

In most vehicle and character materials, one packed texture stores the gloss
in red or green and the intensity in green or blue. The measured channels are
used; no channel order is assumed.

### Tangent-space normals

The shaders build the tangent basis from the diffuse UV pair and do not negate
green. The default mesh import stores `1 - v`, which reverses the Y direction
of Blender's tangent basis, so the material inverts the measured Y slope.
Disabling **Flip UV V** also disables that compensation.

An image that supplies a normal map is always loaded as Non-Color data, even
where the texture resource is marked sRGB. The importer records
`kz2_color_space_override = "normal map"` on it.

### Render states

| Source state | Blender |
|---|---|
| Write | Opaque surface, dithered render method |
| Alpha blend | Principled alpha |
| Premultiplied alpha blend | Emission plus a transparent background |
| Add, alpha add | Emission plus an unchanged background |
| Multiply, subtract | Transparent BSDF tinted by the shader color |
| Cull mode clockwise | Backface culling |

A shader that does not react to light becomes emission only, and the material
is marked `kz2_unlit`. The small ambient term in many lit shaders is left out,
because the lights of the Blender scene replace it.

Some decals consist of two techniques: one that blends the color and one that
blends the normal. Only the first is imported.

### Corinth River/The New Sun sky

Most sky meshes are ordinary measured materials. One shader blends eight
textures with a threshold and does not fit the general model. It has a
hand-built node graph in
[new_sun_sky.py](../io_scene_killzone2/new_sun_sky.py), which is selected by
the shader object ID.

That graph reproduces the two layers, two differently positioned samples of
`inSampler1`, the vertex-color modulation, and the final threshold opacity.
The source vertex program exposes ten animated `place2dTexture` offsets.
Blender shows their decoded zero-offset defaults; the runtime animation of
those offsets is not imported.

Vertex colors are imported as a `FLOAT_COLOR` corner attribute named
`KZ2Color`. Meshes without that stream receive no synthetic color data.

### Packed lightmaps

For confirmed `inSampler_LM` bindings, the importer interprets one packed
sample `(u, v, sun, luminance)` as:

```text
r = saturate(luminance + 0.375*u - 0.125*v - 0.125)
g = saturate(luminance - 0.125*u - 0.125*v + 0.125)
b = saturate(luminance - 0.125*u + 0.375*v - 0.125)

indirect_rgb = 4 * (r*r, g*g, b*b)
sun_occlusion = saturate(sun)
```

The shader samples the atlas at `(u, 1 - v)` of `uv * scale + offset`, where
`LMUVShift` supplies scale and offset for each placement.

This decode and its Blender node-group output are **retail-validated**. The
importer adds `albedo * indirect_rgb` as emission. The sun occlusion is not
connected, because imported sun lights cast their own shadows.

Placements usually differ only in their lightmap rectangle. The rectangle is
therefore stored on the object, in `kz2_lightmap_scale` and
`kz2_lightmap_offset`, and the material reads it with Attribute nodes. All
placements that use the same textures share one material.

## Known gaps

- Stream flags, the declaration tail byte, index-array header bytes, and
  primitive flags remain unknown/raw.
- Only 16-bit triangle lists are supported.
- The original runtime meaning of skin-info types 0 and 1 is unknown.
- LOD distance semantics and switch-selection behavior are unproven.
- Cubemap face semantics and basis conversion are not mapped, so light-probe
  and reflection terms are not reproduced.
- Unknown texture formats are retained but not decoded.
- Only the first technique of an effect is previewed.
- Texture animation, soft-particle fading, and other view-dependent terms use
  one neutral state.
- Material terms that mix textures in a way that is not a product are shown as
  `approximate`.
