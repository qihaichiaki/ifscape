"""The same Material3D vocabulary for GLB extras and named mesh overrides."""
import re

MAPS = (
    "albedo",
    "normal",
    "orm",
    "emissionMap",
    "clearcoatMap",
    "clearcoatRoughnessMap",
    "clearcoatNormal",
    "anisotropyMap",
    "refractionMap",
    "sheenColorMap",
    "sheenRoughnessMap",
    "shadeMap",
    "shadeRamp",
    "matcapMap",
)
SHADING = ("pbr", "cel", "skin", "face", "hair", "eye", "foliage")
ILLUSTRATION = {
    "shadeThreshold": (-1, 1), "shadeSoftness": (0, 1), "shadowStart": (0, 2),
    "inkWidth": (0, 4), "highlight": (0, 4), "rimLight": (0, 4), "matcapStrength": (0, 4),
}
EXTENSIONS = {
    "KHR_materials_clearcoat": (
        ("clearcoatFactor", "clearcoatRoughnessFactor"),
        ("clearcoatTexture", "clearcoatRoughnessTexture", "clearcoatNormalTexture"),
    ),
    "KHR_materials_anisotropy": (("anisotropyStrength", "anisotropyRotation"), ("anisotropyTexture",)),
    "KHR_materials_sheen": (
        ("sheenColorFactor", "sheenRoughnessFactor"),
        ("sheenColorTexture", "sheenRoughnessTexture"),
    ),
    "KHR_materials_ior": (("ior",), ()),
    "KHR_materials_transmission": (("transmissionFactor",), ("transmissionTexture",)),
    "KHR_materials_volume": (("thicknessFactor", "attenuationDistance", "attenuationColor"), ("thicknessTexture",)),
}


def _number(value):
    return type(value) in (int, float) and -3.4e38 <= value <= 3.4e38


def asset_path(path):
    return (
        isinstance(path, str)
        and path.startswith("assets/")
        and len(path.encode("utf8", "replace")) <= 240
        and not any(c in path for c in ":\\\0")
        and all(
            part and not part.startswith(".") and not part.endswith((".", " ")) and part != "__pycache__"
            for part in path.split("/")
        )
    )


def source_path(path):
    return asset_path(path) and path.endswith(".material.json")


def resolve(value, read):
    """Resolve one named mesh slot against a caller's immutable project or draft."""
    for field, error in problems(value):
        raise ValueError(f"{field}: {error}")
    if "source" not in value:
        return dict(value)
    path = value["source"]
    base = read(path)
    for field, error in problems(base, library=True):
        raise ValueError(f"{path}#/{field}: {error}")
    return {**base, **{k: v for k, v in value.items() if k != "source"}}


def problems(value, *, embedded=False, library=False):
    """Yield field name and diagnostic without loading images or importing NumPy."""
    if not isinstance(value, dict):
        yield "", "expected a material object"
        return
    for key, data in value.items():
        if key == "source":
            if embedded or library:
                yield key, "only mesh slots may reference a material source"
            elif not source_path(data):
                yield key, "expected a project-relative assets/*.material.json source"
        elif key in MAPS:
            if not isinstance(data, str):
                yield key, "expected a texture path"
            elif data and embedded:
                yield key, "use glTF texture slots for embedded materials"
            elif data and not asset_path(data):
                yield key, "expected a texture under assets/"
            elif data and not data.lower().endswith((".png", ".jpg", ".jpeg")):
                yield key, "expected a PNG or JPEG image"
        elif key == "shading":
            if data not in SHADING:
                yield key, "expected one of " + ", ".join(SHADING)
        elif key in ILLUSTRATION:
            low, high = ILLUSTRATION[key]
            if not _number(data) or not low <= data <= high:
                yield key, f"expected a number in [{low},{high}]"
        elif key in ("emission", "uvScale", "uvOffset", "scroll", "color", "shadeColor", "inkColor"):
            color = key in ("color", "shadeColor", "inkColor")
            if color and isinstance(data, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", data):
                continue
            n = 4 if color else 3 if key == "emission" else 2
            if not isinstance(data, (list, tuple)) or len(data) != n or not all(map(_number, data)):
                yield key, f"expected {n} finite numbers"
            elif color and not all(0 <= x <= 1 for x in data):
                yield key, "expected RGBA color channels in [0,1]"
            elif key == "emission" and min(data) < 0:
                yield key, "expected nonnegative linear radiance"
        elif key in ("attenuationColor", "sheenColor"):
            if not _rgb(data):
                yield key, "expected three linear channels in [0,1]"
        elif key in ("thickness", "attenuationDistance"):
            if not _number(data) or data != -1 and data < 0:
                yield key, "expected a nonnegative distance"
        elif key == "ior":
            if not _number(data) or data != -1 and data < 1:
                yield key, "expected an index of refraction >= 1"
        elif key == "anisotropyRotation":
            if not _number(data):
                yield key, "expected a finite angle in radians"
        elif key in (
            "metallic",
            "roughness",
            "occlusion",
            "transmission",
            "refraction",
            "normalScale",
            "sway",
            "mirror",
            "clearcoat",
            "clearcoatRoughness",
            "clearcoatNormalScale",
            "anisotropy",
            "sheenRoughness",
        ):
            if data == -1 and key not in ("transmission", "sway", "mirror"):
                continue
            if (
                not _number(data)
                or data < 0
                or (key not in ("normalScale", "clearcoatNormalScale", "sway") and data > 1)
            ):
                yield key, "invalid material factor"
        elif key in ("pin", "visible"):
            if not isinstance(data, bool):
                yield key, "expected a boolean"
        else:
            yield key, "unknown material field"


def _rgb(data):
    return isinstance(data, (list, tuple)) and len(data) == 3 and all(_number(x) and 0 <= x <= 1 for x in data)


def _valid_factor(field, x):
    if field in ("attenuationColor", "sheenColorFactor"):
        return _rgb(x)
    if not _number(x):
        return False
    if field == "anisotropyRotation":
        return True
    if field == "ior":
        return x == 0 or x >= 1
    if field == "thicknessFactor":
        return x >= 0
    if field == "attenuationDistance":
        return x > 0
    return 0 <= x <= 1


def extension_problems(item, texture_count):
    extensions = item.get("extensions", {})
    if not isinstance(extensions, dict):
        yield "/extensions", "expected a glTF extension object"
        return
    for name, (factors, slots) in EXTENSIONS.items():
        path = "/extensions/" + name
        if name not in extensions:
            continue
        if name in ("KHR_materials_transmission", "KHR_materials_volume", "KHR_materials_sheen") and (
            "KHR_materials_unlit" in extensions or "KHR_materials_pbrSpecularGlossiness" in extensions
        ):
            yield path, f"{name} requires a lit metal/roughness material"
        group = extensions[name]
        if not isinstance(group, dict):
            yield path, "expected material parameters"
            continue
        for field in factors:
            if field not in group:
                continue
            x = group[field]
            if not _valid_factor(field, x):
                yield path + "/" + field, "invalid glTF surface factor"
        for field in slots:
            if field not in group:
                continue
            binding = group[field]
            index = binding.get("index") if isinstance(binding, dict) else None
            if type(index) is not int or not 0 <= index < texture_count:
                yield path + "/" + field, "expected a glTF texture index"
                continue
            if binding.get("texCoord", 0) != 0:
                yield path + "/" + field + "/texCoord", "use TEXCOORD_0"
            if field == "clearcoatNormalTexture" and not _number(binding.get("scale", 1)):
                yield path + "/" + field + "/scale", "expected a finite normal scale"
