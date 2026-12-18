# Independent animation format reference

`secondlife_anim_tool.py` is copied from Firestorm Viewer commit
[`b56986e9b40a1a16e3cabb02efdc77a06795b520`](https://github.com/FirestormViewer/phoenix-firestorm/commit/b56986e9b40a1a16e3cabb02efdc77a06795b520),
path `scripts/content_tools/anim_tool.py`. SHA-256 of the unmodified upstream
file is `45BD57D2F31D4918E3AE0C49D4989130CD935AE078E28A98B35EDDB601133850`.
Its header identifies it as a Python translation of Second Life Viewer's
`LLKeyframeMotion::serialize()` and `deserialize()` behavior and retains the
upstream LGPL-2.1 notice. The full license text is available at
[`doc/license/LGPL2.1-license.txt`](../../../doc/license/LGPL2.1-license.txt).

The file is used only by tests. At test load, the source text receives one
Python 3 compatibility substitution for `bytes.split`; the upstream source
file itself remains unchanged. No reference parser is imported by Aurora's
runtime application.
