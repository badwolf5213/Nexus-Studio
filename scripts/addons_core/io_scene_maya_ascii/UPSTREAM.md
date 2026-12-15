# Upstream source and scope

Maya Scene IO upstream: <https://github.com/MenuuTUX/maya-scene-io>

Source revision: `076671765ae70e732017dfc44fd2715bbef101ab`.

Aurora Nexus includes only the upstream Maya ASCII parser, scene data model and Blender scene builder, plus the Aurora registration wrapper. The Maya bridge, MEL execution, subprocess launch, Maya Binary parser, exporter and experimental control-rig tooling are not included. Embedded Maya script nodes are parsed as scene data and never executed. Image references are resolved only to regular files inside the selected `.ma` file's directory tree; links and paths outside that tree are rejected.

Upstream license: GPL-3.0-or-later; the complete upstream license is retained in `LICENSE`.
