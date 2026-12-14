"""Convert app/static/app_logo.png to a multi-size Windows .ico.

Run via:  .venv\\Scripts\\python.exe scripts/png_to_ico.py

Used to (re)generate the icon shipped by the Inno Setup installer
(SetupIconFile + UninstallDisplayIcon + Start Menu shortcut IconFilename).
Re-run after editing the PNG.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "app" / "static" / "app_logo.png"
DST = ROOT / "app" / "static" / "app_logo.ico"

img = Image.open(SRC).convert("RGBA")
img.save(
    DST,
    format="ICO",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print(f"Wrote {DST} ({DST.stat().st_size:,} bytes) from {SRC}")
