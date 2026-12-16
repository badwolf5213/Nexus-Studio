# SPDX-License-Identifier: GPL-2.0-or-later
"""Launch the optional Aurora standalone desktop shell."""

from __future__ import annotations

import sys

try:
    from .qt_app import main
except RuntimeError as exc:
    print(str(exc), file=sys.stderr)
    raise SystemExit(2) from exc

raise SystemExit(main())
