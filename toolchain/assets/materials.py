"""The same Material3D vocabulary for GLB extras and named mesh overrides."""
import re

MAPS = ("albedo", "normal", "orm", "emissionMap")


def _number(value):
    return type(value) in (int, float) and -3.4e38 <= value <= 3.4e38


def problems(value, *, embedded=False):
    """Yield field name and diagnostic without loading images or importing NumPy."""
    if not isinstance(value, dict):
        yield "", "expected a material object"
        return
    for key, data in value.items():
        if key in MAPS:
            if not isinstance(data, str):
                yield key, "expected a texture path"
            elif data and embedded:
                yield key, "use glTF texture slots for embedded materials"
            elif data and not data.lower().endswith((".png", ".jpg", ".jpeg")):
                yield key, "expected a PNG or JPEG image"
        elif key in ("emission", "uvScale", "uvOffset", "scroll", "color"):
            if key == "color" and isinstance(data, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", data):
                continue
            n = {"emission": 3, "color": 4}.get(key, 2)
            if not isinstance(data, (list, tuple)) or len(data) != n or not all(map(_number, data)):
                yield key, f"expected {n} finite numbers"
            elif key == "color" and not all(0 <= x <= 1 for x in data):
                yield key, "expected RGBA color channels in [0,1]"
            elif key == "emission" and min(data) < 0:
                yield key, "expected nonnegative linear radiance"
        elif key in ("metallic", "roughness", "occlusion", "transmission", "normalScale", "sway", "mirror"):
            if data == -1 and key not in ("transmission", "sway", "mirror"):
                continue
            if not _number(data) or data < 0 or (key not in ("normalScale", "sway") and data > 1):
                yield key, "invalid material factor"
        elif key == "pin":
            if not isinstance(data, bool):
                yield key, "expected a boolean"
        else:
            yield key, "unknown material field"
