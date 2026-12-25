# SPDX-License-Identifier: GPL-2.0-or-later
"""Reference pictures: photos and drawings that stand behind the model while you build over them.

They belong to the scene, so they are saved and can be undone, but they are not models:
nothing here is ever selected with the model or exported.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math
from typing import Any, Mapping
import uuid

Vec3 = tuple[float, float, float]

# The view a picture is made for: its right side, its top, and the way that view looks.
SIDES: dict[str, tuple[Vec3, Vec3, Vec3]] = {
    "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "back": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
    "left": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)),
    "top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    "bottom": ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}
OPPOSITE = {"front": "back", "back": "front", "left": "right", "right": "left", "top": "bottom", "bottom": "top"}
MOST = 32
_SMALLEST, _LARGEST, _FARTHEST = 0.001, 100_000.0, 1_000_000.0
_FIRST_SIZE = 2.0  # meters, about a person


class PictureError(ValueError):
    """A reference picture has a wrong value."""


def _number(value: Any, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PictureError(f"{name} of a reference picture must be a number")
    if not low <= value <= high:
        raise PictureError(f"{name} of a reference picture must be between {low:g} and {high:g}")
    return float(value)


@dataclass(frozen=True)
class ReferencePicture:
    id: str
    name: str
    asset_id: str  # the image itself is kept with the textures of the project
    side: str
    aspect: float  # width divided by height
    center: Vec3
    width: float
    rotation: float = 0.0  # degrees, counterclockwise as seen in its own view
    opacity: float = 0.7
    flipped: bool = False
    visible: bool = True
    locked: bool = False
    in_front: bool = False
    perspective: bool = False  # also shown in the Perspective view

    @property
    def height(self) -> float:
        return self.width / self.aspect

    def checked(self) -> ReferencePicture:
        """Return this picture with clean numbers, or say what is wrong with it."""
        try:
            if str(uuid.UUID(self.id)) != self.id:
                raise ValueError
        except (ValueError, TypeError, AttributeError) as exc:
            raise PictureError("Reference picture ID must be a UUID") from exc
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 256:
            raise PictureError("Reference picture name must contain 1-256 characters")
        if not isinstance(self.asset_id, str) or not self.asset_id or len(self.asset_id) > 256:
            raise PictureError("Reference picture has no image")
        if not isinstance(self.side, str) or self.side not in SIDES:
            raise PictureError(f"Unknown view for a reference picture: {self.side!r}")
        if not isinstance(self.center, (list, tuple)) or len(self.center) != 3:
            raise PictureError("Position of a reference picture must be three numbers")
        if any(type(getattr(self, name)) is not bool
               for name in ("flipped", "visible", "locked", "in_front", "perspective")):
            raise PictureError("Reference picture switches must be on or off")
        aspect = _number(self.aspect, "Form", 1e-4, 1e4)
        width = _number(self.width, "Width", _SMALLEST, _LARGEST)
        _number(width / aspect, "Height", _SMALLEST * 1e-4, _LARGEST * 1e4)
        turned = _number(self.rotation, "Turn", -1e6, 1e6)
        return replace(self, aspect=aspect, width=width,
                       center=tuple(_number(value, "Position", -_FARTHEST, _FARTHEST) for value in self.center),
                       rotation=(turned + 180.0) % 360.0 - 180.0,
                       opacity=_number(self.opacity, "Strength", 0.05, 1.0))

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "center": list(self.center)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ReferencePicture:
        if not isinstance(data, Mapping):
            raise PictureError("Reference picture must be an object")
        known = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        try:
            return cls(**known).checked()
        except TypeError as exc:
            raise PictureError("Reference picture is incomplete") from exc


def _along(point, axis) -> float:
    return sum(a * b for a, b in zip(point, axis))


def axes(picture: ReferencePicture) -> tuple[Vec3, Vec3, Vec3]:
    """The turned right side and top of a picture, and the way its view looks."""
    right, up, away = SIDES[picture.side]
    turn = math.radians(picture.rotation)
    c, s = math.cos(turn), math.sin(turn)
    return (tuple(c * r + s * u for r, u in zip(right, up)), tuple(c * u - s * r for r, u in zip(right, up)), away)


def corners(picture: ReferencePicture) -> tuple[Vec3, ...]:
    """Top left, top right, bottom right and bottom left, as seen in its own view."""
    across, high, _away = axes(picture)
    return tuple(tuple(c + x * picture.width / 2.0 * a + y * picture.height / 2.0 * h
                       for c, a, h in zip(picture.center, across, high))
                 for x, y in ((-1, 1), (1, 1), (1, -1), (-1, -1)))


def shown_in(pictures, view_type: str) -> list[ReferencePicture]:
    """What a view shows. A view without a picture of its own shows the one of the opposite side, mirrored."""
    seen = [picture for picture in pictures if picture.visible]
    if view_type == "perspective":
        return [picture for picture in seen if picture.perspective]
    return ([picture for picture in seen if picture.side == view_type]
            or [picture for picture in seen if picture.side == OPPOSITE.get(view_type)])


def bounds_of(pictures):
    """The box around the pictures themselves, without how far they stand back; ``None`` without any."""
    spots = []
    for picture in pictures:
        away = SIDES[picture.side][2]
        for corner in corners(picture):
            back = _along(corner, away)
            spots.append(tuple(value - back * part for value, part in zip(corner, away)))
    if not spots:
        return None
    return tuple(map(min, zip(*spots))), tuple(map(max, zip(*spots)))


def placed(pictures, side: str, aspect: float, bounds) -> dict[str, Any]:
    """Where a new picture goes: as high as its neighbors or the model, and behind it."""
    if side not in SIDES:
        raise PictureError(f"Unknown view for a reference picture: {side!r}")
    aspect = _number(aspect, "Form", 1e-4, 1e4)
    right, up, away = SIDES[side]
    upright = side not in ("top", "bottom")
    neighbor = next((picture for picture in reversed(list(pictures))
                     if upright and picture.side not in ("top", "bottom")), None)
    low, high = bounds if bounds is not None else ((0.0,) * 3, (0.0,) * 3)
    middle = tuple((a + b) / 2.0 for a, b in zip(low, high))
    size = tuple(b - a for a, b in zip(low, high))
    wide, tall = (sum(value * abs(part) for value, part in zip(size, axis)) for axis in (right, up))
    height, level = max(tall, wide / aspect), _along(middle, up)
    if height < _SMALLEST:
        height = _FIRST_SIZE / max(1.0, aspect)
        level = height / 2.0 if upright else 0.0  # it stands on the floor
    if neighbor is not None:
        height, level = neighbor.height, neighbor.center[2]
    width = min(_LARGEST, max(_SMALLEST, height * aspect))
    back = max(max(_along(low, away), _along(high, away)), width / 2.0)
    across = _along(middle, right)
    return {"center": tuple(r * across + u * level + a * back for r, u, a in zip(right, up, away)), "width": width}


def add(scene, name: str, asset_id: str, side: str, aspect: float, bounds, picture_id: str | None = None):
    if len(scene.reference_pictures) >= MOST:
        raise PictureError(f"A project can hold {MOST} reference pictures")
    picture = ReferencePicture(picture_id or str(uuid.uuid4()), name, asset_id, side, aspect,
                               **placed(scene.reference_pictures.values(), side, aspect, bounds)).checked()
    if picture.id in scene.reference_pictures:
        raise PictureError("Reference picture ID already exists")
    scene.reference_pictures[picture.id] = picture
    return picture


def _find(scene, picture_id: str) -> ReferencePicture:
    try:
        return scene.reference_pictures[picture_id]
    except (KeyError, TypeError) as exc:
        raise PictureError("That reference picture does not exist") from exc


def change(scene, picture_id: str, settings: Mapping[str, Any]) -> ReferencePicture:
    picture = _find(scene, picture_id)
    fixed = {"id", "asset_id", "aspect"}
    if not isinstance(settings, Mapping) or not settings or set(settings) - (set(picture.__dataclass_fields__) - fixed):
        raise PictureError("Unknown setting for a reference picture")
    if picture.locked and settings.get("locked", True) and set(settings) & {"center", "width", "rotation", "side"}:
        raise PictureError(f"{picture.name} is locked. Turn off Lock in Exact Values first")
    scene.reference_pictures[picture_id] = replace(picture, **settings).checked()
    return scene.reference_pictures[picture_id]


def remove(scene, picture_id: str) -> ReferencePicture:
    picture = _find(scene, picture_id)
    del scene.reference_pictures[picture_id]
    return picture
