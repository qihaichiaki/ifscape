"""Rebuild the Windows app mark used by GLFW and the sample launcher."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".tools/python"))
from PIL import Image, ImageDraw

image = Image.new("RGBA", (1024, 1024))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((34, 34, 990, 990), radius=252, fill="#0c2330")
draw.polygon([(113, 816), (466, 96), (614, 392), (438, 734)], fill="#93efca")
draw.polygon([(508, 816), (694, 451), (882, 816)], fill="#f5c776")
draw.ellipse((706, 235, 836, 365), fill="#e9fff4")
image.save(Path(__file__).with_name("ifscape.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
