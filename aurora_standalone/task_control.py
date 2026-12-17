# SPDX-License-Identifier: GPL-2.0-or-later
"""Small shared primitives for cancellable background file tasks."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event


class TaskCancelled(RuntimeError):
    """Raised at safe checkpoints when a background file task is cancelled."""


ProgressCallback = Callable[[int, int, str], None]


def check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise TaskCancelled("Operation cancelled")


def report_progress(callback: ProgressCallback | None, done: int, total: int, phase: str) -> None:
    if callback is not None:
        callback(max(0, int(done)), max(0, int(total)), phase)
