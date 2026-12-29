"""Entity and model-resource decoders used by level placements."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from .binary import BinaryReader
from .errors import Kz2AssetError
from .geometry import read_resource_prefix
from .model import (
    AttachmentMover,
    CreateEntityAction,
    DestructibilityPartState,
    EntityResource,
    Matrix4,
    ModelPart,
    ModelProxy,
    ModelResource,
    MultiAction,
    ProbabilityAction,
    StateBasedDestructibility,
)

if TYPE_CHECKING:
    from .core import CoreObject, CoreReference
    from .decoder import CoreDecoder


HUMANOID_BODY_VARIANT_SIZE = 28
MAX_HUMANOID_BODY_VARIANTS = 64
ACTION_HEADER_SIZE = 2
MODEL_PROXY_HEADER_SIZE = 19
MAX_MODEL_PROXY_MAPPINGS = 256
HUMANOID_ENTITY_TYPES: Final = frozenset(
    {
        "HumanoidResource",
        "SoldierResource",
    }
)

ENTITY_RESOURCE_TYPES: Final = frozenset(
    {
        "ATACResource",
        "AirSupportGrenadeResource",
        "AirVehicleResource",
        "AmmoBoxResource",
        "AmmoEjectorResource",
        "AnimalResource",
        "AnimatedModelEntityResource",
        "ApplyForceEntityResource",
        "AttachableExplosiveResource",
        "AttachableUseLocationResource",
        "BuggyResource",
        "BulletEjectorResource",
        "BulletSystemResource",
        "C4Resource",
        "CameraEntityResource",
        "CaptureAndHoldAreaResource",
        "ContinuousAmmoEjectorResource",
        "ControlledEntityResource",
        "ControlledFollowCameraEntityResource",
        "ControlledVehicleResource",
        "CritterResource",
        "DamageAreaResource",
        "DamageBoxResource",
        "DeathCameraEntityResource",
        "DestructibleSymbolResource",
        "DiscreteAmmoEjectorResource",
        "DoorResource",
        "EffectEntityResource",
        "ElasticVehicleFollowCameraEntityResource",
        "ElectricityEjectorResource",
        "ElectricityEntityResource",
        "ElectricityGrenadeResource",
        "ElectricityGridResource",
        "ElectricityNodeManagerResource",
        "EntityResource",
        "ExoSkeletonResource",
        "ExplosionResource",
        "ExplosiveLocationResource",
        "FirstPersonCameraEntityResource",
        "FirstPersonDeathCameraEntityResource",
        "FlameThrowerEjectorResource",
        "FlyoverCameraEntityResource",
        "FlyoverDeathCameraEntityResource",
        "FollowCameraEntityResource",
        "GrenadeEjectorResource",
        "GrenadeResource",
        "HealthPickUpResource",
        "HumanoidResource",
        "InteractiveEntityResource",
        "InventoryAirSupportResource",
        "InventoryAmmoEjectorResource",
        "InventoryBoostAbilityResource",
        "InventoryC4Resource",
        "InventoryCollectableResource",
        "InventoryDetonatorResource",
        "InventoryDisguiseAbilityResource",
        "InventoryEntityPickUpResource",
        "InventoryEntityResource",
        "InventoryGravityGunResource",
        "InventoryGrenadeResource",
        "InventoryHealAbilityResource",
        "InventoryHealthResource",
        "InventoryPlaceableResource",
        "InventoryPortableSpawnGrenadeResource",
        "InventoryReviveAbilityResource",
        "InventoryRocketLauncherResource",
        "InventorySpotAndMarkAbilityResource",
        "InventoryThrowablePickUpResource",
        "InventoryThrowableResource",
        "InventoryTurretResource",
        "InventoryWeaponPickUpResource",
        "InventoryWeaponResource",
        "LadderResource",
        "LandVehicleResource",
        "LeanAndPeekAreaResource",
        "LiftResource",
        "MineResource",
        "MissileSiloResource",
        "MortarStrikeResource",
        "MountableEntityResource",
        "MountedGunResource",
        "PickUpDropEntityResource",
        "PickUpResource",
        "PivotFollowCameraEntityResource",
        "PlaceableResource",
        "PlayAnimationObjectResource",
        "PortableSpawnGrenadeResource",
        "PortableTurretResource",
        "RepairLocationEntityResource",
        "RespawnEntityResource",
        "RewardPickUpResource",
        "RocketResource",
        "ScriptedPickUpResource",
        "ScriptedWeaponResource",
        "SearchAndRetrieveBaseResource",
        "SearchAndRetrieveObjectResource",
        "SentryBotResource",
        "SequenceCameraEntityResource",
        "SequenceResource",
        "ShotGunEjectorResource",
        "SignalGrenadeResource",
        "SoldierResource",
        "SpawnAreaResource",
        "SpearResource",
        "SpectatorCameraEntityResource",
        "SpiderMineResource",
        "StaticModelEntityResource",
        "SwitchResource",
        "TankResource",
        "ThrowableResource",
        "TurretResource",
        "UniquePickUpResource",
        "UnlockableFeaturePickUpResource",
        "ValveResource",
        "VehicleInternalCameraEntityResource",
        "VehicleRocketLauncherResource",
        "VehicleWeaponPickUpResource",
        "VehicleWeaponResource",
        "WeaponPickUpResource",
    }
)

ATTACHMENT_MOVER_TYPES: Final = frozenset(
    {
        "AttachPhysicsRagdollToBoneMoverResource",
        "AttachToBoneMoverResource",
        "AttachToHelperMoverResource",
    }
)


def parse_entity_resource(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> EntityResource:
    prefix = read_resource_prefix(decoder, reader)
    animator = decoder.core.read_reference(reader)
    lockable = reader.u8()
    mover = decoder.core.read_reference(reader)
    model = decoder.core.read_reference(reader)
    destructibility = decoder.core.read_reference(reader)
    child_count = reader.count("child-entity count")
    child_entities = tuple(
        decoder.core.read_reference(reader) for _ in range(child_count)
    )
    trailing = reader.read(reader.remaining)
    return EntityResource(
        prefix=prefix,
        animator=animator,
        lockable=lockable,
        mover=mover,
        model=model,
        destructibility=destructibility,
        child_entities=child_entities,
        body_variants=(
            _humanoid_body_variant_references(
                decoder,
                obj,
                trailing,
            )
            if obj.type_name in HUMANOID_ENTITY_TYPES
            else ()
        ),
        trailing=trailing,
    )


def parse_attachment_mover(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> AttachmentMover:
    prefix = read_resource_prefix(decoder, reader)
    local_matrix = _read_matrix4(reader)
    post_local_matrix = _read_matrix4(reader)
    align_to_world = reader.u8()
    target_kind = (
        "helper"
        if obj.type_name == "AttachToHelperMoverResource"
        else "bone"
    )
    target_name = decoder.core.read_string_index(reader, "String")
    return AttachmentMover(
        prefix=prefix,
        local_matrix=local_matrix,
        post_local_matrix=post_local_matrix,
        align_to_world=align_to_world,
        target_kind=target_kind,
        target_name=target_name,
        trailing=reader.read(reader.remaining),
    )


def parse_model_resource(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> ModelResource:
    prefix = read_resource_prefix(decoder, reader)
    mesh = decoder.core.read_reference(reader)
    return ModelResource(prefix, mesh, reader.read(reader.remaining))


def parse_model_proxy(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> ModelProxy:
    prefix = read_resource_prefix(decoder, reader)
    header = reader.read(MODEL_PROXY_HEADER_SIZE)
    target_model = decoder.core.read_reference(reader)
    mapping_count = reader.u16()
    if mapping_count > MAX_MODEL_PROXY_MAPPINGS:
        reader.fail(
            "invalid model-proxy parameter mapping count",
            expected=f"at most {MAX_MODEL_PROXY_MAPPINGS}",
            observed=mapping_count,
        )
    parameter_mappings = tuple(
        (
            decoder.core.read_string_index(reader, "String"),
            decoder.core.read_string_index(reader, "String"),
        )
        for _ in range(mapping_count)
    )
    return ModelProxy(
        prefix=prefix,
        header=header,
        target_model=target_model,
        parameter_mappings=parameter_mappings,
        trailing=reader.read(reader.remaining),
    )


def parse_create_entity_action(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> CreateEntityAction:
    prefix = read_resource_prefix(decoder, reader)
    header = reader.read(ACTION_HEADER_SIZE)
    entity = decoder.core.read_reference(reader)
    local_matrix = _read_matrix4(reader)
    if not all(
        math.isfinite(value)
        for row in local_matrix
        for value in row
    ):
        reader.fail("non-finite create-entity action matrix")
    return CreateEntityAction(
        prefix=prefix,
        header=header,
        entity=entity,
        local_matrix=local_matrix,
        trailing=reader.read(reader.remaining),
    )


def parse_multi_action(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> MultiAction:
    prefix = read_resource_prefix(decoder, reader)
    header = reader.read(ACTION_HEADER_SIZE)
    action_count = reader.count("multi-action count")
    actions = tuple(
        decoder.core.read_reference(reader)
        for _ in range(action_count)
    )
    return MultiAction(
        prefix=prefix,
        header=header,
        actions=actions,
        trailing=reader.read(reader.remaining),
    )


def parse_probability_action(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> ProbabilityAction:
    prefix = read_resource_prefix(decoder, reader)
    header = reader.read(ACTION_HEADER_SIZE)
    primary_action = decoder.core.read_reference(reader)
    secondary_action = decoder.core.read_reference(reader)
    primary_probability = reader.f32()
    if (
        not math.isfinite(primary_probability)
        or not 0.0 <= primary_probability <= 1.0
    ):
        reader.fail(
            "invalid probability-action weight",
            expected="0..1",
            observed=primary_probability,
        )
    return ProbabilityAction(
        prefix=prefix,
        header=header,
        primary_action=primary_action,
        secondary_action=secondary_action,
        primary_probability=primary_probability,
        trailing=reader.read(reader.remaining),
    )


def parse_model_part(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> ModelPart:
    prefix = read_resource_prefix(decoder, reader)
    mesh = decoder.core.read_reference(reader)
    return ModelPart(prefix, mesh, reader.read(reader.remaining))


def parse_destructibility_part_state(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> DestructibilityPartState:
    prefix = read_resource_prefix(decoder, reader)
    model_part = decoder.core.read_reference(reader)
    header_start = reader.position
    reader.f32()
    reader.f32()
    reaction_count = reader.count("destructibility hit-reaction count")
    for _ in range(reaction_count):
        for _ in range(8):
            flag = reader.u8()
            if flag not in (0, 1):
                reader.fail(
                    "invalid destructibility hit-reaction flag",
                    observed=flag,
                )
        reader.f32()
        decoder.core.read_reference(reader)
        decoder.core.read_reference(reader)
    header = reader.data[header_start : reader.position].tobytes()
    offset_matrix = _read_matrix4(reader)
    has_lock_position = reader.u8()
    if has_lock_position not in (0, 1):
        reader.fail(
            "invalid destructibility lock-position flag",
            observed=has_lock_position,
        )
    return DestructibilityPartState(
        prefix=prefix,
        model_part=model_part,
        header=header,
        offset_matrix=offset_matrix,
        has_lock_position=bool(has_lock_position),
        trailing=reader.read(reader.remaining),
    )


def parse_state_based_destructibility(
    decoder: CoreDecoder,
    obj: CoreObject,
    reader: BinaryReader,
) -> StateBasedDestructibility:
    prefix = read_resource_prefix(decoder, reader)
    body_start = reader.position
    _skip_destructibility_header(decoder, reader)
    header = reader.data[body_start : reader.position].tobytes()
    part_states = []
    part_ids = []
    part_enabled = []
    part_bone_names = []
    part_local_matrices = []
    part_fields = []
    for _ in range(reader.count("destructibility part count")):
        fields_start = reader.position
        part_id, enabled, bone_name, local_matrix = (
            _parse_destructibility_part_fields(decoder, reader)
        )
        state_start = reader.position
        state = decoder.core.read_reference(reader)
        if (
            state.local_index is not None
            and decoder.core.objects[state.local_index].type_name
            != "DestructibilityPartStateResource"
        ):
            reader.fail(
                "destructibility part does not start with a part state",
                offset=state_start,
                observed=decoder.core.objects[state.local_index].type_name,
            )
        state_end = reader.position
        _read_flag(reader, "destructibility light-slot flag")
        for _ in range(reader.count("light shader-variable count")):
            decoder.core.read_string_index(reader, "String")
        part_states.append(state)
        part_ids.append(part_id)
        part_enabled.append(enabled)
        part_bone_names.append(bone_name)
        part_local_matrices.append(local_matrix)
        part_fields.append(
            (
                reader.data[fields_start:state_start].tobytes(),
                reader.data[state_end : reader.position].tobytes(),
            )
        )
    return StateBasedDestructibility(
        prefix=prefix,
        header=header,
        part_states=tuple(part_states),
        part_ids=tuple(part_ids),
        part_enabled=tuple(part_enabled),
        part_bone_names=tuple(part_bone_names),
        part_local_matrices=tuple(part_local_matrices),
        part_fields=tuple(part_fields),
        trailing=reader.read(reader.remaining),
    )


def _skip_destructibility_header(
    decoder: CoreDecoder,
    reader: BinaryReader,
) -> None:
    """Walk the fields of the ``DestructibilityResource`` base class."""

    core = decoder.core
    _read_flag(reader, "invulnerable flag")
    reader.skip(8)  # maximum and initial health
    for _ in range(reader.count("initial destructibility-state count")):
        core.read_reference(reader)
    for _ in range(reader.count("invulnerable-to-faction count")):
        core.read_reference(reader)
    _read_flag(reader, "only-damaged-by-player flag")
    _read_flag(reader, "remove-when-dead flag")
    reader.skip(4)  # removal delay
    _read_flag(reader, "kill-children flag")
    # Child damage type, life time, damage tick time, damage per tick and the
    # health at which the entity destroys itself.
    reader.skip(20)
    for _ in range(reader.count("lock-position bone count")):
        core.read_string_index(reader, "String")
    _read_flag(reader, "old-explosion flag")
    reader.skip(12)  # fall-damage, explosion and light range
    core.read_string_index(reader, "String")  # target signal
    reader.skip(28)  # received and applied damage and impulse limits
    for _ in range(9):
        _read_flag(reader, "accepted damage-type flag")


def _read_flag(reader: BinaryReader, label: str) -> bool:
    offset = reader.position
    value = reader.u8()
    if value > 1:
        reader.fail(f"invalid {label}", offset=offset, expected="0 or 1", observed=value)
    return bool(value)


def _read_matrix4(reader: BinaryReader) -> Matrix4:
    return (
        (reader.f32(), reader.f32(), reader.f32(), reader.f32()),
        (reader.f32(), reader.f32(), reader.f32(), reader.f32()),
        (reader.f32(), reader.f32(), reader.f32(), reader.f32()),
        (reader.f32(), reader.f32(), reader.f32(), reader.f32()),
    )


def _parse_destructibility_part_fields(
    decoder: CoreDecoder,
    reader: BinaryReader,
) -> tuple[int, bool, str, Matrix4]:
    part_id = reader.i32()
    enabled = _read_flag(reader, "destructibility enabled flag")
    reader.f32()
    reader.f32()
    damage_pass_count = reader.count("damage-pass-on count")
    for _ in range(damage_pass_count):
        reader.i32()
        reader.f32()
    bone_name = decoder.core.read_string_index(reader, "String")
    reader.i32()
    local_matrix = _read_matrix4(reader)
    decoder.core.read_reference(reader)
    if not all(
        math.isfinite(value)
        for row in local_matrix
        for value in row
    ):
        reader.fail("non-finite destructibility part matrix")
    return part_id, enabled, bone_name, local_matrix


def _humanoid_body_variant_references(
    decoder: CoreDecoder,
    obj: CoreObject,
    trailing: bytes,
) -> tuple[CoreReference, ...]:
    expected_counts = {
        record.fields[0] // HUMANOID_BODY_VARIANT_SIZE
        for record in obj.allocation_lists[0]
        if record.fields[0] > 0
        and record.fields[0] % HUMANOID_BODY_VARIANT_SIZE == 0
        and record.fields[0] // HUMANOID_BODY_VARIANT_SIZE
        <= MAX_HUMANOID_BODY_VARIANTS
    }
    if not expected_counts:
        return ()

    candidates = []
    for offset in range(len(trailing)):
        probe = BinaryReader.from_bytes(
            trailing,
            source=(
                f"{decoder.core.source}: object {obj.index} "
                f"{obj.type_name} body variants"
            ),
        )
        probe.seek(offset)
        try:
            count = probe.count(
                "humanoid body-variant count",
                maximum=MAX_HUMANOID_BODY_VARIANTS,
            )
            if not count or count not in expected_counts:
                continue
            references = []
            for _ in range(count):
                reference = decoder.core.read_reference(probe)
                if reference.is_null or (
                    reference.local_index is not None
                    and decoder.core.objects[
                        reference.local_index
                    ].type_name
                    != "ModelPartResource"
                ):
                    raise ValueError("invalid humanoid body model part")
                eye_translations = tuple(probe.f32() for _ in range(6))
                if not all(
                    math.isfinite(value) and abs(value) <= 100.0
                    for value in eye_translations
                ):
                    raise ValueError("invalid humanoid eye translation")
                references.append(reference)

            blood_puddle = decoder.core.read_reference(probe)
            if (
                blood_puddle.local_index is not None
                and decoder.core.objects[
                    blood_puddle.local_index
                ].type_name
                != "BloodPuddleSettings"
            ):
                raise ValueError("invalid humanoid body-variant context")
            if probe.u8() not in (0, 1):
                raise ValueError("invalid humanoid face flag")
            decoder.core.read_string_index(probe, "String")
            if not math.isfinite(probe.f32()):
                raise ValueError("invalid humanoid facial blend time")
        except (Kz2AssetError, ValueError):
            continue
        candidates.append(tuple(references))

    if len(candidates) > 1:
        probe = BinaryReader.from_bytes(
            trailing,
            source=f"{decoder.core.source}: object {obj.index}",
        )
        probe.fail(
            "humanoid body-variant layout is ambiguous",
            observed=len(candidates),
        )
    return candidates[0] if candidates else ()
