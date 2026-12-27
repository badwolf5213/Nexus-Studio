# SPDX-License-Identifier: GPL-2.0-or-later
"""Dark and light looks. Dark is the original look; light swaps each color for a warm off-white set."""

from __future__ import annotations

import re
from pathlib import Path

_ICONS = (Path(__file__).resolve().parent / "data" / "light_icons").as_posix()

# Every color used by the desktop style sheet, and its light counterpart.
_LIGHT_STYLE_COLORS = {
    "#111820": "#f4f1ea",  # window background
    "#dce6ed": "#2a333a",  # text
    "#17232d": "#e9e5db",  # toolbar and menus
    "#15222b": "#e9e5db",  # status bar
    "#1b2a34": "#e1ddd1",  # panel titles
    "#22535b": "#bfe0da",  # highlighted menu item
    "#f1fbfc": "#10292c",  # highlighted text
    "#20313c": "#e3dfd4",  # buttons
    "#e4eef3": "#27313a",
    "#304550": "#c3beb0",
    "#29444e": "#d5e8e3",
    "#38b9aa": "#1f8a7e",
    "#176d67": "#9fd3ca",  # pressed or switched on
    "#38c5b3": "#1f8a7e",
    "#263b47": "#cdc8bb",
    "#1a2832": "#e6e2d7",  # tabs
    "#a9bdc8": "#55626a",
    "#5b6f7a": "#a19c8e",
    "#20434a": "#cfe6e1",
    "#35c3b0": "#1f8a7e",
    "#18242d": "#fbf9f4",  # boxes to type in
    "#e0e9ed": "#27313a",
    "#30424c": "#c9c4b7",
    "#8ccbc5": "#1c655e",
    "#53c8ba": "#17695f",  # headings
    "#ffca8a": "#8a4f0c",  # notices
    "#9fb4bd": "#55626a",
    "#17232c": "#e9e5db",  # empty material swatch
    "#b9c7ce": "#55626a",
}

# Colors painted by the 3D views and the UV editor. Colors that are missing
# here, such as the clearance and bone weight scales, mean something and stay.
_LIGHT_VIEW_COLORS = {
    (27, 33, 43): (232, 228, 218),  # 3D view background
    (57, 67, 81): (203, 198, 186),  # 3D view grid
    (36, 207, 193): (0, 128, 118),  # selection
    (57, 201, 183): (0, 128, 118),  # active view frame
    (67, 210, 194): (0, 128, 118),  # selection rectangle
    (255, 166, 64): (184, 92, 0),  # preview edges
    (255, 198, 109): (138, 79, 12),  # texture message
    (230, 185, 111): (138, 79, 12),  # graphics message
    (14, 21, 28): (232, 228, 218),  # UV editor background
    (23, 34, 42): (251, 249, 244),  # UV square
    (46, 64, 73): (211, 206, 194),  # UV grid
    (55, 194, 177): (0, 128, 118),  # UV square frame
    (52, 195, 177): (0, 128, 118),  # selected UVs
    (64, 216, 196): (0, 128, 118),  # UV handles
    (82, 220, 200): (0, 150, 138),
    (103, 122, 132): (105, 116, 122),  # UV lines
    (163, 181, 189): (90, 102, 109),  # UV corners
    (166, 185, 195): (74, 86, 93),  # UV messages
    (188, 198, 205): (74, 86, 93),
    (220, 231, 235): (74, 86, 93),
    (255, 190, 86): (184, 92, 0),
}


# Windows draws these parts for its own dark or light setting, not for ours, so
# light mode draws them itself. The Windows setting is left alone because it
# also decides the color of the title bar text.
_LIGHT_CONTROLS = """
QCheckBox { padding-right: 5px; }
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator, QMenu::indicator {
  width: 14px; height: 14px; background: #fbf9f4; border: 1px solid #7b868c; border-radius: 3px; }
QMenu::indicator { margin-left: 4px; }
QCheckBox::indicator:hover { border-color: #1f8a7e; }
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked,
QMenu::indicator:checked { background: #1f8a7e; border-color: #1f8a7e; image: url("ICONS/check.png"); }
QCheckBox::indicator:disabled { background: #e3dfd4; border-color: #c3beb0; }
QDockWidget { titlebar-close-icon: url("ICONS/close.png"); titlebar-normal-icon: url("ICONS/float.png"); }
QComboBox::drop-down { border: 0; width: 20px; }
QComboBox::down-arrow { image: url("ICONS/down.png"); width: 14px; height: 14px; }
QTabBar QToolButton::left-arrow { image: url("ICONS/left.png"); }
QTabBar QToolButton::right-arrow { image: url("ICONS/right.png"); }
QScrollBar { background: #ece8de; border: 0; }
QScrollBar:vertical { width: 12px; }
QScrollBar:horizontal { height: 12px; }
QScrollBar::handle { background: #bdb8aa; border-radius: 4px; margin: 2px; }
QScrollBar::handle:hover { background: #9f9a8c; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QHeaderView::section { background: #e6e2d7; color: #2a333a; border: 0;
  border-right: 1px solid #cdc8bb; padding: 4px; }
QAbstractItemView, QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox {
  selection-background-color: #bfe0da; selection-color: #10292c; }
QAbstractItemView::item:selected { background: #bfe0da; color: #10292c; }
"""


# Number boxes in both looks: less on the left, more on the right. The Windows style has them the other way
# round, with arrows that cannot be seen on our dark background.
_SPINNERS = """
QAbstractSpinBox { padding-right: 37px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { subcontrol-origin: border; subcontrol-position: center right;
  width: 17px; height: 100px; border: 0; border-left: 1px solid LINE; background: transparent; }
QAbstractSpinBox::down-button { right: 18px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: HOVER; }
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed { background: PRESSED; }
QAbstractSpinBox::up-arrow { image: url("ICONS/moreLOOK.png"); width: 10px; height: 10px; }
QAbstractSpinBox::down-arrow { image: url("ICONS/lessLOOK.png"); width: 10px; height: 10px; }
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off { image: url("ICONS/more-off.png"); }
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off { image: url("ICONS/less-off.png"); }
"""


def _spinners(light: bool) -> str:
    text = _SPINNERS.replace("LOOK", "" if light else "-dark")
    for name, color in (("LINE", "#304550"), ("HOVER", "#29444e"), ("PRESSED", "#176d67")):
        text = text.replace(name, style_color(color, light))
    return text


# On the dark background an empty box of the Windows style can hardly be seen.
_DARK_CONTROLS = """
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator {
  width: 14px; height: 14px; background: #18242d; border: 1px solid #8fa5b1; border-radius: 3px; }
QCheckBox::indicator:hover, QGroupBox::indicator:hover { border-color: #38c5b3; }
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked {
  background: #1f8a7e; border-color: #38c5b3; image: url("ICONS/check.png"); }
QCheckBox::indicator:disabled, QGroupBox::indicator:disabled { background: #1a2832; border-color: #4a5c66; }
"""


def style_color(color: str, light: bool) -> str:
    """Return a style sheet color for the current look."""
    return _LIGHT_STYLE_COLORS[color] if light else color


def style_sheet(dark_style: str, light: bool) -> str:
    """Return the dark style sheet, or with every color swapped for light."""
    if not light:
        return dark_style + (_DARK_CONTROLS + _spinners(light)).replace("ICONS", _ICONS)
    swapped = re.sub(r"#[0-9a-fA-F]{6}\b", lambda match: _LIGHT_STYLE_COLORS[match.group()], dark_style)
    return swapped + (_LIGHT_CONTROLS + _spinners(light)).replace("ICONS", _ICONS)


def view_color(rgb, light: bool) -> tuple[int, int, int]:
    """Return a painted 3D view or UV editor color for the current look."""
    rgb = tuple(rgb)
    return _LIGHT_VIEW_COLORS.get(rgb, rgb) if light else rgb
