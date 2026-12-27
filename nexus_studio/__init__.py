# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender-free Nexus Studio application core."""

import os

# The math library under numpy crashes when two threads multiply large tables at the same time, such as
# a view being drawn while something is worked out in the background. One helper of its own prevents that.
# It only looks at this when it starts, so it has to be set before numpy is loaded anywhere.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

# release.feature.bugfix; builds add the Git commit as a fourth part (build_version.py).
__version__ = "0.1.122"
