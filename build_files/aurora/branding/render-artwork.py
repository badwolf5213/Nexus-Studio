# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import sys
import runpy
import cairosvg
from PIL import Image
src, out = map(Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
for size in (16,24,32,48,64,128,256,512,1024):
    cairosvg.svg2png(url=str(src/"logo.svg"),write_to=str(out/f"logo-{size}.png"),output_width=size,output_height=size)
Image.open(out/"logo-256.png").save(out/"AuroraNexus.ico",sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
for name,width,height in (("splash",1600,900),("wordmark",1600,420),("alice",512,512),("logo-mono",1024,1024)):
    svg = (src / (name + ".svg")).read_text(encoding="utf-8")
    if name == "splash":
        version = runpy.run_path(str(src.resolve().parents[2] / "scripts/startup/bl_ui/aurora_nexus_identity.py"))["VERSION"]
        svg = svg.replace("Version 1.0.0", "Version " + version)
    cairosvg.svg2png(bytestring=svg.encode("utf-8"),write_to=str(out/(name+".png")),output_width=width,output_height=height)
with Image.open(out/"splash.png") as im:
    im.convert("RGB").resize((164,314)).save(out/"installer-banner.bmp")
print("PASS: rendered transparent icon sizes, ICO, wordmark, Alice and splash")
