# SPDX-License-Identifier: GPL-2.0-or-later
"""The garment list shared by ready-made weights and cloth, and the weight rules for each garment."""
from __future__ import annotations

from dataclasses import dataclass

from .scene import SceneError

ANY = "any"

_ZONES = {
    "torso": ("BELLY", "LEFT_HANDLE", "RIGHT_HANDLE", "LOWER_BACK", "CHEST", "LEFT_PEC", "RIGHT_PEC",
              "UPPER_BACK", "NECK", "L_CLAVICLE", "R_CLAVICLE"),
    "hips": ("PELVIS", "BUTT", "BELLY", "LEFT_HANDLE", "RIGHT_HANDLE", "LOWER_BACK"),
    "arms": ("L_UPPER_ARM", "R_UPPER_ARM", "L_LOWER_ARM", "R_LOWER_ARM"),
    "thighs": ("L_UPPER_LEG", "R_UPPER_LEG"),
    "shins": ("L_LOWER_LEG", "R_LOWER_LEG"),
    "feet": ("mAnkleLeft", "mAnkleRight", "L_FOOT", "R_FOOT", "mFootLeft", "mFootRight"),
}
_LEFT_LEG = ("L_UPPER_LEG", "L_LOWER_LEG", "mAnkleLeft", "L_FOOT", "mFootLeft")
_RIGHT_LEG = ("R_UPPER_LEG", "R_LOWER_LEG", "mAnkleRight", "R_FOOT", "mFootRight")


@dataclass(frozen=True)
class Garment:
    label: str
    zones: tuple[str, ...]
    # Cloth: "all" snugs the whole garment, "waist" and "shoulders" hold there and let the rest hang.
    hold: str
    cloth_note: str
    skirt: bool = False

    @property
    def joints(self) -> frozenset[str]:
        return frozenset(name for zone in self.zones for name in _ZONES[zone])


GARMENTS = {
    "shirt": Garment("Shirt", ("torso", "hips", "arms", "thighs"), "shoulders",
                     "rests on the shoulders, and the body and sleeves hang"),
    "bra": Garment("Bra", ("torso",), "all", "fits snugly all over"),
    "underwear": Garment("Underwear", ("hips", "thighs"), "all", "fits snugly all over"),
    "boxers": Garment("Boxers", ("hips", "thighs"), "waist", "snug at the waistband, and the legs hang loose"),
    "socks": Garment("Socks", ("feet", "shins", "thighs"), "all", "fits snugly all over"),
    "shorts": Garment("Shorts", ("hips", "thighs", "shins"), "waist", "snug at the waist, and the legs hang"),
    "pants": Garment("Pants", ("hips", "thighs", "shins"), "waist", "snug at the waist, and the legs hang"),
    "skirt": Garment("Skirt", ("hips", "thighs", "shins"), "waist",
                     "snug at the waist, and the rest hangs around both legs", skirt=True),
}


def garment_details(garment: str) -> Garment:
    if garment not in GARMENTS:
        raise SceneError("Choose a garment from the list")
    return GARMENTS[garment]


def reference_part(reference, keep):
    """Return the body surface limited to the chosen triangles."""
    return {**reference, **{name: reference[name][keep]
                            for name in ("triangles", "corners", "normals", "centers", "radii")}}


def _allowed_triangles(reference, joint_names, allowed):
    share = reference["weights"][:, [name in allowed for name in joint_names]].sum(axis=1)
    return (share[reference["triangles"]] >= 0.5).all(axis=1)


def garment_match(np, points, body: str, garment: str, reference, joint_names, match):
    """Find each point's place on the part of the body this garment covers.

    ``match`` is called as match(points, surface). Leg points are matched to
    their own side, so a trouser leg or sock never follows the other leg.
    Triangle numbers in the result belong to the complete reference body.
    """
    details = garment_details(garment)
    triangle = np.zeros(len(points), dtype=np.int64)
    blend, distance = np.zeros((len(points), 3)), np.zeros(len(points))
    for own_side, other_leg in ((points[:, 1] >= 0.0, _RIGHT_LEG), (points[:, 1] < 0.0, _LEFT_LEG)):
        if not own_side.any():
            continue
        allowed = details.joints if details.skirt else details.joints - set(other_leg)
        kept = np.flatnonzero(_allowed_triangles(reference, joint_names, allowed))
        found, factors, gap = match(points[own_side], reference_part(reference, kept))
        triangle[own_side], blend[own_side], distance[own_side] = kept[found], factors, gap
    return triangle, blend, distance


def check_garment_choice(np, points, garment: str, body_name: str, reference, distance, match):
    """Refuse a garment choice that does not suit where the mesh sits on the body."""
    sample = np.unique(np.linspace(0, len(points) - 1, 300).astype(np.int64))
    whole = match(points[sample], reference)[2]
    wrong = (whole < 0.15) & (distance[sample] > whole + 0.06)
    if wrong.mean() > 0.25:
        label = garment_details(garment).label
        raise SceneError(f"This mesh is not where {label} would sit on {body_name}. "
                         "Choose the garment it really is, or Any clothing")


def _smoothstep(np, value):
    value = np.clip(value, 0.0, 1.0)
    return value * value * (3.0 - 2.0 * value)


def garment_weights(np, weights, points, garment: str, joint_names, hip_height: float, knee_height: float):
    """Keep only the bones this garment should follow; a skirt hangs across both legs."""
    details = garment_details(garment)
    index = {name: number for number, name in enumerate(joint_names)}
    allowed = np.array([name in details.joints for name in joint_names])
    result = np.where(allowed, weights, 0.0)
    side = points[:, 1]
    if details.skirt:
        height = points[:, 2]
        left = _smoothstep(np, (side + 0.09) / 0.18)
        shin = 0.5 * _smoothstep(np, (knee_height + 0.10 - height) / 0.25)
        hips = 0.15 * (1.0 - 2.0 * shin)
        hanging = np.zeros(result.shape)
        hanging[:, index["PELVIS"]] = hips
        for prefix, amount in (("L", left), ("R", 1.0 - left)):
            hanging[:, index[prefix + "_UPPER_LEG"]] = (1.0 - hips) * (1.0 - shin) * amount
            hanging[:, index[prefix + "_LOWER_LEG"]] = (1.0 - hips) * shin * amount
        result /= np.maximum(result.sum(axis=1, keepdims=True), 1e-12)
        loose = _smoothstep(np, (hip_height - 0.02 - height) / 0.16)[:, None]
        result = (1.0 - loose) * result + loose * hanging
    else:
        for names, sign in ((_LEFT_LEG, 1.0), (_RIGHT_LEG, -1.0)):
            columns = [index[name] for name in names]
            result[:, columns] *= np.clip(0.5 + sign * side / 0.03, 0.0, 1.0)[:, None]
    total = result.sum(axis=1, keepdims=True)
    return np.where(total > 1e-6, result / np.maximum(total, 1e-12), weights)
