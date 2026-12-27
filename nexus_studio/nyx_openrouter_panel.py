# SPDX-License-Identifier: GPL-2.0-or-later
"""The OpenRouter part of the Nyx tab: connect, choose a model, see the cost."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, QSignalBlocker, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from .alice_service import redact_error
from .nyx_openrouter import AUTOMATIC_FREE, FREE_MODEL, Model, SPENDING_LIMIT, cost_text, short_list

MODEL_KEY = "standalone/nyx_openrouter_model"
PAID_KEY = "standalone/alice_allow_separate_api_billing"
INTRO = (
    "OpenRouter lets Nyx use many AI models, some of them free. Click Connect OpenRouter: your web browser opens, "
    f"and you sign in or make an account there. The page suggests a spending limit of ${SPENDING_LIMIT}, which you can change. "
    "Paid models use the credit on your own account.\n\n"
    "OpenRouter and the makers of the AI models receive what you type here, and free models may keep it. "
    "Your scene is not sent."
)


def _row_text(model: Model) -> str:
    return f"{model.name}  ·  {model.price_text}"


class _JobSignals(QObject):
    completed = Signal(object, object, object)


class _Job(QRunnable):
    """Something that waits for the internet, away from the window."""

    def __init__(self, kind: str, action, receiver):
        super().__init__()
        self.kind, self.action, self.signals = kind, action, _JobSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            result, error = self.action(), None
        except Exception as problem:
            result, error = None, redact_error(problem)
        self.signals.completed.emit(self, result, error)


class ModelDialog(QDialog):
    """Every model, with a search box."""

    def __init__(self, models, current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose an AI Model")
        self.resize(560, 560)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name, or type free")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.list = QListWidget()
        for model in models:
            item = QListWidgetItem(_row_text(model))
            item.setToolTip(model.tip)
            item.setData(Qt.ItemDataRole.UserRole, model)
            self.list.addItem(item)
            if model.model_id == current:
                self.list.setCurrentItem(item)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list, 1)
        layout.addWidget(QLabel("$ costs little, $$$ costs most. Rest the mouse on a model to see its price."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.use = buttons.addButton("Use This Model", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.currentItemChanged.connect(lambda *_: self._refresh())
        self._refresh()

    def _filter(self, text: str):
        words = text.casefold().split()
        for row in range(self.list.count()):
            item = self.list.item(row)
            name = f"{item.text()} {item.data(Qt.ItemDataRole.UserRole).model_id}".casefold()
            item.setHidden(not all(word in name for word in words))
        self._refresh()

    def _refresh(self):
        self.use.setEnabled(self.chosen() is not None)

    def chosen(self) -> Model | None:
        item = self.list.currentItem()
        return None if item is None or item.isHidden() else item.data(Qt.ItemDataRole.UserRole)


class OpenRouterPanel(QWidget):
    """Shown in the Nyx tab while OpenRouter is the chosen provider."""

    changed = Signal()  # connected, disconnected, or another model
    said = Signal(str)  # a line for the conversation
    new_chat = Signal()

    def __init__(self, provider, settings, pool, parent=None):
        super().__init__(parent)
        self.provider, self.settings, self.pool = provider, settings, pool
        self.models: tuple[Model, ...] = ()
        self._job = self._list_job = None
        self._cancel = threading.Event()
        self._busy = self._list_failed = False
        saved = settings.value(MODEL_KEY, FREE_MODEL)
        if isinstance(saved, str) and saved and saved != FREE_MODEL:
            provider.model = Model(saved, saved.lstrip("~"))  # counts as paid until its price is known

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.intro = QLabel(INTRO)
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)
        self.connect_button = QPushButton("Connect OpenRouter")
        self.connect_button.setToolTip("Opens your web browser, where you sign in and allow Nexus Studio")
        self.connect_button.clicked.connect(self.connect_account)
        layout.addWidget(self.connect_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        layout.addWidget(self.cancel_button)

        self.connected_box = QWidget()
        grid = QGridLayout(self.connected_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        grid.addWidget(QLabel("Model"), 0, 0)
        self.model_box = QComboBox()
        self.model_box.setMinimumContentsLength(12)
        self.model_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_box.currentIndexChanged.connect(self._model_picked)
        grid.addWidget(self.model_box, 0, 1)
        buttons = QGridLayout()
        self.more_button = QPushButton("More Models…")
        self.more_button.setToolTip("Search every model on OpenRouter")
        self.more_button.clicked.connect(self.choose_from_all)
        self.new_chat_button = QPushButton("New Chat")
        self.new_chat_button.setToolTip("Start over. Nyx forgets what was said, and messages stay short and cheap")
        self.new_chat_button.clicked.connect(self.new_chat)
        self.usage_button = QPushButton("Usage and Limit…")
        self.usage_button.setToolTip("Opens OpenRouter in your web browser: see what you used, or change the spending limit")
        self.usage_button.clicked.connect(self.open_usage)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.setToolTip("Remove the OpenRouter sign-in from this computer")
        self.disconnect_button.clicked.connect(self.disconnect_account)
        for index, button in enumerate((self.more_button, self.new_chat_button, self.usage_button, self.disconnect_button)):
            buttons.addWidget(button, index // 2, index % 2)
        grid.addLayout(buttons, 1, 0, 1, 2)
        self.cost = QLabel()
        self.cost.setProperty("nexusRole", "hint")
        self.cost.setWordWrap(True)
        grid.addWidget(self.cost, 2, 0, 1, 2)
        layout.addWidget(self.connected_box)
        self._fill()
        self.refresh()

    # ---- how it looks

    def refresh(self, busy: bool | None = None):
        if busy is not None:
            self._busy = busy
        connecting, connected = self._job is not None, self.provider.status().connected
        self.intro.setVisible(not connected and not connecting)
        self.connect_button.setVisible(not connected and not connecting)
        self.cancel_button.setVisible(connecting)
        self.connected_box.setVisible(connected and not connecting)
        self.model_box.setEnabled(not self._busy)
        self.more_button.setEnabled(not self._busy)
        self.new_chat_button.setEnabled(not self._busy)
        self.disconnect_button.setEnabled(not self._busy)
        if connected and self.isVisible():
            self.load_models()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._list_failed = False
        self.refresh()

    def show_cost(self):
        last = cost_text(self.provider.last_cost)
        name = next((model.name for model in self.models if model.model_id == self.provider.last_model),
                    self.provider.last_model)
        parts = [part for part in (last, f"answered by {name}" if name else "") if part]
        if self.provider.spent > 0:
            parts.append(f"since you opened Nexus: ${self.provider.spent:.4f}")
        self.cost.setText("Last reply: " + ", ".join(parts) if parts else "")

    # ---- connecting

    def connect_account(self):
        if self._job is not None:
            return
        self._cancel = cancel = threading.Event()
        self._job = _Job("connect", lambda: self.provider.sign_in(cancel), self._finished)
        self.pool.start(self._job)
        self.refresh()
        self.changed.emit()

    @property
    def connecting(self) -> bool:
        return self._job is not None

    def cancel(self):
        self._cancel.set()

    def disconnect_account(self):
        try:
            text = self.provider.sign_out()
        except Exception as problem:
            text = redact_error(problem)
        self.cost.clear()
        self.refresh()
        self.changed.emit()
        self.said.emit(text)

    def open_usage(self):
        try:
            QDesktopServices.openUrl(QUrl(self.provider.usage_page()))
        except Exception as problem:
            self.said.emit(redact_error(problem))

    def load_models(self):
        if self.models or self._list_job is not None or self._list_failed:
            return
        self._list_job = _Job("models", self.provider.models, self._finished)
        self.pool.start(self._list_job)

    @Slot(object, object, object)
    def _finished(self, job, result, error):
        if job is self._job:
            self._job = None
            self.refresh()
            self.changed.emit()
            self.said.emit(error or result)
        elif job is self._list_job:
            self._list_job = None
            if error:
                self._list_failed = True  # asked again the next time the tab opens, or with More Models
                self.said.emit(f"The list of models could not be loaded. {error}")
                return
            self.models = result
            known = next((model for model in result if model.model_id == self.provider.model.model_id), None)
            if known is not None:
                self.provider.model = known
            self._fill()
            self.changed.emit()

    # ---- the model

    def _fill(self):
        current = self.provider.model
        shown = list(short_list(self.models)) or [AUTOMATIC_FREE]
        if all(model.model_id != current.model_id for model in shown):
            shown.insert(0, current)
        blocker = QSignalBlocker(self.model_box)
        self.model_box.clear()
        for row, model in enumerate(shown):
            self.model_box.addItem(_row_text(model), model)
            self.model_box.setItemData(row, model.tip, Qt.ItemDataRole.ToolTipRole)
            if model.model_id == current.model_id:
                self.model_box.setCurrentIndex(row)
        del blocker
        self.model_box.setToolTip(current.tip)

    def _model_picked(self, row: int):
        model = self.model_box.itemData(row)
        if model is not None:
            self.use_model(model)

    def use_model(self, model: Model):
        self.provider.model = model
        self.settings.setValue(MODEL_KEY, model.model_id)
        self._fill()
        self.changed.emit()

    def choose_from_all(self):
        if not self.models:
            self._list_failed = False
            self.load_models()
            self.said.emit("Loading the list of models. Click More Models again in a moment.")
            return
        dialog = ModelDialog(self.models, self.provider.model.model_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.chosen() is not None:
            self.use_model(dialog.chosen())

    def allow_cost(self) -> bool:
        """Free models never ask. A paid one asks once; the answer is a check box in Preferences."""
        model = self.provider.model
        if model.free or self.settings.value(PAID_KEY, False, type=bool):
            return True
        answer = QMessageBox.question(
            self, "Use a Paid Model?",
            f"{model.name} costs money for every message. It uses the credit on your own OpenRouter account.\n\n"
            "Allow paid models? Nexus will not ask again, and shows the cost after each reply. "
            "You can turn this off in Preferences, under Nyx & AI.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.settings.setValue(PAID_KEY, True)
        return True
