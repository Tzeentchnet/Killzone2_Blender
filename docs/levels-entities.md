# Levels and entities

[Documentation index](./README.md) | [CORE format](./core.md) |
[Geometry and materials](./geometry-materials.md) |
[Known unknowns](./known-unknowns.md)

Retail levels combine ordinary buffered CORE resources with **direct objects**:
reflected objects whose metadata payload size is zero even though their
type-specific serializer emits bytes inline. Direct objects cannot be skipped
without knowing their exact serializer because there is no generic byte
length.

The importer frames all 52 direct types that occur in the supported retail
archive. Static render placements, mesh-backed entity placeholders, and omni,
spot, and sun lights become Blender scene objects. The other types remain
typed metadata.

## Level catalog discovery

The level browser is built from logical paths in the PSARC manifest. This is
catalog policy rather than a general PSARC rule.

Campaign roots must match, case-insensitively:

```text
LocalCachePS3/lumps/levels.single_player.optimized.
    <level>_optimized.core
```

The actual path is one line; it is wrapped above for readability.
Multiplayer roots must match:

```text
LocalCachePS3/lumps/levels.multi_player.mp_level_<number>.core
```

The supported archive contains 10 ordered campaign levels and 8 multiplayer
maps. Those counts and display names are profile data in the importer, not
fields in the PSARC header.

### Asset descriptors

`BaseConcreteAsset`, `ConcreteAsset`, and `DependentConcreteAsset` are
buffered objects used as level asset descriptors:

1. name (`String` bank index);
2. active `u8`;
3. unknown `u8`;
4. location (`String` index);
5. optimization-settings reference;
6. cache-persistent `u8`;
7. lump location (`String` index);
8. for `DependentConcreteAsset` only, a compact base-asset count and
   references.

No trailing payload bytes are accepted. A lump location is converted to:

```text
LocalCachePS3/lumps/<lump_location>.core
```

### Campaign sections

A `LevelSection` buffered object contains:

1. section name;
2. active `u8`;
3. two unknown `u8` values;
4. an asset count whose integer width is selected from the number of strings
   in the CORE;
5. descriptor reference and enabled `u8` for every asset.

Only active sections, enabled descriptors, and active assets are included.
Campaign entries recognized as shared base lumps are excluded from the
section-specific list and handled as shared dependencies.

### Multiplayer sections

The multiplayer catalog collects active concrete asset descriptors whose lump
location begins with `levels.multi_player.<map>.`. Locations containing
`ambient` are skipped by catalog policy. The resulting CORE paths are
presented as one `Map` section.

These path filters are **retail-validated**, but they are not a complete
description of every possible level-package arrangement.

## Common direct-object structures

### World node

A world node is:

1. parent object reference;
2. 16 finite `f32` values interpreted as a row-major 4x4 orientation matrix.

A geometry object extends it with 12 bytes: the drawable cull flags (`u32`),
the LOD distance scale (`f32`), and the LOD distance bias (`f32`).

Retail map transforms are treated as Z-up XYZ and passed to Blender without an
axis rotation. The optional legacy `(x, y, z) -> (x, -z, y)` conversion is a
diagnostic compatibility mode, not an asserted property of the file format.

### Shader overrides

`MeshHierachyShaderOverrides` is the exact misspelled reflected type name in
the supported profile. It contains:

1. compact mesh-override count;
2. for each override:
   - mesh reference;
   - compact hierarchy-path length and `u32` path elements;
   - compact render-effect override count;
3. for each effect override:
   - render-effect reference;
   - texture overrides;
   - variable overrides.

A texture override carries a sampler-name index, texture reference, raw and
decoded half-float mip bias, and packed `u16` sampler state. A variable
override carries a variable name, `u32` type, 16 raw bytes, and animator
reference.

The hierarchy path is used to target a mesh inside LOD/multi/switch wrapper
graphs. Original engine terminology and path-selection edge cases are not
fully known.

## Visual placement records

### `StaticMeshInstance`

The serializer contains:

1. geometry object;
2. instance name;
3. flags `u8`;
4. static-model reference;
5. mesh hierarchy shader overrides;
6. the mesh-instance tree size and the drawable-set setup size, as two `u32`
   values that are kept raw.

The model reference can resolve locally or through the source PSARC. Repeated
placements may share Blender mesh datablocks while keeping object-linked
material overrides. Overrides with the same base effect, resolved textures,
sampler state, and variable bytes share one Blender material even when they
come from different CORE sections. Distinct lightmap textures remain separate
materials. The `LMUVShift` rectangle does not need its own material, because
the importer stores it on the object.

The first occurrence of a static placement hierarchy remains a normal set of
mesh children. When a second placement resolves to the same mesh datablocks,
wrapper transforms, LOD/switch visibility, fake-shadow state, and override
materials, the importer moves the first hierarchy into an unlinked template
collection and converts both placement empties to collection instances.
Later compatible placements reuse that collection across CORE sections.
Singletons and visually distinct override variants remain directly editable.

When level placements are enabled but static meshes are disabled, the
importer still creates each placement empty with its source metadata, parent,
and transform. This provides a lightweight scene hierarchy without decoding
or constructing the referenced mesh payload.

### `EntityPlaceHolder`

The serializer contains:

1. instance name;
2. name-is-identifier `u8`;
3. 4x4 orientation matrix;
4. resource class name;
5. resource name;
6. compact attribute count and string indices;
7. compact linked-object count and references;
8. `u32` destructibility state.

The class/name pair identifies a buffered `EntityResource` or one of the
profile-validated resource subclasses, such as `SoldierResource` or
`TurretResource`. An exact definition in the current CORE wins. Otherwise the
pair can have many definitions, because optimized lumps repeat shared entities
under new object IDs. The importer then follows the way the game loads lumps
and takes the first group that has a definition:

1. lumps of the same level section;
2. the `section_shared` lumps of the same level;
3. other lumps of the same level;
4. the entity's own `assets_description` lump;
5. the default asset lumps of the same game mode, `DefaultSP` or `DefaultMP`,
   and `DefaultShared`;
6. shared base lumps of other levels;
7. all remaining definitions.

If the group holds different objects, the placement is ambiguous. It stays an
explicit warning and a diagnostic empty; the importer does not choose an
arbitrary object. That applies to 24 of the 30,485 placements in the retail
levels. About 7,800 placements name a resource without a model, such as cover
areas, sounds, and damage volumes.

This order is **resolution policy**, not serialized priority metadata.

During level imports, each resolved entity resource is built once in an
unlinked template collection. Every `EntityPlaceHolder` remains a separate
metadata-bearing placement empty, but displays that shared hierarchy through
a Blender collection instance. The template cache spans all imported CORE
sections, including shared base lumps. Standalone cached-entity imports remain
fully editable object hierarchies rather than collection instances.

`LinkedObjects` are direct scene-object references. Retail samples commonly
point to `OmniLight` and `SpotLight` records. They are retained as placement
metadata and are not treated as child entity transforms. The lights themselves
are imported from their own records.

### `OmniLight`, `SpotLight`, and `SunLight`

All three records start with the same light base:

1. geometry object;
2. instance name and name-is-identifier `u8`;
3. lit flag, falloff type, and influence accuracy;
4. light-resource reference;
5. diffuse color (`u8[4]`) and intensity (`f32`);
6. emit-diffuse, emit-specular, and cast-shadows flags;
7. corona reference.

Omni and spot lights continue with shadow-map settings. Then follow the fields
of each type:

| Type | Fields |
|---|---|
| `OmniLight` | Fade ratio, radius, shadow cone and hotspot angle |
| `SpotLight` | Cone and hotspot angle, near and far range, depth-fade ratio, projector texture |
| `SunLight` | Near and far range, filter size, cascade count, raw cascade settings |

The retail light programs establish the attenuation:

- An omni light has only a smoothstep fade from `radius * fade_ratio` to
  `radius`. It does not fall off with distance before that.
- A spot light divides by 1, by the distance, or by its square, depending on
  the falloff type. A smoothstep between the cosines of the cone and the
  hotspot softens the edge.
- A sun light is not attenuated.

Blender lights always fall off with the square of the distance. The imported
power equals the game's at one distance: half the radius for omni lights, and
the geometric mean of near and far range for spot lights. It is an
approximation closer to the light and farther away. The original values are
stored on the light object in `kz2_light_*` properties, together with the ID
of the projector texture, which Blender does not reproduce.

Lights whose lit flag says that they exist only in the lightmaps are imported
hidden. The **Level Lights** option turns all lights off.

Two points are assumptions: that the diffuse bytes are linear color, and that
falloff types 1 and 2 are the linear and the square term.

## Registered direct serializers

Every name below has exact framing for the supported profile. "Metadata only"
means the decoded structure is retained but has no dedicated Blender adapter.

### Scene and render records

- `StaticMeshInstance` - Blender placement adapter.
- `EntityPlaceHolder` - Blender entity/diagnostic-empty adapter.
- `SimpleAnimatingSkinnedMeshInstance` - metadata only.
- `ParticleSystemInstance` - metadata only.
- `CoronaInstance` - metadata only.
- `LightAttachedCorona` - metadata only.
- `RenderEffectInstanceImp1` - metadata only.
- `MeshHierachyShaderOverrides` - nested override structure.

### Collision, trigger, and physics records

- `CollisionInstance`
- `PhysicsCollisionInstance`
- `CollisionMeshInstance`
- `StreamingHintTrigger`
- `CollisionTrigger`
- `PhysicsWaterPool`

Collision and physics references, matrices, bounded arrays, and fixed-size
fields are framed. Shapes and simulation behavior are not converted to
Blender collision or rigid-body data.

### Spatial, lighting, audio, and environment records

- `Portal`
- `AmbientSoundPortal`
- `AmbientSoundZone`
- `Zone`
- `SoundMixResource`
- `ReverbZone`
- `Occluder`
- `RenderZone`
- `OmniLight` - Blender point light.
- `SpotLight` - Blender spot light.
- `SunLight` - Blender sun light.
- `LightingSetup`
- `LightingSetupSet`
- `WindBox`
- `Camera`
- `AIAtmosphereBox`

Names, references, shapes, finite vectors/matrices, and array boundaries are
decoded where known. Many fixed-size field groups remain deliberately named
`fields` because their members and units have not been established.

### AI and navigation records

- `AIMarker`
- `AIWaypointNeighbors`
- `AITerrainManager`
- `AINearestWaypoint`
- `AIAreaGraph`
- `AIWaypointAreaRadiusTable`
- `AIWaypointGrid`
- `AIArea`
- `AIWaypointBufferManager`
- `AILinkTypeInfoSpecialObject`
- `LeanAndPeekAction`
- `LeanAndPeekPosition`

The parser knows the order and byte width of arrays/references required to
frame these records. It does not claim semantic decoding of waypoint cell,
neighbor, area, radius, or link payload bytes.

### Script, resource, and motion records

- `GameScript`
- `CoreScript`
- `WeakResourceReference`
- `BlendExpression`
- `PhonemeChannel`
- `GlobalDamageModifier`
- `LevelAssetInfo`
- `AnimationMotionCurve`
- `AnimationMotionDirectional`
- `LumpOptimizationSettingsGame`

Motion arrays are framed but are distinct from the `EA02` skeleton animation
decoder.

## Embedded script chunks

`GameScript` and `CoreScript` begin with the script name, a name-is-identifier
flag, two bytes of unknown meaning, and the length of the optional source
text. The compiled chunk follows after padding to a four-byte boundary.

Its first 12 bytes must be:

```text
1B 4C 75 61 51 00 00 04 04 04 04 00
```

This identifies the accepted big-endian Lua 5.1 profile. The parser recursively
frames prototypes with:

- length-prefixed byte strings;
- line range, upvalue/parameter/vararg/stack metadata;
- raw four-byte instructions;
- constants;
- nested prototypes;
- line information;
- local-variable records;
- upvalue names.

Accepted constant tags are null (0), boolean (1), four raw bytes (3), and byte
string (4). The parser limits prototype nesting to 128 levels. It preserves
instructions and numeric bytes but never executes gameplay code.

This is not a general Lua bytecode disassembler. Opcode meanings, numeric
interpretation, wrapper fields, and engine bindings remain out of scope.

## Buffered entity graph

### Entity, model, and child links

The validated `EntityResource` family is decoded through these shared base
fields:

1. resource prefix;
2. animator reference;
3. lockable `u8`;
4. mover reference;
5. model reference;
6. destructibility reference;
7. compact child-entity count and references;
8. raw subclass/trailing bytes.

Child entities are imported recursively with cycle detection. Each child gets
its own placement empty, render graph, armature, and compatible Actions.
This is separate from `EntityPlaceHolder.LinkedObjects`.
The cached-entity catalog retains resources backed by a model,
destructibility graph, or non-null child-entity reference, including roots
whose visible geometry exists only in their children.

The validated attachment mover payload shared by
`AttachToHelperMoverResource`, `AttachToBoneMoverResource`, and
`AttachPhysicsRagdollToBoneMoverResource` contains:

1. resource prefix;
2. local 4x4 matrix;
3. post-local 4x4 matrix;
4. `AlignToWorld` `u8`;
5. helper or bone name;
6. subclass/trailing bytes.

For a helper attachment, the importer resolves the helper on an owning
entity armature, bone-parents the child placement to the helper's parent
joint, and uses this rest transform:

```text
parent_joint_world * helper_local * mover_local * mover_post_local
```

The child armature stays below that placement, so it follows the owning
entity's pose while retaining its own animation channels. `AlignToWorld`
runtime behavior is not proven; a set flag produces an explicit approximation
warning rather than being silently ignored.

`StaticModelResource` and `SkinnedModelResource` each contain a resource
prefix, one mesh reference, and raw trailing bytes.

`ModelProxyResource` contains a resource prefix, a retained 19-byte header,
a target-model reference, a big-endian `u16` mapping count, and source/target
controller-name pairs. A proxy is metadata, not a second render model.
Blender records the target identity and mappings on the entity placement.
For `HGH_Fighter_MG_Turret`, the decoded pairs are:

- `Aim Heading` -> `Turret Aim Heading`;
- `Aim Pitch` -> `Turret Aim Pitch`.

`ModelPartResource` similarly links to one mesh.
`DestructibilityPartStateResource` links to one model part. These chains let
the importer reach intact renderable mesh states without decoding complete
gameplay behavior. Humanoid head parts in those states use the same skeleton
as the body and therefore bind to the same Blender armature.

A destructibility part also provides a bone name and local matrix. Its state
provides a second offset matrix and a lock-position flag. When an enabled
state resolves to a static mesh and names exactly one bone on the entity
armature, Blender bone-parents every imported LOD of that mesh using:

```text
joint_rest_world * part_local * state_offset * mesh_wrapper
```

This reproduces the initial keyframed state used by shootable character
attachments such as Helghast helmets. Skinned destructibility parts continue
to use their armature modifier. The later gameplay transition that detaches a
part and enables dynamic physics is not simulated.

### Humanoid body variants

The supported `HumanoidResource` and `SoldierResource` profile stores the
visible body separately from the base `ModelResource`. The base model's mesh
reference can legitimately be null; the body then comes from the
`BodyVariants` array of `ModelPartResource` references.

The RTTI-backed allocation profile gives each `HumanoidBodyVariant` a 28-byte
allocation unit. The serialized array candidate is accepted only when:

1. its positive count matches an allocation-derived count and is at most 64;
2. every model reference is non-null and each local reference targets
   `ModelPartResource`;
3. all six eye-translation floats per variant are finite and bounded;
4. the following blood-puddle reference, face flag, facial bone-set string,
   and facial blend time are structurally valid.

No candidate means no body-variant render reference. More than one candidate
is rejected as ambiguous instead of guessing. When several actual variants
are present, Blender currently imports the first/default variant and reports
that selection in the import warnings.

### State-based destructibility

The reflection data in the executable gives the exact layout of
`StateBasedDestructibilityResource`. After the resource prefix, the base class
`DestructibilityResource` stores:

| Encoding | Field |
|---|---|
| `bool` | Invulnerable |
| `f32[2]` | Maximum and initial health |
| references | Initial states |
| references | Factions that cannot damage the object |
| `bool[2]` | Can only be damaged by the player; remove when dead |
| `f32` | Removal delay |
| `bool` | Kill children |
| `i32` | Damage type for children |
| `f32[4]` | Life time, damage tick time, damage per tick, self-destruct health |
| strings | Bones whose position is locked |
| `bool` | Use the old explosion behavior |
| `f32[3]` | Fall-damage, explosion, and light range |
| string | Target signal |
| `f32[7]` | Limits for received and applied damage and impulses |
| `bool[9]` | Accepted damage types |

"References" and "strings" are arrays with a compact count.

The compact part count follows. Each part stores:

| Encoding | Field |
|---|---|
| `i32` | Part ID |
| `bool` | Enabled |
| `f32[2]` | Health and entity-damage multiplier |
| array of `i32`, `f32` | Parts that receive passed-on damage, with a factor |
| string | Bone name |
| `i32` | Humanoid hit location |
| `f32[16]` | Local matrix |
| reference | Random local matrix |
| reference | Initial `DestructibilityPartStateResource` |
| `bool` | Light slot |
| strings | Shader variables that receive the light color |

The constraints, animations, collision mapping, death timeline, default damage
part, and part-mesh replacements that come after the parts are kept as raw
trailing bytes.

All 4,103 destructibility resources in the retail archive follow this layout,
and all 9,971 parts match the counts in the allocation records. Earlier
versions tried three fixed header sizes, which rejected 64 resources.

Blender follows the initial configuration by importing only enabled
part-state model references. Disabled damage fragments, such as blood sheets,
are retained as decoded metadata but are not added to the visible entity.

### Staged creation actions

Three gameplay action records have exact framing:

- `CreateEntityAction`: resource prefix, two retained header bytes, entity
  reference, local 4x4 creation matrix, and trailing bytes;
- `MultiAction`: resource prefix, two retained header bytes, compact action
  count, action references, and trailing bytes;
- `ProbabilityAction`: resource prefix, two retained header bytes, primary
  and secondary action references, primary `f32` probability, and trailing
  bytes.

The importer evaluates an entity's local, acyclic
`ProbabilityAction`/`MultiAction` tree when it resolves entirely to
`CreateEntityAction` leaves. Renderable created entities are imported once
into a hidden, non-rendering destruction-debris collection. Their placement
empties retain the create-action identity, source matrix, and marginal spawn
probability.

For `HGH_Fighter [1945]`, the terminal damage graph produces:

| Branch | Probability |
|---|---:|
| Nose + left wing + right wing | 0.50 |
| Nose + left wing | 0.25 |
| Left wing + right wing | 0.25 |

The left wing therefore has marginal probability 1.0; the nose and right
wing each have marginal probability 0.75. Their source translations are
`(-3.24705, -2.29214, 0.739711)`, `(0, 3.22095, 1.84452)`, and
`(3.24705, -2.29214, 0.739711)` respectively.

This is a static inspection representation. Blender does not execute the
damage timeline, detach the parts, apply impulses, enable smoke or explosion
effects, or simulate their physics.

## Framing versus Blender support

Exact framing means the importer can find the next object without consuming
the wrong bytes and can expose typed fields or bounded raw regions. It does
not imply that a Blender object is created.

Currently:

- `StaticMeshInstance` creates placed environment geometry when its resources
  resolve.
- `EntityPlaceHolder` creates imported props or visible diagnostic empties.
- `OmniLight`, `SpotLight`, and `SunLight` create Blender lights.
- Shader overrides can provide per-instance lightmaps and variables.
- Collision, physics, particles, coronas, zones, portals, cameras, audio,
  scripts, and AI/navigation records remain metadata.

## Known gaps

- Most fixed-size `fields` groups have known framing but unknown member
  semantics, enum values, coordinate units, and flags.
- Direct serializer coverage is profile-locked. An unknown zero-sized type
  cannot be skipped safely and is rejected.
- Level discovery depends on retail manifest naming conventions.
- Complete gameplay dependency graphs and behaviors are not decoded. The
  typed create/multi/probability subset is evaluated only for bounded local
  creation trees.
- Humanoid imports currently select the first/default body variant rather
  than exposing variant selection in the UI.
- Destructible-part detachment, shot-off transitions, and dynamic physics are
  not reproduced; Blender imports the initial bone-attached state or hidden
  staged debris where a supported creation tree is present.
- Only static render placements, mesh-backed entity placeholders, and lights
  have specialized Blender adapters.
- `GameScript` is structurally parsed but not disassembled or executed.
- Path movers, timelines, and scripted flight paths are retained or ignored
  according to their existing metadata support and are not reconstructed.
