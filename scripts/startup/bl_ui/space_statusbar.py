# SPDX-FileCopyrightText: 2018-2023 Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from bpy.types import Header
from . import aurora_nexus_identity as brand


class STATUSBAR_HT_header(Header):
    bl_space_type = 'STATUSBAR'

    def draw(self, _context):
        layout = self.layout

        # In Aurora Nexus the product version belongs in the status bar. Keep
        # Blender's technical version available in About and diagnostics.
        view = _context.preferences.view
        if hasattr(view, "show_statusbar_version") and view.show_statusbar_version:
            view.show_statusbar_version = False

        # input status
        layout.template_input_status()

        layout.separator_spacer()

        # Messages
        layout.template_reports_banner()

        # Progress Bar
        layout.template_running_jobs()

        layout.separator_spacer()

        row = layout.row()
        row.alignment = 'RIGHT'

        # Stats & Info
        layout.template_status_info()
        layout.label(text=f"{brand.PRODUCT} {brand.VERSION} Alpha")


classes = (
    STATUSBAR_HT_header,
)

if __name__ == "__main__":  # only for live edit.
    from bpy.utils import register_class
    for cls in classes:
        register_class(cls)
