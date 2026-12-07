"""Directed frames for the LTB-DATUM-001 consumers.

A transform sends a point by ``p_out = A · p_in + t``. Translation is in the
destination frame. Points, vectors, and physical lengths are different
objects: a vector ignores translation, and a length needs a similarity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Sequence


MM_PER_INCH = 25.4
_TOLERANCE = 1e-9


class DatumContractError(ValueError):
    """The frame chain or a feature record cannot be resolved."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


class LinearUnits(str, Enum):
    MILLIMETRE = "mm"
    INCH = "inch"


class EvidenceClass(str, Enum):
    SYNTHETIC = "synthetic"
    SOURCE_CANDIDATE = "source_candidate"
    PROVISIONAL = "provisional"
    DRAWING = "drawing"
    COUPON = "coupon"


class FeatureRole(str, Enum):
    FINISHED_OUTSIDE = "finished_outside"
    SOUNDHOLE = "soundhole"
    INSET = "inset"
    HEADSTOCK_OUTLINE = "headstock_outline"
    NUT = "nut"
    TUNER = "tuner"
    FIDUCIAL = "fiducial"


@dataclass(frozen=True)
class Frame:
    frame_id: str
    units: LinearUnits
    origin_name: str
    x_axis: str
    y_axis: str


@dataclass(frozen=True)
class Provenance:
    input_id: str
    revision: str
    locator: str
    feature_role: FeatureRole
    evidence_class: EvidenceClass
    transform_ids: tuple[str, ...]
    validation_stage: str


@dataclass(frozen=True)
class DirectedTransform:
    transform_id: str
    source: Frame
    destination: Frame
    a11: float
    a12: float
    a21: float
    a22: float
    tx: float
    ty: float
    declares_reflection: bool
    applies_unit_conversion: bool

    def determinant(self) -> float:
        return self.a11 * self.a22 - self.a12 * self.a21


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def _finite_result(what: str, *values: float) -> None:
    """Finite inputs can still overflow; refuse a non-finite result."""
    if not all(_finite(value) for value in values):
        raise DatumContractError("nonfinite", f"{what} result")


def _require_finite(transform: DirectedTransform) -> None:
    numbers = (
        transform.a11, transform.a12, transform.a21, transform.a22,
        transform.tx, transform.ty,
    )
    if not all(_finite(number) for number in numbers):
        raise DatumContractError("nonfinite", transform.transform_id)
    if not transform.source.frame_id or not transform.destination.frame_id:
        raise DatumContractError("bad_frame", "a frame id is empty")


def _require_invertible(transform: DirectedTransform) -> float:
    determinant = transform.determinant()
    if not _finite(determinant) or abs(determinant) <= _TOLERANCE:
        raise DatumContractError("singular", transform.transform_id)
    return determinant


def _require_reflection_flag(transform: DirectedTransform, determinant: float) -> None:
    reflected = determinant < 0.0
    if reflected and not transform.declares_reflection:
        raise DatumContractError("undeclared_reflection", transform.transform_id)
    if transform.declares_reflection and not reflected:
        raise DatumContractError("false_reflection", transform.transform_id)


def unit_factor(source: LinearUnits, destination: LinearUnits) -> float:
    if source is destination:
        return 1.0
    if source is LinearUnits.INCH and destination is LinearUnits.MILLIMETRE:
        return MM_PER_INCH
    if source is LinearUnits.MILLIMETRE and destination is LinearUnits.INCH:
        return 1.0 / MM_PER_INCH
    raise DatumContractError("unit_mismatch", f"{source} -> {destination}")


def _require_unit_hop(transform: DirectedTransform, scale: float) -> None:
    units_differ = transform.source.units is not transform.destination.units
    if transform.applies_unit_conversion != units_differ:
        raise DatumContractError("unit_mismatch", transform.transform_id)
    if not transform.applies_unit_conversion:
        return
    expected = unit_factor(transform.source.units, transform.destination.units)
    if abs(scale - expected) > _TOLERANCE * max(1.0, abs(expected)):
        raise DatumContractError("extra_scale", transform.transform_id)


def uniform_scale(transform: DirectedTransform) -> float:
    """Column length of a similarity. Reject a shear or a nonuniform scale."""
    column_x = math.hypot(transform.a11, transform.a21)
    column_y = math.hypot(transform.a12, transform.a22)
    if column_x <= _TOLERANCE or abs(column_x - column_y) > _TOLERANCE * max(1.0, column_x):
        raise DatumContractError("nonuniform", transform.transform_id)
    dot = transform.a11 * transform.a12 + transform.a21 * transform.a22
    if abs(dot) > _TOLERANCE * column_x * column_y:
        raise DatumContractError("nonuniform", transform.transform_id)
    return column_x


def require_valid(transform: DirectedTransform) -> None:
    _require_finite(transform)
    determinant = _require_invertible(transform)
    _require_reflection_flag(transform, determinant)
    scale = uniform_scale(transform) if transform.applies_unit_conversion else None
    if transform.applies_unit_conversion:
        _require_unit_hop(transform, scale if scale is not None else 0.0)
    elif transform.source.units is not transform.destination.units:
        raise DatumContractError("unit_mismatch", transform.transform_id)


def apply_point(transform: DirectedTransform, point: tuple[float, float]) -> tuple[float, float]:
    require_valid(transform)
    x_in, y_in = point
    if not _finite(x_in) or not _finite(y_in):
        raise DatumContractError("nonfinite", "point")
    x_out = transform.a11 * x_in + transform.a12 * y_in + transform.tx
    y_out = transform.a21 * x_in + transform.a22 * y_in + transform.ty
    _finite_result("point", x_out, y_out)
    return (x_out, y_out)


def apply_vector(transform: DirectedTransform, vector: tuple[float, float]) -> tuple[float, float]:
    """A free vector. Translation is not applied."""
    require_valid(transform)
    x_in, y_in = vector
    if not _finite(x_in) or not _finite(y_in):
        raise DatumContractError("nonfinite", "vector")
    x_out = transform.a11 * x_in + transform.a12 * y_in
    y_out = transform.a21 * x_in + transform.a22 * y_in
    _finite_result("vector", x_out, y_out)
    return (x_out, y_out)


def apply_length(transform: DirectedTransform, length: float) -> float:
    require_valid(transform)
    if not _finite(length):
        raise DatumContractError("nonfinite", "length")
    scaled = uniform_scale(transform) * length
    _finite_result("length", scaled)
    return scaled


def transformed_bulge(bulge: float, transform: DirectedTransform) -> float:
    """Bulge is dimensionless. Reflection reverses it. A shear cannot carry it."""
    require_valid(transform)
    uniform_scale(transform)
    if not _finite(bulge):
        raise DatumContractError("nonfinite", "bulge")
    if transform.declares_reflection:
        return -bulge
    return bulge


def _matmul(current: DirectedTransform, nxt: DirectedTransform) -> tuple[float, ...]:
    a11 = nxt.a11 * current.a11 + nxt.a12 * current.a21
    a12 = nxt.a11 * current.a12 + nxt.a12 * current.a22
    a21 = nxt.a21 * current.a11 + nxt.a22 * current.a21
    a22 = nxt.a21 * current.a12 + nxt.a22 * current.a22
    tx = nxt.a11 * current.tx + nxt.a12 * current.ty + nxt.tx
    ty = nxt.a21 * current.tx + nxt.a22 * current.ty + nxt.ty
    return (a11, a12, a21, a22, tx, ty)


def _require_consistent_frames(parts: Sequence[DirectedTransform]) -> None:
    """One frame id names one frame: units, origin, and axes must all agree."""
    seen: dict[str, Frame] = {}
    for part in parts:
        for frame in (part.source, part.destination):
            if seen.setdefault(frame.frame_id, frame) != frame:
                raise DatumContractError("bad_frame", f"frame id {frame.frame_id} reused with other metadata")


def _require_chain(parts: Sequence[DirectedTransform]) -> None:
    if not parts:
        raise DatumContractError("broken_chain", "empty")
    _require_consistent_frames(parts)
    sources: list[str] = []
    conversions = 0
    for index, part in enumerate(parts):
        require_valid(part)
        conversions += int(part.applies_unit_conversion)
        if index and parts[index - 1].destination != part.source:
            raise DatumContractError("broken_chain", part.transform_id)
        if part.destination.frame_id in sources:
            raise DatumContractError("reversed_chain", part.transform_id)
        if part.destination.frame_id == part.source.frame_id and len(parts) > 1:
            raise DatumContractError("reversed_chain", part.transform_id)
        sources.append(part.source.frame_id)
    if conversions > 1:
        raise DatumContractError("double_conversion", "more than one unit hop")


def compose(parts: Sequence[DirectedTransform], transform_id: str) -> DirectedTransform:
    """Compose hops in travel order. The first hop is applied first."""
    _require_chain(parts)
    current = parts[0]
    for nxt in parts[1:]:
        a11, a12, a21, a22, tx, ty = _matmul(current, nxt)
        current = DirectedTransform(
            transform_id=transform_id,
            source=parts[0].source,
            destination=nxt.destination,
            a11=a11, a12=a12, a21=a21, a22=a22, tx=tx, ty=ty,
            declares_reflection=False,
            applies_unit_conversion=False,
        )
    determinant = current.determinant()
    composed = DirectedTransform(
        transform_id=transform_id,
        source=parts[0].source,
        destination=parts[-1].destination,
        a11=current.a11, a12=current.a12, a21=current.a21, a22=current.a22,
        tx=current.tx, ty=current.ty,
        declares_reflection=determinant < 0.0,
        applies_unit_conversion=any(part.applies_unit_conversion for part in parts),
    )
    require_valid(composed)
    return composed


def _linear(
    transform_id: str,
    source: Frame,
    destination: Frame,
    a11: float,
    a12: float,
    a21: float,
    a22: float,
    tx: float,
    ty: float,
    *,
    declares_reflection: bool,
    applies_unit_conversion: bool,
) -> DirectedTransform:
    transform = DirectedTransform(
        transform_id=transform_id,
        source=source,
        destination=destination,
        a11=a11, a12=a12, a21=a21, a22=a22, tx=tx, ty=ty,
        declares_reflection=declares_reflection,
        applies_unit_conversion=applies_unit_conversion,
    )
    require_valid(transform)
    return transform


def identity(frame: Frame, transform_id: str) -> DirectedTransform:
    return _linear(
        transform_id, frame, frame, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0,
        declares_reflection=False, applies_unit_conversion=False,
    )


def translation(
    source: Frame, destination: Frame, tx: float, ty: float, transform_id: str,
) -> DirectedTransform:
    return _linear(
        transform_id, source, destination, 1.0, 0.0, 0.0, 1.0, tx, ty,
        declares_reflection=False, applies_unit_conversion=False,
    )


def rotation(
    source: Frame, destination: Frame, degrees: float, transform_id: str,
) -> DirectedTransform:
    radians = math.radians(degrees)
    cosine = math.cos(radians)
    sine = math.sin(radians)
    return _linear(
        transform_id, source, destination, cosine, -sine, sine, cosine, 0.0, 0.0,
        declares_reflection=False, applies_unit_conversion=False,
    )


def unit_change(source: Frame, destination: Frame, transform_id: str) -> DirectedTransform:
    scale = unit_factor(source.units, destination.units)
    return _linear(
        transform_id, source, destination, scale, 0.0, 0.0, scale, 0.0, 0.0,
        declares_reflection=False, applies_unit_conversion=True,
    )


def reflection_x(source: Frame, destination: Frame, transform_id: str) -> DirectedTransform:
    return _linear(
        transform_id, source, destination, -1.0, 0.0, 0.0, 1.0, 0.0, 0.0,
        declares_reflection=True, applies_unit_conversion=False,
    )
