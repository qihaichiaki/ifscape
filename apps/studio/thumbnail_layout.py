"""Frame related meshes together for an orthographic catalogue contact sheet."""

from dataclasses import dataclass
from itertools import product
from math import isfinite

from toolchain.assets.materials import resolve
from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem
from .composition import UNIT_BOX
from .document import require
from .transforms import angles, matrix, mul, pose, rotation

WIDTH, HEIGHT = 192, 144
COLUMNS, ROWS = 4, 3
LIMIT = COLUMNS * ROWS
FRAME = WIDTH * COLUMNS, HEIGHT * ROWS
ZERO = [0, 0, 0]


@dataclass
class Picture:
    key: str
    nodes: list
    media: dict
    spread: bool
    size: list


def picture(entry, files, digests, lighting, *, read_material=None):
    """Return reusable, normalized geometry. No input entity is modified."""
    rows = {}
    media = {}
    animated = False
    boxes = {}
    require(entry.get("memberCount", 0) < 64, "预制件超过 64 个节点，请单击查看层级。", "manual_preview")

    def identity(value):
        if isinstance(value, str) and value.startswith("assets/"):
            names = [value, *files.get(value, {}).get("dependencies", ())]
            result = []
            for path in names:
                require(path in digests, "依赖尚未挂载，请检查资源更新。", "missing_resource", file=path)
                media[path] = digests[path]
                result.append(digests[path])
            return result
        if isinstance(value, dict):
            return {k: identity(v) for k, v in value.items()}
        if isinstance(value, list):
            return list(map(identity, value))
        return value

    for item in (entry["visual"], *entry.get("members", ())):
        key = "p" + item.get("id", "")
        row = rows[key] = dict(
            id=key,
            position=item.get("position", ZERO),
            rotation=item.get("rotation", ZERO),
            scale=item.get("scale", [1, 1, 1]),
        )
        if key != "p":
            row["parent"] = "p" + item.get("parent", "")
            if item.get("parentNode"):
                row.update(parentNode=item["parentNode"], parentNodeFrame=item["parentNodeFrame"])
        if item.get("mesh"):
            mesh = dict(item["mesh"])
            if mesh.get("materials") and read_material:
                # Flatten only for the isolated draw. This puts every
                # surviving map (and its hash) in this tile's media set.
                try:
                    mesh["materials"] = {name: resolve(slot, read_material) for name, slot in mesh["materials"].items()}
                except ValueError as error:
                    raise Problem("invalid_material", str(error)) from error
            require(not mesh.get("instances"), "请单击查看实例组。", "manual_preview")
            # Force the authored near mesh. Screen size in a contact sheet
            # must not select an unrelated LOD or influence another tile.
            for field in ("lodModel", "lodDistance", "cullDistance", "fadeDistance", "nearFade", "nearFadeHeight",
                          "nearFadeNode", "cutaway"):
                mesh.pop(field, None)
            model = mesh["model"]
            info = files.get(model, {})
            box = UNIT_BOX if model in ("@cube", "@sphere") else info.get("box")
            require(box, "模型缺少有效边界，请单击查看。", "manual_preview")
            animated |= bool(info.get("geometry", {}).get("joints") or info.get("clips"))
            boxes[key] = box
            row["mesh"] = mesh
    require(boxes, "不含可见网格，请单击查看。", "manual_preview")

    def limits():
        poses, points = {}, []
        for key, (lo, hi) in boxes.items():
            origin, axes, _ = pose(rows, key, poses)
            for corner in product(*zip(lo, hi)):
                points.append([a + b for a, b in zip(origin, mul(axes, corner))])
        low, high = list(map(min, zip(*points))), list(map(max, zip(*points)))
        return [(a + b) / 2 for a, b in zip(low, high)], [b - a for a, b in zip(low, high)]

    _, (x, y, z) = limits()
    size = [x, y, z]
    spread = min(x, z) > 4 * y and max(x, z) > 3 and len(boxes) == 1 and not animated
    if entry["kind"] in ("shape", "collider"):
        rise, yaw = 24, 27
    elif animated:
        rise, yaw = 8, 157
    elif y < max(x, z) * 0.34:
        rise, yaw = 35, 146
    else:
        rise, yaw = 17, 118 if z > x * 1.6 else 153
    token = fingerprint([lighting, rise, yaw, identity(list(rows.values()))])
    turn = matrix(rotation([rise, 0, 0]), rotation([0, -yaw, 0]))
    root = rows["p"]
    root["rotation"] = angles(matrix(turn, rotation(root["rotation"])))
    center, (x, y, z) = limits()
    extent = max(y, x * HEIGHT / WIDTH, z / 6)
    require(extent > 1e-10 and isfinite(extent), "边界不足以取景，请单击查看。", "manual_preview")
    scale = 0.885 / extent
    root["scale"] = [s * scale for s in root["scale"]]
    root["position"] = [-v * scale for v in center]
    for row in rows.values():
        row.pop("parentNodeFrame", None)
    return Picture(token, list(rows.values()), media, spread, size)


def sheet(items):
    """One real engine draw. No shared light, physics, particle or script components."""
    additions = []
    for i, item in enumerate(items):
        prefix = str(i)
        left = (i % COLUMNS + 0.5 - COLUMNS / 2) * WIDTH / HEIGHT
        top = ROWS / 2 - 0.5 - i // COLUMNS
        for part in item.nodes:
            row = {**part, "id": prefix + part["id"]}
            if "parent" in part:
                row["parent"] = prefix + part["parent"]
            else:
                x, y, z = part["position"]
                row["position"] = [x + left, y + top, z]
            additions.append(row)
    return {
        "isolated": True,
        "additions": additions,
        "camera3d": {
            "eye": [0, 0, 12],
            "target": ZERO,
            "up": [0, 1, 0],
            "ortho": True,
            "height": ROWS,
            "near": 0.1,
            "far": 24,
        },
        "environment": {
            "sky": "#364558",
            "horizon": "#465568",
            "ground": "#263747",
            "sun": "#fff5e4",
            "ambient": "#b5cdea",
            "direction": [-0.56, 0.85, 0.74],
            "intensity": 2.5,
            "shadows": False,
            "bloom": 0,
            "vignette": 0,
            "ambientOcclusion": 0.22,
            "fogStart": 36,
            "fogEnd": 50,
        },
    }
