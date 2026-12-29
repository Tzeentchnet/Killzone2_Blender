"""Recover what a retail material shader does by measuring it.

Killzone 2 fills a deferred G-buffer whose layout is fixed:

=======  ==============================================================
output   contents
=======  ==============================================================
0        albedo in RGB
1        light gathered so far, stored as a square root, in RGB
2        view-space normal X and Y as two half floats in one RGBA8 word
3        motion vector in RG, specular intensity in B, and
         ``log2(specular power) / 10.5`` in A
=======  ==============================================================

The layout is documented by the K2XPC project and is confirmed by the retail
omni-light program, which expands output 3 alpha with ``exp2(10.5 * a)``.

Because the outputs mean the same thing in every shader, a material does not
need a hand-written profile. The shader is evaluated for a set of probe values
in which one texture channel changes at a time, and the measured response shows
which channel drives albedo, normal, intensity or gloss. Every simple model is
then checked against independent random probes; a shader that does not follow
the model is reported as unknown instead of being approximated. Transparent
effects are the exception: drawing smoke or a light beam as a solid sheet is
worse than an estimate, so their opacity and colour fall back to the closest
simple product, which is marked as estimated.

Forward passes write one finished colour. They are run twice, without light and
under a white ambient probe: the first result is what the surface emits, and the
difference is its albedo. The half and quarter resolution passes store the
square root of that colour, like the light in the G-buffer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING, Final

from .shader_program import (
    ATTRIBUTE_PREFIX,
    UnsupportedShaderError,
    as_lanes,
    np,
    parse_shader_object,
    run_fragment_program,
    run_vertex_program,
    shader_name_hash,
    uniform_hash,
)

if TYPE_CHECKING:
    from .shader_program import Discard, Lanes, ShaderProgramPair

LIGHTMAP_SAMPLER: Final = "inSampler_LM"
LIGHT_PROBE_SAMPLER: Final = "LightProbeSampler"
VERTEX_COLOR: Final = "vertex color"
_RAMP: Final = "Ramp"
SPECULAR_POWER_EXPONENT: Final = 10.5

_CHANNELS: Final = "RGBA"
_LOW: Final = 0.25
_MIDDLE: Final = 0.5
_HIGH: Final = 0.75
_RANDOM_LANES: Final = 8
_CLOSEST_FACTORS: Final = 4
_UV_SETS: Final = 3
_UV_STEP: Final = 0.25
_POSITION_STEP: Final = 0.2
_VERTEX_UV: Final = (0.3, 0.6, 0.375, 0.8125)
_CHANGE: Final = 2.0e-3
_FAINT: Final = 1.0e-4
_ATTRIBUTES: Final = {
    "Position": (0.0, 0.0, -2.0, 1.0),
    "Normal": (0.0, 0.0, 1.0, 0.0),
    "Tangent0": (1.0, 0.0, 0.0, 0.0),
    "Binormal0": (0.0, 1.0, 0.0, 0.0),
}
#: Shaders multiply the ambient probe by four, so this is a white irradiance.
_WHITE_PROBE: Final = 0.25
#: Matrix that turns window position and stored depth into view space for soft
#: particles; its name is unknown.
_UNPROJECTION_HASH: Final = 0x8F4F225B
#: View depth of the scene behind the surface, which itself lies at -2. Most
#: particles limit their fade, so a distant scene leaves them unchanged. The
#: others multiply by the distance itself, where one unit is neutral.
_DISTANT_SCENE: Final = -1.0e4
_NEAR_SCENE: Final = -3.0
_UNLIMITED: Final = 100.0
_IDENTITY_MATRICES: Final = (
    "ModelView",
    "ModelViewProj",
    "OldModelViewProj",
    "Model",
    "InvView",
)


@dataclass(frozen=True, slots=True)
class Factor:
    """``offset + scale * source ** exponent`` for a colour or one channel."""

    source: str
    #: ``"RGB"`` when each output follows its own channel, else one of RGBA.
    channel: str
    exponent: int
    offset: float
    scale: float


@dataclass(frozen=True, slots=True)
class ColorProduct:
    """``tint * factor * factor ...`` in linear RGB."""

    tint: tuple[float, float, float]
    factors: tuple[Factor, ...]


@dataclass(frozen=True, slots=True)
class ScalarProduct:
    """``scale * factor * factor ...``, or one minus that."""

    scale: float
    factors: tuple[Factor, ...]
    complement: bool = False


@dataclass(frozen=True, slots=True)
class Cutout:
    """The pixel is drawn where ``mask`` exceeds ``threshold``."""

    mask: ScalarProduct
    threshold: float
    #: Draw where the mask is below the threshold instead.
    keep_below: bool


@dataclass(frozen=True, slots=True)
class NormalMap:
    sampler: str
    #: Channels that hold tangent-space X and Y, plus Z when the shader reads it.
    #: With two channels Z is ``sqrt(1 - x * x - y * y)``.
    channels: str
    #: Slope of the shaded normal per unit of encoded X and Y.
    strength: float
    invert_x: bool
    invert_y: bool


@dataclass(frozen=True, slots=True)
class SamplerCoordinates:
    """Affine map from one stored vertex UV pair to texture coordinates."""

    uv_set: int
    #: ``False`` for the first two components, ``True`` for the last two.
    second_pair: bool
    #: Zero when the coordinates do not depend on the mesh.
    matrix: tuple[tuple[float, float], tuple[float, float]]
    offset: tuple[float, float]
    #: The lookup follows the view or the engine; this is its neutral position.
    estimated: bool = False


@dataclass(frozen=True, slots=True)
class ShaderAnalysis:
    #: Albedo. Black when the shader does not react to light at all.
    base_color: ColorProduct | None
    #: Textures whose RGB reaches the albedo, strongest first. Still filled in
    #: when the shader blends them in a way ``base_color`` cannot express.
    color_sources: tuple[str, ...]
    emission: ColorProduct | None
    opacity: ScalarProduct | None
    #: Material-driven pixel discard, for example on foliage and fences.
    cutout: Cutout | None
    #: Maps that bend the normal, strongest first. Their slopes add up.
    normals: tuple[NormalMap, ...]
    specular_intensity: ScalarProduct | None
    #: ``log2(specular power) / 10.5`` as stored in the G-buffer.
    specular_gloss: ScalarProduct | None
    coordinates: tuple[tuple[str, SamplerCoordinates], ...]
    #: ``opacity`` is only the closest simple product.
    opacity_estimated: bool = False
    #: ``emission`` is only the closest simple product.
    emission_estimated: bool = False

    def coordinates_for(self, sampler: str) -> SamplerCoordinates | None:
        return dict(self.coordinates).get(sampler)


def analyze_shader(
    shader_object: bytes,
    samplers: Sequence[str],
    variables: Mapping[str, Sequence[float]] | None = None,
    *,
    deferred: bool,
    blended: bool,
    square_root: bool = False,
) -> ShaderAnalysis | None:
    """Analyze a shader, or return ``None`` when it cannot be evaluated.

    ``samplers`` are the render-effect sampler names. ``variables`` maps shader
    inputs such as ``inVariable0`` to the values the material supplies.
    ``deferred`` tells that the outputs form the G-buffer, ``blended`` that the
    render state reads the alpha output, and ``square_root`` that a forward pass
    stores the square root of its colour.
    """

    if np is None:
        return None
    values = tuple(
        sorted(
            (name, tuple(float(item) for item in value))
            for name, value in (variables or {}).items()
        )
    )
    return _analyze(
        shader_object,
        tuple(samplers),
        values,
        deferred,
        blended,
        square_root,
    )


@lru_cache(maxsize=2048)
def _analyze(
    shader_object: bytes,
    samplers: tuple[str, ...],
    variables: tuple[tuple[str, tuple[float, ...]], ...],
    deferred: bool,
    blended: bool,
    square_root: bool,
) -> ShaderAnalysis | None:
    try:
        return _Analyzer(
            parse_shader_object(shader_object),
            samplers,
            dict(variables),
            deferred,
            blended,
            square_root,
        ).analyze()
    except UnsupportedShaderError:
        return None


class _Analyzer:
    def __init__(
        self,
        programs: ShaderProgramPair,
        samplers: tuple[str, ...],
        variables: Mapping[str, tuple[float, ...]],
        deferred: bool,
        blended: bool,
        square_root: bool,
    ) -> None:
        self.programs = programs
        self.variables = variables
        self.deferred = deferred
        self.blended = blended
        self.square_root = square_root
        self.samplers = tuple(
            dict.fromkeys(
                name
                for name in samplers
                if name != LIGHTMAP_SAMPLER
                and programs.fragment.sampler_unit(name) is not None
            )
        )
        # Ramps are indexed by lighting terms, so they never hold a surface
        # colour or a normal, but their response still has to be measured.
        self.sources = (*self.samplers, VERTEX_COLOR)
        self.uv_start = 1 + _RANDOM_LANES + 8 * len(self.sources)
        self.position_start = self.uv_start + 4 * _UV_SETS
        self.lanes = self.position_start + 3

    def analyze(self) -> ShaderAnalysis:
        self.values = self._probe_values()
        self.discards: list[Discard] = []
        self.scene_depth = _DISTANT_SCENE
        if not self.deferred:
            finished = self._run(self.values)[0][0]
            if np.nanmax(np.abs(finished), initial=0.0) > _UNLIMITED:
                self.scene_depth = _NEAR_SCENE
        if self.deferred:
            # Tilting the normal changes every view-dependent term, so the
            # channels that do so are held flat while the rest is measured.
            normals, flat = self._normal_maps()
            for sampler, channel, value in flat:
                self.values[sampler][channel] = value
            outputs, coordinates = self._run(self.values)
            albedo = outputs[0][:3]
            with np.errstate(all="ignore"):
                emitted = outputs[1][:3] ** 2
        else:
            normals = self._forward_normal_maps()
            outputs, coordinates = self._run(self.values)
            emitted = self._forward_color(outputs)
            if (
                self.programs.fragment.sampler_unit(LIGHT_PROBE_SAMPLER)
                is None
            ):
                albedo = np.zeros_like(emitted)
            else:
                lit, _ = self._run(self.values, _WHITE_PROBE)
                with np.errstate(all="ignore"):
                    albedo = self._forward_color(lit) - emitted
        color_sources = self._color_sources(albedo)
        if not color_sources and not self.deferred:
            color_sources = self._color_sources(emitted)
        opacity, estimated = (
            self._opacity(outputs[0][3]) if self.blended else (None, False)
        )
        emission, emission_estimated = self._emission(emitted)
        return ShaderAnalysis(
            base_color=self._color_product(albedo),
            color_sources=color_sources,
            emission=emission,
            emission_estimated=emission_estimated,
            opacity=opacity,
            opacity_estimated=estimated,
            cutout=self._cutout(),
            normals=normals,
            specular_intensity=(
                self._scalar_product(outputs[3][2]) if self.deferred else None
            ),
            specular_gloss=(
                self._scalar_product(outputs[3][3]) if self.deferred else None
            ),
            coordinates=tuple(
                (sampler, mapping)
                for sampler in (*self.samplers, LIGHTMAP_SAMPLER)
                if (
                    mapping := self._sampler_coordinates(
                        coordinates.get(uniform_hash(sampler), ()),
                        ramp=_RAMP in sampler,
                    )
                )
                is not None
            ),
        )

    # ------------------------------------------------------------------
    # Probes

    def _probe_values(self) -> dict[str, Lanes]:
        """Lane 0 is neutral; then random lanes; then one channel at a time."""

        random = np.random.default_rng(0x4B5A32)
        values = {}
        for index, source in enumerate(self.sources):
            value = np.full((4, self.lanes), _MIDDLE, dtype=np.float32)
            value[:, 1 : 1 + _RANDOM_LANES] = random.uniform(
                0.1,
                0.95,
                (4, _RANDOM_LANES),
            )
            for channel in range(4):
                low, high = self._channel_lanes(index, channel)
                value[channel, low] = _LOW
                value[channel, high] = _HIGH
            values[source] = value
        return values

    def _channel_lanes(self, source_index: int, channel: int) -> tuple[int, int]:
        start = 1 + _RANDOM_LANES + 8 * source_index + 2 * channel
        return start, start + 1

    def _run(
        self,
        values: Mapping[str, Lanes],
        probe: float = 0.0,
    ) -> tuple[tuple[Lanes, ...], dict[int, list[Lanes]]]:
        lanes = self.lanes
        attributes = {
            shader_name_hash(ATTRIBUTE_PREFIX + name): as_lanes(value, lanes)
            for name, value in _ATTRIBUTES.items()
        }
        position = attributes[
            shader_name_hash(f"{ATTRIBUTE_PREFIX}Position")
        ].copy()
        window = as_lanes((640.0, 360.0, 0.5, 1.0), lanes)
        for axis in range(3):
            position[axis, self.position_start + axis] += _POSITION_STEP
            window[axis, self.position_start + axis] *= 1.0 + _POSITION_STEP
        attributes[shader_name_hash(f"{ATTRIBUTE_PREFIX}Position")] = position
        attributes[shader_name_hash(f"{ATTRIBUTE_PREFIX}VertexColor")] = values[
            VERTEX_COLOR
        ]
        for uv_set in range(_UV_SETS):
            value = as_lanes(_VERTEX_UV, lanes)
            for component in range(4):
                value[component, self.uv_start + 4 * uv_set + component] += _UV_STEP
            attributes[
                shader_name_hash(f"{ATTRIBUTE_PREFIX}UVCoords{uv_set}")
            ] = value

        identity = np.stack([as_lanes(row, lanes) for row in np.eye(4)])
        uniforms = {uniform_hash(name): identity for name in _IDENTITY_MATRICES}
        unprojection = np.zeros((4, 4, lanes), dtype=np.float32)
        unprojection[3, 2] = self.scene_depth
        unprojection[3, 3] = 1.0
        uniforms[_UNPROJECTION_HASH] = unprojection
        for name, value in self.variables.items():
            padded = (*value, 0.0, 0.0, 0.0, 0.0)[:4]
            uniforms[uniform_hash(name)] = as_lanes(padded, lanes)[None]

        unit_names = {
            unit: name_hash for name_hash, unit in self.programs.fragment.samplers
        }
        textures = {uniform_hash(name): values[name] for name in self.samplers}
        textures[uniform_hash(LIGHT_PROBE_SAMPLER)] = as_lanes(
            (probe, probe, probe, probe),
            lanes,
        )
        # Other engine inputs such as reflection cubes and the lightmap stay
        # black, so only the material itself contributes.
        black = np.zeros((4, lanes), dtype=np.float32)
        coordinates: dict[int, list[Lanes]] = {}

        def fetch(unit: int, position: Lanes) -> Lanes:
            name_hash = unit_names.get(unit, -1)
            coordinates.setdefault(name_hash, []).append(position)
            return textures.get(name_hash, black)

        self.discards.clear()
        with np.errstate(all="ignore"):
            vertex_outputs = run_vertex_program(
                self.programs.vertex,
                attributes,
                uniforms,
                lanes,
            )
            varyings = {
                fragment_input: vertex_outputs[vertex_output]
                for fragment_input, vertex_output in _VARYING_SOURCES
                if vertex_output in vertex_outputs
            }
            # Fragment position and a front-facing polygon.
            varyings[0] = window
            varyings[14] = as_lanes((1.0, 1.0, 1.0, 1.0), lanes)
            outputs = run_fragment_program(
                self.programs.fragment,
                varyings,
                uniforms,
                fetch,
                lanes,
                self.discards,
            )
        return outputs, coordinates

    def _forward_color(self, outputs: tuple[Lanes, ...]) -> Lanes:
        color = outputs[0][:3]
        if not self.square_root:
            return color
        with np.errstate(all="ignore"):
            return color**2

    # ------------------------------------------------------------------
    # Models

    def _color_product(self, color: Lanes) -> ColorProduct | None:
        tint, factors = self._product(color)
        return None if tint is None else ColorProduct(tint, factors)

    def _scalar_product(self, scalar: Lanes) -> ScalarProduct | None:
        scale, factors = self._product(scalar[None])
        return None if scale is None else ScalarProduct(scale[0], factors)

    def _emission(self, emitted: Lanes) -> tuple[ColorProduct | None, bool]:
        """Return the emitted colour and whether it is only an estimate."""

        if self.deferred:
            return self._color_product(emitted), False
        # Light beams are so faint that no channel would seem to matter.
        peak = float(np.nanmax(np.abs(emitted[:, : self.uv_start]), initial=0.0))
        gain = 1.0 / peak if _FAINT < peak < 1.0 else 1.0
        estimated = False
        scale, factors = self._product(emitted * gain)
        if scale is None:
            estimated = True
            scale, factors = self._closest_product(emitted * gain)
            if scale is None:
                return None, estimated
        tint = tuple(
            _clean(value) if abs(value) > 0.1 else value
            for value in (float(item) / gain for item in scale)
        )
        return ColorProduct(tint, factors), estimated

    def _opacity(self, alpha: Lanes) -> tuple[ScalarProduct | None, bool]:
        """Return the opacity and whether it is only an estimate."""

        exact = self._scalar_product(alpha)
        if exact is not None:
            return exact, False
        dissolve = self._scalar_product(1.0 - alpha)
        if dissolve is not None:
            return replace(dissolve, complement=True), False
        scale, factors = self._closest_product(alpha[None], limit=1.0)
        return None if scale is None else ScalarProduct(scale[0], factors), True

    def _closest_product(
        self,
        output: Lanes,
        limit: float = float("inf"),
    ) -> tuple[tuple[float, ...] | None, tuple[Factor, ...]]:
        """Add plain or inverted factors while they improve the fit."""

        measured = output[:, : self.uv_start]
        if not np.isfinite(measured).all():
            return None, ()
        measured = np.clip(measured, 0.0, limit)
        remaining = [
            term
            for index in range(len(self.sources))
            for term in self._candidate_factors(output, index)
        ]
        model = np.ones_like(measured)
        scale = measured.mean(axis=1)
        error = float(np.mean((measured - scale[:, None]) ** 2))
        chosen: list[Factor] = []
        while remaining and len(chosen) < _CLOSEST_FACTORS:
            fits = []
            for position, term in enumerate(remaining):
                for factor, value in term:
                    trial = model * value
                    fitted = (trial * measured).sum(axis=1) / (trial**2).sum(axis=1)
                    predicted = np.clip(fitted[:, None] * trial, 0.0, limit)
                    fits.append(
                        (
                            float(np.mean((predicted - measured) ** 2)),
                            len(fits),
                            position,
                            factor,
                            trial,
                            fitted,
                        )
                    )
            smallest, _, position, factor, trial, fitted = min(fits)
            if smallest > 0.8 * error:
                # Another factor has to earn its place.
                break
            error, model, scale = smallest, trial, fitted
            chosen.append(factor)
            del remaining[position]
        return tuple(_clean(value) for value in scale), tuple(chosen)

    def _candidate_factors(
        self,
        output: Lanes,
        source_index: int,
    ) -> list[tuple[tuple[Factor, Lanes], ...]]:
        """List the ways in which a source may scale ``output``."""

        source = self.sources[source_index]
        values = self.values[source][:, : self.uv_start]
        changes = self._channel_changes(output, source_index)
        terms = []
        channels = list(np.flatnonzero((changes > _CHANGE).any(axis=1)))
        if len(output) == 3:
            own = np.diagonal(changes)
            if own.min() > _CHANGE and own.min() >= changes[:3].max() * 0.5:
                terms.append(
                    tuple(
                        (
                            Factor(source, "RGB", exponent, 0.0, 1.0),
                            values[:3] ** exponent,
                        )
                        for exponent in (1, 2)
                    )
                )
                channels = [item for item in channels if item == 3]
        for item in channels:
            name = _CHANNELS[item]
            terms.append(
                (
                    (Factor(source, name, 1, 0.0, 1.0), values[item][None]),
                    (Factor(source, name, 1, 1.0, -1.0), 1.0 - values[item][None]),
                )
            )
        return terms

    def _cutout(self) -> Cutout | None:
        for discard in self.discards:
            reference = discard.reference[: self.uv_start]
            if not np.isfinite(reference).all() or np.ptp(reference) > _CHANGE:
                continue
            mask = self._scalar_product(discard.value)
            if mask is None or not mask.factors:
                # A fade driven by the engine or the view angle.
                continue
            threshold = float(reference[0])
            factor = mask.factors[0]
            if len(mask.factors) > 1 or factor.exponent != 1:
                return Cutout(mask, _clean(threshold), discard.keep_below)
            # Solve for the texture channel itself.
            slope = mask.scale * factor.scale
            return Cutout(
                ScalarProduct(1.0, (replace(factor, offset=0.0, scale=1.0),)),
                _clean((threshold - mask.scale * factor.offset) / slope),
                discard.keep_below != (slope < 0.0),
            )
        return None

    def _color_sources(self, color: Lanes) -> tuple[str, ...]:
        """Rank textures that pass their own RGB through to the output."""

        ranked = []
        for index, source in enumerate(self.samplers):
            change = self._channel_changes(color, index)
            own = float(np.diagonal(change).min())
            if own > _CHANGE and own >= float(change[3].max()):
                ranked.append((own, source))
        ranked.sort(key=lambda item: -item[0])
        return tuple(source for _, source in ranked)

    def _channel_changes(self, output: Lanes, source_index: int) -> Lanes:
        """Absolute change of every output row for each source channel."""

        lanes = [self._channel_lanes(source_index, item) for item in range(4)]
        return np.nan_to_num(
            np.stack(
                [np.abs(output[:, high] - output[:, low]) for low, high in lanes]
            )
        )

    def _product(
        self,
        output: Lanes,
    ) -> tuple[tuple[float, ...] | None, tuple[Factor, ...]]:
        """Fit ``output`` as a constant times independent affine factors."""

        failed = (None, ())
        measured = output[:, : self.uv_start]
        if not np.isfinite(measured).all():
            return failed
        rows = len(output)
        factors: list[Factor] = []
        model = np.ones((rows, self.uv_start), dtype=np.float32)
        for index, source in enumerate(self.sources):
            changes = self._channel_changes(output, index) > _CHANGE
            if not changes.any():
                continue
            colored = (
                rows == 3
                and not changes[3].any()
                and not (changes[:3] & ~np.eye(3, dtype=bool)).any()
            )
            channels = (
                ("RGB",)
                if colored
                else tuple(_CHANNELS[item] for item in range(4) if changes[item].any())
            )
            for channel in channels:
                factor = self._factor(output, index, source, channel)
                if factor is None:
                    return failed
                factors.append(factor)
                model *= self._evaluate(factor, rows)
        if (np.abs(model[:, 0]) < 1.0e-6).any():
            return failed
        scale = measured[:, 0] / model[:, 0]
        if not _matches(model * scale[:, None], measured):
            return failed
        return tuple(_clean(value) for value in scale), tuple(factors)

    def _factor(
        self,
        output: Lanes,
        source_index: int,
        source: str,
        channel: str,
    ) -> Factor | None:
        """Fit one source from three values while the others stay neutral."""

        candidates = []
        for row in range(len(output)):
            item = row if channel == "RGB" else _CHANNELS.index(channel)
            low_lane, high_lane = self._channel_lanes(source_index, item)
            low, middle, high = (
                float(output[row, lane]) for lane in (low_lane, 0, high_lane)
            )
            if abs(high - low) > _CHANGE:
                candidates.append((abs(high - low), low, middle, high))
        if not candidates:
            return None
        _, low, middle, high = max(candidates)
        tolerance = max(1.5e-3, 0.01 * abs(high - low))
        for exponent in (1, 2, 3) if channel == "RGB" else (1, 2, 3, -1):
            x_low, x_middle, x_high = (
                value**exponent for value in (_LOW, _MIDDLE, _HIGH)
            )
            slope = (high - low) / (x_high - x_low)
            offset = low - slope * x_low
            if abs(offset + slope * x_middle - middle) > tolerance:
                continue
            if abs(offset) < 0.01 * abs(slope):
                offset = 0.0
            # Normalize to one at full input, or at zero input for a mask
            # that removes the colour completely when it is white.
            whole = offset + slope
            if abs(whole) < 0.01 * abs(slope):
                whole = offset
            return Factor(
                source=source,
                channel=channel,
                exponent=exponent,
                offset=_clean(offset / whole),
                scale=_clean(slope / whole),
            )
        return None

    def _evaluate(self, factor: Factor, rows: int) -> Lanes:
        value = self.values[factor.source][:, : self.uv_start]
        value = (
            value[:rows]
            if factor.channel == "RGB"
            else value[_CHANNELS.index(factor.channel)][None]
        )
        return factor.offset + factor.scale * value**factor.exponent

    def _forward_normal_maps(self) -> tuple[NormalMap, ...]:
        """Find a map with stored Z in a pass that does not output normals.

        The neutral probe is a vector of length zero for such a map, which
        breaks the whole result until exactly that sampler is held flat.
        """

        outputs, _ = self._run(self.values)
        if np.isfinite(outputs[0][:, 0]).all():
            return ()
        for sampler in self.samplers:
            original = self.values[sampler].copy()
            self.values[sampler][:3] = np.array(
                [[_MIDDLE], [_MIDDLE], [1.0]],
                dtype=np.float32,
            )
            outputs, _ = self._run(self.values)
            if np.isfinite(outputs[0][:, 0]).all():
                return (NormalMap(sampler, "RGB", 1.0, False, False),)
            self.values[sampler] = original
        return ()

    def _slope_responses(self, blue: float) -> Lanes:
        """Change of normal XY / Z per source, axis and texture channel.

        Some shaders read Z from blue, where a neutral 0.5 would be a vector of
        length zero, so blue rests at a positive ``blue`` here instead.
        """

        values = {name: value.copy() for name, value in self.values.items()}
        for index, sampler in enumerate(self.samplers):
            own = self._channel_lanes(index, 2)
            resting = values[sampler][2] == _MIDDLE
            resting[list(own)] = False
            values[sampler][2, resting] = blue
            values[sampler][2, own[0]] = _HIGH
            values[sampler][2, own[1]] = 1.0
        outputs, _ = self._run(values)
        x, y = unpack_view_normal(outputs[2])
        length = np.clip(x * x + y * y, 0.0, 0.999)
        slope = np.stack([x, y]) / np.sqrt(1.0 - length)
        responses = np.zeros((len(self.samplers), 2, 4), dtype=np.float32)
        for index in range(len(self.samplers)):
            for channel in range(4):
                low, high = self._channel_lanes(index, channel)
                responses[index, :, channel] = (slope[:, high] - slope[:, low]) / (
                    _HIGH - _LOW
                )
        return responses

    def _normal_maps(
        self,
    ) -> tuple[tuple[NormalMap, ...], tuple[tuple[str, int, float], ...]]:
        """Find the normal maps and the channel values that flatten them."""

        responses = self._slope_responses(1.0)
        if not np.isfinite(responses).all():
            return (), ()
        reads_z = np.abs(self._slope_responses(_HIGH) - responses)
        normals: list[NormalMap] = []
        flat: list[tuple[str, int, float]] = []
        for index, sampler in enumerate(self.samplers):
            response = responses[index]
            if np.abs(response).max() <= 1.0e-2:
                continue
            flat.extend(
                (sampler, channel, _MIDDLE)
                for channel in (0, 1, 3)
                if np.abs(response[:, channel]).max() > 1.0e-2
            )
            uses_z = bool(np.nan_to_num(reads_z[index], nan=1.0).max() > 0.05)
            if uses_z:
                flat.append((sampler, 2, 1.0))
            x_channel = int(np.abs(response[0]).argmax())
            y_channel = int(np.abs(response[1]).argmax())
            channels = _CHANNELS[x_channel] + _CHANNELS[y_channel]
            if channels not in ("RG", "GA", "AG"):
                continue
            if uses_z:
                channels += "B"
            x_slope = float(response[0, x_channel])
            y_slope = float(response[1, y_channel])
            if min(abs(x_slope), abs(y_slope)) <= 1.0e-2:
                continue
            strength = (abs(x_slope) + abs(y_slope)) / 2.0
            normals.append(
                NormalMap(
                    sampler=sampler,
                    channels=channels,
                    strength=_clean(
                        strength / (_STORED_Z_SLOPE if uses_z else _REBUILT_Z_SLOPE)
                    ),
                    invert_x=x_slope < 0.0,
                    invert_y=y_slope < 0.0,
                )
            )
        normals.sort(key=lambda item: -item.strength)
        return tuple(normals), tuple(flat)

    def _sampler_coordinates(
        self,
        samples: Sequence[Lanes],
        *,
        ramp: bool,
    ) -> SamplerCoordinates | None:
        for coordinates in samples:
            base = coordinates[:2, 0]
            if not np.isfinite(coordinates[:2]).all():
                continue
            if (
                np.abs(
                    coordinates[:2, self.position_start :] - base[:, None]
                ).max()
                > _CHANGE
                or np.abs(coordinates[:2, : self.uv_start] - base[:, None]).max()
                > _CHANGE
            ):
                # Reflection, projection, parallax or a dependent read.
                continue
            jacobian = (
                coordinates[:2, self.uv_start : self.position_start]
                - base[:, None]
            ) / _UV_STEP
            pairs = [
                pair
                for pair in range(2 * _UV_SETS)
                if np.abs(jacobian[:, 2 * pair : 2 * pair + 2]).max() > _CHANGE
            ]
            if len(pairs) > 1:
                continue
            if not pairs:
                return _fixed_coordinates(base)
            pair = pairs[0]
            matrix = jacobian[:, 2 * pair : 2 * pair + 2]
            source = np.array(_VERTEX_UV[2:] if pair % 2 else _VERTEX_UV[:2])
            offset = base - matrix @ source
            return SamplerCoordinates(
                uv_set=pair // 2,
                second_pair=bool(pair % 2),
                matrix=tuple(
                    tuple(_clean(value) for value in row) for row in matrix
                ),
                offset=(_clean(offset[0]), _clean(offset[1])),
            )
        if ramp:
            # Ramps are indexed by a view angle, a fade or an animation.
            for coordinates in samples:
                if np.isfinite(coordinates[:2, 0]).all():
                    return replace(
                        _fixed_coordinates(coordinates[:2, 0]),
                        estimated=True,
                    )
        return None


def _fixed_coordinates(position: Lanes) -> SamplerCoordinates:
    return SamplerCoordinates(
        uv_set=0,
        second_pair=False,
        matrix=((0.0, 0.0), (0.0, 0.0)),
        offset=(_clean(position[0]), _clean(position[1])),
    )


#: Slope that a plain ``xy * 2 - 1`` map produces in the probes when Z is
#: rebuilt from X and Y, and when Z is read from a blue channel of one.
_REBUILT_Z_SLOPE: Final = 2.3094
_STORED_Z_SLOPE: Final = 2.0

#: Fragment input number and the vertex output register that feeds it.
_VARYING_SOURCES: Final = (
    (1, 1),
    (2, 2),
    (3, 5),
    *((4 + index, 7 + index) for index in range(9)),
    (13, 6),
)


def unpack_view_normal(packed: Lanes) -> tuple[Lanes, Lanes]:
    """Read normal X and Y back from G-buffer output 2."""

    stored = np.rint(np.clip(np.nan_to_num(packed), 0.0, 1.0) * 255.0).astype(
        np.uint16
    )
    x = (stored[2] | (stored[1] << 8)).view(np.float16)
    y = (stored[0] | (stored[3] << 8)).view(np.float16)
    return x.astype(np.float32), y.astype(np.float32)


def _matches(predicted: Lanes, measured: Lanes) -> bool:
    tolerance = np.maximum(4.0e-3, 0.015 * np.abs(measured))
    return bool((np.abs(predicted - measured) <= tolerance).all())


def _clean(value: float) -> float:
    nearest = round(float(value) * 1000.0) / 1000.0
    return 0.0 if nearest == 0.0 else nearest
