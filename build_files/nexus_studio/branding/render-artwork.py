# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import shutil
import sys
import cairosvg
from PIL import Image, ImageOps
src, out = map(Path, sys.argv[1:])
out.mkdir(parents=True, exist_ok=True)
icon_source = Image.open(src / "Nexus_Emblem_Clean.png").convert("RGBA")
logo_source = Image.open(src / "Nexus_Banner.png").convert("RGBA")
shutil.copy2(src / "Nexus_Emblem_Clean.png", out / "Nexus_Emblem_Clean.png")
shutil.copy2(src / "NS_Emblem_Clean.ico", out / "NS_Emblem_Clean.ico")
shutil.copy2(src / "Nexus_Banner.png", out / "Nexus_Banner.png")

# Nexus_Emblem_Clean.png is the authoritative app/interface mark. Keep its transparent
# edges and use the same source for every raster size and the Windows icon.
for size in (16, 24, 32, 48, 64, 128, 256, 512, 1024):
    icon_source.resize((size, size), Image.Resampling.LANCZOS).save(out / f"logo-{size}.png")
icon_source.resize((1024, 1024), Image.Resampling.LANCZOS).save(out / "logo-mono.png")

# Nexus_Banner.png is the authoritative full wordmark and startup splash art.
wordmark = Image.new("RGBA", (1600, 420), (0, 0, 0, 0))
wordmark_copy = ImageOps.contain(logo_source, wordmark.size, Image.Resampling.LANCZOS)
wordmark.alpha_composite(wordmark_copy, ((wordmark.width-wordmark_copy.width)//2,
                                          (wordmark.height-wordmark_copy.height)//2))
wordmark.save(out / "wordmark.png")
splash = Image.new("RGBA", (1600, 900), (9, 12, 22, 255))
splash_logo = ImageOps.contain(logo_source, (1500, 500), Image.Resampling.LANCZOS)
splash.alpha_composite(splash_logo, ((splash.width-splash_logo.width)//2,
                                      (splash.height-splash_logo.height)//2))
splash.save(out / "splash.png")

alice_svg = (src / "alice.svg").read_text(encoding="utf-8")
cairosvg.svg2png(bytestring=alice_svg.encode("utf-8"), write_to=str(out/"alice.png"), output_width=512, output_height=512)
with Image.open(out/"splash.png") as im:
    im.convert("RGB").resize((164,314), Image.Resampling.LANCZOS).save(out/"installer-banner.bmp")
print("PASS: rendered Nexus Studio emblem raster sizes, preserved NS_Emblem_Clean.ico, and built banner wordmark/splash")
