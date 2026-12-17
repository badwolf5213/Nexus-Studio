# SPDX-License-Identifier: GPL-2.0-or-later
"""Small rotating, local-only diagnostics for the standalone desktop shell."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import traceback


LOG_FILE_NAME = "aurora-nexus.log"
MAX_LOG_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3


def configure_diagnostics(directory: str | Path) -> tuple[logging.Logger, Path]:
    """Create a bounded local log without recording project or credential values."""
    root = Path(directory).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = root / LOG_FILE_NAME
    logger = logging.getLogger("aurora_standalone")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not any(getattr(handler, "baseFilename", None) == str(path) for handler in logger.handlers):
        handler = RotatingFileHandler(
            path, maxBytes=MAX_LOG_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger, path


def install_exception_logging(logger: logging.Logger) -> None:
    """Record exception type and source stack, omitting exception text and locals."""
    previous_hook = sys.excepthook

    def handle(exception_type, exception, tb):
        if issubclass(exception_type, KeyboardInterrupt):
            previous_hook(exception_type, exception, tb)
            return
        frames = "".join(traceback.format_tb(tb))
        logger.critical("Unhandled %s; exception text omitted for privacy.\n%s",
                        exception_type.__name__, frames)
        previous_hook(exception_type, exception, tb)

    sys.excepthook = handle
