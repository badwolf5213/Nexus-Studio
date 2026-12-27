# SPDX-License-Identifier: GPL-2.0-or-later
"""Persistent, renderer-independent one-to-four viewport layout state."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Mapping
import uuid


class ViewportError(ValueError):
    """Invalid viewport state or layout request."""


_VIEW_TYPES = frozenset({"top", "bottom", "front", "back", "left", "right", "perspective"})
_PROJECTIONS = frozenset({"orthographic", "perspective"})
_SHADING = frozenset({"wireframe", "solid", "material"})
_VISIBLE_SLOTS = {1: (3,), 2: (1, 3), 3: (0, 1, 3), 4: (0, 1, 2, 3)}


def _finite_vector(value: Any, count: int, name: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != count:
        raise ViewportError(f"{name} must contain {count} numbers")
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) for item in value):
        raise ViewportError(f"{name} values must be finite numbers")
    return tuple(float(item) for item in value)


@dataclass
class ViewportState:
    viewport_id: str
    view_type: str
    projection: str
    target: tuple[float, float, float] = (0.0, 0.0, 0.0)
    distance: float = 20.0
    orbit_degrees: tuple[float, float] = (0.0, 0.0)
    shading: str = "solid"
    grid_visible: bool = True
    overlays_visible: bool = True
    grid_square: float = 1.0  # meters
    xray: bool = False  # see through the models, and click what is behind them

    def validate(self) -> None:
        try:
            uuid.UUID(self.viewport_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ViewportError("Viewport ID must be a UUID") from exc
        if not isinstance(self.view_type, str) or self.view_type not in _VIEW_TYPES:
            raise ViewportError(f"Unsupported viewport type: {self.view_type!r}")
        if not isinstance(self.projection, str) or self.projection not in _PROJECTIONS:
            raise ViewportError(f"Unsupported viewport projection: {self.projection!r}")
        if not isinstance(self.shading, str) or self.shading not in _SHADING:
            raise ViewportError(f"Unsupported viewport shading: {self.shading!r}")
        _finite_vector(self.target, 3, "Viewport target")
        _finite_vector(self.orbit_degrees, 2, "Viewport orbit")
        if isinstance(self.distance, bool) or not isinstance(self.distance, (int, float)) or not math.isfinite(self.distance) or self.distance <= 0:
            raise ViewportError("Viewport distance must be a finite positive number")
        if any(type(flag) is not bool for flag in (self.grid_visible, self.overlays_visible, self.xray)):
            raise ViewportError("Viewport display flags must be boolean")
        if (isinstance(self.grid_square, bool) or not isinstance(self.grid_square, (int, float))
                or not 0.001 <= self.grid_square <= 1000.0):
            raise ViewportError("Grid squares can be 0.001 to 1000 meters")

    @property
    def see_through(self) -> bool:
        """Whether a click may take points and edges from the back of a model: only where those are drawn."""
        return self.xray or self.shading == "wireframe"

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "id": self.viewport_id,
            "view_type": self.view_type,
            "projection": self.projection,
            "target": list(self.target),
            "distance": float(self.distance),
            "orbit_degrees": list(self.orbit_degrees),
            "shading": self.shading,
            "grid_visible": self.grid_visible,
            "overlays_visible": self.overlays_visible,
            **({"grid_square": float(self.grid_square)} if self.grid_square != 1.0 else {}),
            **({"xray": True} if self.xray else {}),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ViewportState:
        if not isinstance(data, Mapping):
            raise ViewportError("Viewport state must be an object")
        state = cls(
            viewport_id=data.get("id", ""),
            view_type=data.get("view_type", ""),
            projection=data.get("projection", ""),
            target=_finite_vector(data.get("target", (0, 0, 0)), 3, "Viewport target"),
            distance=data.get("distance", 20.0),
            orbit_degrees=_finite_vector(data.get("orbit_degrees", (0, 0)), 2, "Viewport orbit"),
            shading=data.get("shading", "solid"),
            grid_visible=data.get("grid_visible", True),
            overlays_visible=data.get("overlays_visible", True),
            grid_square=data.get("grid_square", 1.0),
            xray=data.get("xray", False),
        )
        state.validate()
        return state


GRID_SQUARES = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)


def grid_lines(view: ViewportState) -> list:
    """The lines of the grid: [(start, end, kind)], with kind "x", "y" or "z" for a world axis, "ten" for
    every tenth line, or "".

    A square always has the size that was chosen, and the lines stay in place in the world: they run
    through its zero point, whichever way the view moves. Far away the grid ends before it gets too dense.
    """
    if not view.grid_visible:
        return []
    square = float(view.grid_square)
    across, along, depth = {"front": (0, 2, 1), "back": (0, 2, 1), "left": (1, 2, 0), "right": (1, 2, 0)}.get(
        view.view_type, (0, 1, 2))
    count = min(100, max(10, math.ceil(view.distance / square)))
    # The floor of the Perspective view is the real floor. Straight on, depth does not show.
    level = 0.0 if view.view_type == "perspective" else view.target[depth]
    middle = {axis: round(view.target[axis] / square) for axis in (across, along)}
    found = []
    for way, other in ((across, along), (along, across)):
        for number in range(middle[other] - count, middle[other] + count + 1):
            ends = []
            for side in (-count, count):
                spot = [0.0, 0.0, 0.0]
                spot[way], spot[other], spot[depth] = (middle[way] + side) * square, number * square, level
                ends.append(tuple(spot))
            found.append((*ends, "xyz"[way] if number == 0 else "ten" if number % 10 == 0 else ""))
    return sorted(found, key=lambda line: ("", "ten").index(line[2]) if line[2] in ("", "ten") else 2)  # axes on top


def _default_view(view_type: str) -> ViewportState:
    projection = "perspective" if view_type == "perspective" else "orthographic"
    return ViewportState(str(uuid.uuid4()), view_type, projection)


@dataclass
class ViewportLayout:
    """Four independently saved views; layout changes only select visible slots."""

    viewports: list[ViewportState] = field(default_factory=lambda: [
        _default_view("top"),
        _default_view("front"),
        _default_view("left"),
        _default_view("perspective"),
    ])
    visible_count: int = 4
    active_viewport_id: str | None = None
    maximized_viewport_id: str | None = None

    def __post_init__(self) -> None:
        if self.active_viewport_id is None and len(self.viewports) == 4:
            self.active_viewport_id = self.viewports[3].viewport_id
        self.validate()

    def validate(self) -> None:
        if len(self.viewports) != 4:
            raise ViewportError("A saved layout must retain all four viewport states")
        if type(self.visible_count) is not int or self.visible_count not in _VISIBLE_SLOTS:
            raise ViewportError("Visible viewport count must be between one and four")
        ids: set[str] = set()
        for state in self.viewports:
            state.validate()
            if state.viewport_id in ids:
                raise ViewportError("Viewport IDs must be unique")
            ids.add(state.viewport_id)
        if not isinstance(self.active_viewport_id, str) or self.active_viewport_id not in ids:
            raise ViewportError("Active viewport does not exist")
        if self.maximized_viewport_id is not None and (
            not isinstance(self.maximized_viewport_id, str) or self.maximized_viewport_id not in ids
        ):
            raise ViewportError("Maximized viewport does not exist")
        visible = set(self.visible_viewport_ids)
        if self.active_viewport_id not in visible:
            raise ViewportError("Active viewport must be visible in the selected layout")
        if self.maximized_viewport_id is not None and self.maximized_viewport_id not in visible:
            raise ViewportError("Only a currently visible viewport can be maximized")

    @property
    def visible_viewport_ids(self) -> tuple[str, ...]:
        selected = tuple(self.viewports[index].viewport_id for index in _VISIBLE_SLOTS[self.visible_count])
        if self.maximized_viewport_id is not None:
            return (self.maximized_viewport_id,)
        return selected

    def set_visible_count(self, count: int) -> None:
        if type(count) is not int or count not in _VISIBLE_SLOTS:
            raise ViewportError("Visible viewport count must be between one and four")
        self.visible_count = count
        self.maximized_viewport_id = None
        visible = self.visible_viewport_ids
        if self.active_viewport_id not in visible:
            self.active_viewport_id = visible[0]

    def set_active(self, viewport_id: str) -> None:
        if viewport_id not in {state.viewport_id for state in self.viewports}:
            raise ViewportError(f"Unknown viewport: {viewport_id}")
        if viewport_id not in self.visible_viewport_ids:
            raise ViewportError("Cannot activate a hidden viewport")
        self.active_viewport_id = viewport_id

    def maximize(self, viewport_id: str | None = None) -> None:
        target = viewport_id or self.active_viewport_id
        if target is None or target not in self.visible_viewport_ids:
            raise ViewportError("Choose a visible viewport to maximize")
        self.active_viewport_id = target
        self.maximized_viewport_id = target

    def restore_layout(self) -> None:
        self.maximized_viewport_id = None

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "schema_version": 1,
            "visible_count": self.visible_count,
            "active_viewport_id": self.active_viewport_id,
            "maximized_viewport_id": self.maximized_viewport_id,
            "viewports": [state.to_dict() for state in self.viewports],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ViewportLayout:
        if not isinstance(data, Mapping) or type(data.get("schema_version")) is not int or data.get("schema_version") != 1:
            raise ViewportError("Unsupported viewport layout schema")
        raw_states = data.get("viewports")
        if not isinstance(raw_states, list):
            raise ViewportError("Viewport states must be a list")
        layout = cls(
            viewports=[ViewportState.from_dict(state) for state in raw_states],
            visible_count=data.get("visible_count", 4),
            active_viewport_id=data.get("active_viewport_id"),
            maximized_viewport_id=data.get("maximized_viewport_id"),
        )
        return layout
