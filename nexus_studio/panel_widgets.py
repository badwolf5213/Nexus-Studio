# SPDX-License-Identifier: GPL-2.0-or-later
"""Style sheet and small panel widgets shared by the Nexus Studio desktop."""

from __future__ import annotations

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QGridLayout, QGroupBox, QToolButton, QVBoxLayout, QWidget
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

# Purple and dark blue from the Nexus logo, ending in turquoise.
_TITLE_BAR_COLORS = ((0.0, "#6b1fd6"), (0.45, "#123fc4"), (1.0, "#00b0bd"))

_STYLE = """
QMainWindow, QWidget { background: #111820; color: #dce6ed; }
QToolBar, QMenuBar, QMenu { background: #17232d; color: #dce6ed; border: 0; }
QMenuBar::item:selected { background: #22535b; color: #f1fbfc; }
QMenu::item { padding: 5px 28px 5px 22px; }
QMenu::item:selected { background: #22535b; color: #f1fbfc; }
QMenu::icon { margin-left: 4px; padding: 2px; border-radius: 4px; }
QMenu::icon:checked { background: #176d67; }
QToolButton, QPushButton { background: #20313c; color: #e4eef3; border: 1px solid #304550;
  border-radius: 3px; padding: 5px 8px; }
QToolButton:hover, QPushButton:hover { background: #29444e; border-color: #38b9aa; }
QPushButton:pressed { background: #176d67; }
QToolBar { spacing: 2px; padding: 2px 4px; }
QToolBar QToolButton { padding: 3px; }
QToolBar FocusButton { padding-right: 18px; }
QToolBar FocusButton::menu-button { width: 14px; border: 0; }
QToolBar QComboBox { padding: 2px 4px; }
QToolBar QToolButton:checked, ToolRow QToolButton:checked, QPushButton:checked { background: #176d67; border-color: #38c5b3; }
ToolRow QToolButton:disabled, QPushButton:disabled { background: #15222b; color: #5b6f7a; border-color: #263b47; }
QTabWidget::pane { border: 1px solid #263b47; }
QTabBar::tab { background: #1a2832; color: #a9bdc8; padding: 7px 9px; border: 1px solid #263b47; }
QTabBar::tab:selected { color: #f1fbfc; background: #20434a; border-bottom: 2px solid #35c3b0; }
QDockWidget::title { background: #1b2a34; padding: 6px; }
QTreeWidget, QTextEdit, QPlainTextEdit, QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {
  background: #18242d; color: #e0e9ed; border: 1px solid #30424c; padding: 4px;
}
QStatusBar { background: #15222b; color: #8ccbc5; }
QStatusBar::item { border: 0; }
QStatusBar QLabel { background: transparent; }
QGroupBox { border: 1px solid #30424c; margin-top: 10px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #53c8ba; }
QToolButton[nexusRole="section"] { color: #53c8ba; font-weight: 600; text-align: left;
  padding: 5px 7px; border: 1px solid #304550; border-radius: 3px; }
QToolButton[nexusRole="section"]:hover { background: #20313c; }
QLabel[nexusRole="notice"] { color: #ffca8a; padding: 8px; }
QLabel[nexusRole="hint"] { color: #9fb4bd; padding: 6px; }
QLabel[nexusRole="warning-title"] { color: #ffca8a; font-weight: bold; }
QLabel[nexusRole="heading"] { font-size: 18px; font-weight: 700; color: #53c8ba; }
"""


class CollapsibleSection(QWidget):
    """Compact section with an explicit arrow control and independently hidden content."""

    def __init__(self, title: str, content: QWidget, *, expanded: bool = False, parent=None):
        super().__init__(parent)
        self.name = title  # stays the same when the button gets another text
        self.setObjectName(f"NexusSection_{title.replace(' ', '')}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(3)
        self.toggle = QToolButton(self)
        self.toggle.setText(title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(expanded)
        self.toggle.setProperty("nexusRole", "section")
        self.content = content
        self.toggle.toggled.connect(self._set_expanded)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.content.setVisible(expanded)

    def _set_expanded(self, expanded: bool):
        self.content.setVisible(expanded)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    @classmethod
    def from_group(cls, group: QGroupBox, *, expanded: bool = False):
        """Move a group box's title onto the section button."""
        title = group.title()
        group.setTitle("")
        return cls(title, group, expanded=expanded)

    @property
    def expanded(self) -> bool:
        return self.toggle.isChecked()


class _ButtonGrid(QGridLayout):
    """Rows of equal-width buttons, so narrow panels do not cut off their labels."""

    def __init__(self, columns: int):
        super().__init__()
        self._columns = columns

    def append(self, button: QWidget):
        row, column = divmod(self.count(), self._columns)
        self.addWidget(button, row, column)
