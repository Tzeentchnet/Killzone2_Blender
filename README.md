# Killzone 2 Blender importer

Blender 5.2 extension for independently decoded assets from the US retail
release of Killzone 2 (`BCUS98116`, app/disc version `01.01`,
`RTTIBin<1.58>`).

No game asset payloads are included. The extension contains only a derived
retail catalog and dependency lookup index; use it only with data you are
legally entitled to inspect.

## Technical format documentation

Reverse-engineered notes for analysts and technical artists are available in
the [file-format documentation](docs/README.md). The notes cover PSARC, CORE,
geometry, textures, materials, levels, entities, skeletons, and animation, and
explicitly distinguish validated behavior from guesses and unknown fields.

## Current support

| Capability | Status |
|---|---|
| Extracted `.core` files | Supported |
| Static triangle meshes and normalized-position reconstruction | Supported |
| Packed vertex streams, normals, tangents, and UVs | Supported |
| Expanded rest skeletons | Supported |
| ES00 animation fallback poses and parent hierarchy | Supported |
| Compact skinned vertices and three-weight skinning | Supported |
| Packed KZ2 `EA02` rotation, translation, and scale tracks | Supported |
| Blender Actions with native clip timing | Supported for CORE and compatible cached entities |
| Retail 2D texture formats (`RGBA8`, DXT1/3/5, RGBA16F) | Supported |
| Local render-effect graphs and profile-driven preview materials | Supported |
| Named sampler nodes, source color spaces, and 64x1 ramps | Supported |
| Exact HGH/ISA tank normal, packed material, and track color previews | Supported |
| Exact conventional vehicle normals, packed material, and layered color previews | Supported for ten audited retail vehicle roots |
| HGH Fighter packed material, vertex prelighting, and staged destruction debris | Supported for the audited landing-bay fighter |
| Exact character color, alpha, normal, and retained non-color roles | Supported for 109 shaders across 33 audited character roots |
| Packed YUV lightmap reconstruction with separate sun occlusion | Supported |
| Local object references | Supported |
| PSARC catalog/extraction library | Supported in the pure-Python API |
| All 44 retail level direct serializers | Supported with exact framing |
| Recursive big-endian Lua 5.1 `GameScript` structure | Supported, never executed |
| Static map placements and parent transforms | Supported |
| Entity placeholder props and destructible model parts | Supported |
| Derived entity resources, recursive child models, and animated helper attachments | Supported for the validated retail profile |
| Model-proxy targets and controller parameter mappings | Supported as entity metadata |
| Bundled retail entity catalog, persistent source selection, and sidebar import | Supported |
| Campaign/MP map hierarchy and direct PSARC level import | Supported |
| Complete-map and individual-section collections | Supported |
| Dedicated skybox geometry in level manifests | Supported |
| Cached skinned entities with armatures and weights | Supported |
| Blender-correct Z-up map orientation | Supported |
| LOD, multi-mesh, and switch wrappers | Supported |
| Per-instance lightmap textures and `LMUVShift` | Supported |
| Exact-ID external textures, buffers, effects, and shaders | Supported with a source PSARC |
| Cubemap parsing and face/mip preservation | Supported in the pure-Python API |
| Cubemap conversion to Blender environments | Not yet mapped |
| Gameplay entities, collision, particles, lights, zones, and AI records | Parsed as typed metadata; not all have Blender adapters |
| Scalar/user animation channels | Parsed and reported, not mapped |

## Install

1. Build or download `io_scene_killzone2-<version>.zip`.
2. In Blender 5.2, open **Edit > Preferences > Get Extensions**.
3. Use **Install from Disk** and select the ZIP.
4. Enable **Killzone 2 Asset Importer** if Blender does not enable it
   automatically.

To build the ZIP from this repository:

```powershell
python .\tools\build_extension.py
```

The build is written to `.\dist\io_scene_killzone2-<version>.zip`, using the
version declared in `blender_manifest.toml`.

## Import

Open **3D View > Sidebar > KZ2 Tools** for the extension's dedicated menu.
The sidebar can still launch the extracted CORE file picker. It also provides
complete level, individual section, and cached entity import directly from
`data_ps3.psarc` or a decrypted retail ISO. Each sidebar section is
collapsible.

Extracted `.core` files can also be imported by dragging them from a file
manager into the 3D Viewport or Outliner, which opens the import options as a
dialog. **File > Import > Killzone 2 CORE** accepts several files at once;
each file is imported into its own collection.

![KZ2 Tools sidebar with extracted CORE, level, and cached entity import controls](docs/images/Blender_KZ2_Menu.png)

To select the retail data source and import cached assets and maps:

1. Open the KZ2 Tools sidebar and choose **Settings**.
2. Select either the matching authorized retail `data_ps3.psarc` or a
   decrypted retail ISO containing `PS3_GAME/USRDIR/data_ps3.psarc`.
   The bundled catalog activates immediately; no initial archive scan is
   required.
   **Import Fake Shadow Meshes** is disabled by default in the same
   preferences panel. Enable it only to preserve the game's low-poly vehicle
   shadow volumes instead of using Blender's native shadows alone.
3. Use **Import Complete Level** to choose Campaign or Multiplayer, select a
   map and section, then choose **Import Entire Map** or **Import Section**.
4. To import one entity instead, choose a category, optionally search by asset
   name or source map, select a result, and choose **Import Entity**.

The selected PSARC or ISO and active catalog are also written to Blender's
user configuration directory. They are restored after **File > New**, after
opening another `.blend`, and on the next Blender launch without relying on
the current scene or manually saved Blender preferences. Use **Scan / Rescan
Assets and Maps** only for an unrecognized archive or to rebuild its cache.

The level browser contains all 10 campaign levels and all 8 retail multiplayer
maps. Campaign entries expose the exact `LevelSection` hierarchy and enabled
lumps from the optimized root manifest rather than grouping files only by path
name. Whole-map imports deduplicate COREs shared by multiple sections and put
them in a **Shared** child collection. Section-specific geometry is placed in
named child collections. The **Skybox Geometry** option is enabled by default
and includes dedicated skybox COREs such as the Corinth River/The New Sun and
The Cruiser skies.

Level imports include supported direct `StaticMeshInstance` environment
placements and mesh-backed `EntityPlaceHolder` props. Materials and textures,
entity props, skybox geometry, UV flipping, and scale can be controlled in the
sidebar. Gameplay scripts are never executed, and parsed collision, lights,
particles, zones, audio, and AI metadata do not yet all have Blender object
adapters. Entity props use shared collection templates during level imports,
so repeated placements keep independent transforms and source metadata without
duplicating the full Blender object hierarchy. Identical static-placement
material overrides also share one material datablock across map sections while
retaining object-linked attribution for each placement. A repeated
`StaticMeshInstance` with identical geometry, wrapper transforms, visibility,
and resolved override materials is promoted to a shared collection template
when its second placement is encountered; unique environment pieces remain
directly editable objects.

![Imported Killzone 2 level geometry and props with decoded materials and textures](docs/images/Blender_KZ2_MapImport.png)

*Imported level geometry with placed props and preview materials.*

The cached-entity browser groups results into maps/environment, characters,
vehicles, weapons, props, and other assets. It displays 12 results per page
with first, previous, next, and last-page controls. Duplicate names include a
compact source map/section label so map-local variants remain distinguishable.

![Rigged Killzone 2 vehicle imported as a cached entity](docs/images/Blender_KZ2_RiggedModels.png)

*A cached rigged entity imported with its material preview.*

> [!WARNING]
> A manual scan of an unrecognized archive may take several minutes because it
> contains thousands of CORE entries. Expect it to take longer when the PSARC
> or ISO is on an external USB drive. Later entity selection uses the persisted
> cache and does not repeat the scan unless you explicitly rescan or the data
> source changes.


Complete levels can contain hundreds of megabytes of optimized CORE data and
thousands of placements, so an entire-map import can take several minutes.
Import one section first when validating settings. The importer opens the
PSARC once, reuses the persistent SQLite dependency resolver and mesh-template
caches, imports each physical CORE only once even when multiple sections
reference it, and uses Blender 5.2's bundled NumPy for bulk mesh and corner
attribute creation. Optional preview textures that cannot be parsed are
reported as warnings without discarding valid map geometry.


### Cached entity animations

When **Animations** is enabled, a cached entity import creates Actions for
EA02 clips whose `SkeletonAnimationBoneMap` exactly matches one imported
armature. Actions use the game animation-state name when available and have a
fake user so inactive clips remain in the `.blend` file.

Child resources are imported recursively. Helper- or bone-attached child
placements follow the owning armature while child armatures keep their own
compatible Actions. This includes the left and right gun resources on
`HGH_Dropship`. Humanoid imports use the first/default body variant, include
only enabled destructibility parts, and bind parts such as heads to the same
armature as the body when they share its skeleton. Static keyframed
destructibility parts with a bone name, including shootable Helghast helmets,
are bone-parented with their part and state offset matrices so they follow
animation until the point where the game would detach them. Unnamed rigid
parts are attached to the nearest rest joint that is actually weighted by a
sibling skinned mesh; the inferred parent is recorded on the Blender object.

Action discovery is limited to animation resources in the selected entity's
own CORE. An externally resolved shared skeleton can still rig the entity, but
animations from an unrelated CORE that happens to define the same skeleton
are not imported.

`HGH_Tank [8393]` contains two relevant rigs. `Skeleton_11070` is the
131-joint combined tank/occupant rig and has 21 compatible clips: ten animate
only vehicle joints, six animate vehicle motion plus the occupant root/camera
joints, four are non-varying poses, and one is the mixed hatch/character
interaction clip. `Skeleton_11067` is the 102-joint rig used by the mounted
LMG child and has 19 compatible interaction clips. Imported Actions retain
their explicit source-derived frame ranges.

`ISA_Tank [8392]` likewise uses combined rigs. `Skeleton_11068` is the
143-joint tank/occupant rig: its vehicle hierarchy contains the body, turret,
rocket rack and launchers, sensor, guns, tracks, wheels, and tank camera. It
has 36 compatible clips, including 18 that animate vehicle joints and 12
non-varying poses; the other six combine vehicle and character interaction.
The mounted-LMG child owns `Skeleton_90` and 18 Actions. Source parts named
`LeftTrackInitialState` and `RightTrackInitialState` provide meshes `10301`
and `10303`; their `_P00` and `_P01` suffixes identify material primitives,
not damaged states. Explicit destructibility attachments are matched
case-insensitively, so source `Body` parts follow the actual `body` joint.

Exact profiles for both tanks connect their proven base normal maps and
packed specular-power/intensity channels. The track shaders also multiply
their base color by the secondary `UV0` color layer. Chassis detail-normal
maps are identified and labeled but remain unconnected until their
vehicle-specific composition is reproduced exactly; overheat ramps and
emission layers are likewise preserved without a speculative preview.

The same compiled-shader audit now covers representative HGH Dropship, ISA
Intruder, HGH/ISA AAPC, ISA Buggy, ISA Exoskeleton, HGH ATAC, and HGH/ISA
Cruiser materials. Exact profiles connect conventional tangent normals,
proven secondary-color multiplication, and direct packed
specular-power/intensity paths. Detail normals, IBL inputs, response ramps,
and packed channels with mask or response arithmetic remain labeled
Non-Color nodes rather than receiving a misleading generic connection.

`HGH_Fighter [1945]` adds exact skinned and static component profiles. Both
decode `inSampler1.G * 24.5` as specular power and blue as specular
intensity; the intact fighter also adds source `KZ2Color.rgb²` through
Principled emission. Its left wing, nose, and right wing are staged in a
hidden destruction-debris collection at their decoded create-action
transforms. The nested probability graph and MG turret model-proxy mappings
are preserved as metadata. Runtime detachment, physics, timelines, and
scripted flight paths are not executed.

The character audit covers 109 exact shaders used by 33 representative HGH
and ISA character resources. Conventional character normals, hair normals,
base colors, and proven alpha-test inputs receive preview connections.
Detail/wrinkle normals, skin masks and response ramps, packed material data,
IBL inputs, and DXT5nm-style A/G or XY packed normals are labeled and forced
to Non-Color where appropriate, but remain disconnected when their complete
shader arithmetic or channel reconstruction has not been reproduced.

![Playback of an imported full-body EA02 animation in Blender](docs/images/Blender_KZ2_full_body_animation.gif)

*Full-body EA02 animation played from an imported Blender Action.*

For `HGH_Dropship [45]`, the body rig imports these Actions:

- `HGH_Dropship - Hover`
- `HGH_Dropship - Neutral`
- `HGH_Dropship - Approach`
- `HGH_Dropship - Fly Away`

To view one, select the dropship armature (`Skeleton_342`), change a Dope
Sheet editor to **Action Editor**, and select the Action from its dropdown.
The importer now leaves this armature selected at frame 1. The last compatible
imported clip is active immediately after import.


## Pure-Python API

The binary readers do not import `bpy`:

```python
from io_scene_killzone2.kz2_assets import CoreDecoder, CoreFile, Psarc

archive = Psarc.open(r"E:\path\to\data_ps3.psarc")
entry = archive.get("LocalCachePS3/lumps/example.core")
core = CoreFile.from_bytes(archive.read_entry(entry), source=entry.path)
decoder = CoreDecoder(core)
```

Decoded texture payloads can also be accessed without Blender:

```python
from io_scene_killzone2.kz2_assets.model import Texture
from io_scene_killzone2.kz2_assets.textures import decode_texture_surface

for record, texture in decoder.iter_type("Texture"):
    if isinstance(texture, Texture) and texture.texture_type == 0:
        surface = decode_texture_surface(texture)
        print(record.display_id, surface.width, surface.height)
```

## Tests

Synthetic tests contain no copyrighted game payload:

```powershell
python -m unittest discover -s .\tests -v
```

Blender-side builder tests also use synthetic data. They run under Blender's
Python or the `bpy` wheel from PyPI (`pip install bpy==5.2.*`, Python 3.13)
and are skipped otherwise.

Optional private integration tests use the local archive without copying any
asset into this repository:

```powershell
$env:KZ2_PSARC = "E:\path\to\data_ps3.psarc"
python -m unittest .\tests\test_local_archive.py -v
```

Retail Blender end-to-end tests should also use the bundled persistent
resource index, or one created by **Scan / Rescan Assets and Maps**. The entity
tests use it when configured, and the level tests require it. Full discovery
runs a focused retail tier by default: the HGH Dropship, canonical Commando
head/helmet attachment, and every placement record from one multiplayer map,
alongside the fast synthetic tests.

```powershell
$env:KZ2_PSARC = "E:\path\to\data_ps3.psarc"
$env:KZ2_RESOURCE_INDEX = "E:\path\to\resource-index-v3-....sqlite3"
python -m unittest discover -s .\tests -v --durations 0
```

Set `KZ2_EXHAUSTIVE_E2E=1` before the same command to add the ISA Intruder,
static tank, animated Commando, rifle infantry, full multiplayer geometry,
campaign-section, and skybox regressions. Retail tests reset Blender data
between imports so each timing measures one end-to-end asset path rather than
an increasingly populated scene.

### Full retail archive audit

Developers can audit every physical `.core` entry without extracting or
writing game assets:

```powershell
python .\tools\audit_retail_archive.py `
  "E:\path\to\data_ps3.psarc" `
  --output .\kz2-audit.json
```

The deterministic JSON report contains aggregate type, reference, animation,
skinning, framing, and decoder diagnostics. It includes logical asset paths
and object metadata for failures, but no serialized payloads or decoded game
assets. The command exits nonzero if a CORE cannot be framed or a registered
decoder rejects an object. Use `--structure-only` for a faster framing pass,
or omit the positional path after setting `KZ2_PSARC`.

## Known limitations

- Only the `BCUS98116 01.01` / `RTTIBin<1.58>` profile is accepted.
- All 44 confirmed retail level direct classes are framed and retained.
  Static render placements and mesh-backed entity props create visual
  Blender objects. Collision, particles, lights, portals, zones, cameras,
  scripts, and AI/navigation records remain typed metadata for later
  adapters.
- Entity/model render links and state-based destructibility model parts are
  decoded. The audited HGH Fighter additionally stages its create/multi/
  probability-action debris graph and records model-proxy mappings. The full
  selected-section dependency graph and gameplay behavior are not;
  ambiguous exact class/name resources therefore remain visible diagnostic
  empties instead of selecting an arbitrary definition.
- LOD and switch source order, keys, and distances are preserved. Blender
  initially hides non-primary variants because the exact runtime LOD
  comparison, equality behavior, distance origin, and distance unit remain
  unproven.
- Render-effect graphs are preserved, but compiled PS3 shaders are not
  generally translated into equivalent Blender shaders. Proven profiles
  select representative base color and opacity inputs; identified vehicle
  and character profiles additionally connect conventional normals and
  selected layered-color or direct packed-specular paths; the audited New
  Sun sky profiles reproduce their vertex-color, alpha, and eight-texture
  layered composition; and static packed lightmaps are reconstructed.
  Unprofiled normal signs and packed channels, packed A/G or XY normal
  reconstruction, detail-normal composition, response-ramp coordinates,
  unprofiled emissive effects, IBL paths, and mask-modulated packed
  arithmetic remain unconnected until their exact shader behavior is
  validated.
- Cubemap faces and mips are parsed but are not yet converted from the
  game's Y-up face basis to Blender environment images.
- Blend targets, collision shapes, render probes, and gameplay-specific
  direct records are not yet instantiated as specialized Blender data.
- Scalar/user animation channels are not yet mapped to custom properties,
  materials, or shape keys. Clips containing only those channels are skipped.
- `SkeletonAnimationBoneMap` semantics are only partially understood. The
  current importer uses the validated direct Edge joint-index order and
  requires matching metadata when reusing an existing armature.
- Additive and composite animation semantics have not been proven. Decoded
  transform clips are currently applied as absolute local transforms.
- Unknown `EA02` flags,
  [retail interstitial header variants](docs/animation.md#retail-interstitial-header-variants),
  and unsupported format revisions fail closed rather than creating
  incomplete or fabricated Actions.
