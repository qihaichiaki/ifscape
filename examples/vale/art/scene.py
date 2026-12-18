"""Generate the editable scene from the art layout; no runtime game code is emitted."""

from math import hypot, radians
import json

from bells import BELL_CENTER, ROTOR_CENTER
from gltf import ASSETS
from horizon import BALLOONS
from layout import BELLS, BRIDGES, BRIDGE_LENGTH, BRIDGE_WIDTH, FEATHERS, GATE, HOME, ISLANDS, SPAWN, TREES
from mesh import rotate_y


def model(name, **options):
    return {"model": f"assets/models/{name}.glb", **options}


def collider(size, *, offset=None, shape="box", **options):
    body = {"shape": shape, "size": size, **options}
    if offset:
        body["offset"] = offset
    return body


def build():
    scene = {
        "name": "windbell_vale",
        "gravity3d": [0, -9.81, 0],
        "camera3d": {
            "eye": [-1.28, 1.43, 12.79],
            "target": [-1.43, 1.15, 7.3],
            "fov": 47,
            "near": 0.075,
            "far": 160,
        },
        "environment": {
            "sky": "#4c9ee0",
            "horizon": "#c3e3e8",
            "ground": "#ffe5bc",
            "sun": "#fff2d8",
            "direction": [-0.52, 0.87, 0.59],
            "ambient": "#bfdaee",
            "intensity": 2.47,
            "fogStart": 16,
            "fogEnd": 81,
            "shadowSize": 31,
            "shadows": True,
        },
        "properties": {
            "islands": [[land.x, land.z, land.radius] for land in ISLANDS],
            "bridges": [
                [x, z, BRIDGE_WIDTH if yaw == 0 else BRIDGE_LENGTH, BRIDGE_LENGTH if yaw == 0 else BRIDGE_WIDTH]
                for x, z, yaw in BRIDGES
            ],
            "notes": [land.id for land in BELLS],
            "balloons": [name for name, *_ in BALLOONS],
            "featherCount": len(FEATHERS),
            "birdCount": 8,
        },
        "prefabs": {
            "feather": {
                "visible": False,
                "mesh": model("feather", castShadow=False),
                "body3d": collider([1.24] * 3, shape="sphere", sensor=True),
            },
            "waystone": {
                "mesh": model("waystone"),
                "body3d": collider([0.399, 1.497, 0.399], offset=[0, 0.74, 0]),
            },
            "gate_post": {"body3d": collider([0.927, 5.11, 0.927], offset=[0, 1.75, 0], shape="capsule")},
            "bell": {"mesh": model("bronze_bell")},
            "halo": {"mesh": model("halo", castShadow=False, receiveShadow=False), "visible": False},
            "festival": {"mesh": model("festival", castShadow=False)},
            "swift": {"mesh": model("swift", castShadow=False)},
        },
    }
    entities = []

    def entity(name, *, origin=None, yaw=0, **fields):
        data = {"id": name}
        if origin is not None:
            data["position"] = list(origin)
        if yaw:
            data["rotation"] = [0, yaw, 0]
        entities.append({**data, **fields})

    entity(
        "player",
        origin=(SPAWN[0], 0, SPAWN[1]),
        body3d=collider(
            [0.64, 1.51, 0.64],
            type="dynamic",
            offset=(0, 0.76, 0),
            shape="capsule",
            lockRotation=True,
            gravity=False,
            friction=0,
        ),
    )
    entity("courier", parent="player", origin=(0, 0.03, 0), yaw=149, mesh=model("courier", animation="idle"))
    entity("sails", parent="courier", origin=(0, 0.958, 0.176), visible=False, mesh=model("sails"))
    entity("horizon", mesh=model("horizon", castShadow=False, receiveShadow=False))
    entity("meadows", mesh=model("meadows", castShadow=False))
    entity("wildflowers", mesh=model("wildflowers", castShadow=False))
    entity("groves", mesh=model("groves"))
    entity("gate", origin=(GATE[0], 0, GATE[1]), mesh=model("gate"))
    entity("gate_halo", parent="gate", origin=(0, 0.144, 0), prefab="halo")
    for side in (-1, 1):
        entity(f"gate_post_{side}", origin=(GATE[0] + side * 2.46, 0, GATE[1]), prefab="gate_post")
    entity("gate_beam", origin=(GATE[0], 4.89, GATE[1]), body3d=collider([8.21, 1.43, 2.06]))
    for i, (x, z, yaw) in enumerate(BRIDGES):
        entity(f"bridge_{i}", origin=(x, 0, z), yaw=yaw, mesh=model("bridge"))
        for sign in (-1, 1):
            dx, _, dz = rotate_y((sign * (BRIDGE_WIDTH / 2 - 0.129), 0, 0), radians(yaw))
            entity(
                f"rail_{i}_{sign}",
                origin=(round(x + dx, 3), 0.52, round(z + dz, 3)),
                yaw=yaw,
                body3d=collider([0.185, 1.17, BRIDGE_LENGTH]),
            )
    for i, (x, z, s, kind) in enumerate(TREES):
        low = kind in ("pine", "frost")
        diam = round(s * (1.58 if low else 0.59), 3)
        entity(
            f"tree_{i}",
            origin=(x, 0, z),
            body3d=collider([diam, 5, diam], offset=(0, 1.55, 0), shape="capsule"),
            properties={"canopy": round(s * (1.17 if low else 2.1), 3), "lowBranches": low},
        )
    for i, (x, z) in enumerate(
        [
            (-2.56, 5.71),
            (2.56, 5.71),
            (-1.88, -7.15),
            (1.88, -7.15),
            (-8.62, 0.092),
            (-8.62, 3.91),
            (8.62, 0.092),
            (8.62, 3.91),
            (-16.99, 0.092),
            (-16.99, 3.91),
            (16.99, 0.092),
            (16.99, 3.91),
        ]
    ):
        entity(f"waystone_{i}", origin=(x, 0, z), prefab="waystone")
    for land in BELLS:
        name = land.id
        entity(
            name,
            origin=(land.x, 0, land.z),
            yaw=land.yaw * 0.52,
            mesh=model("tower_" + name),
            body3d=collider([2.23, 5.8, 2.23], offset=(0, 1.69, 0), shape="capsule"),
            properties={"name": land.name, "color": "#" + land.gold, "note": land.note, "lit": False},
        )
        entity(name + "_bell", origin=BELL_CENTER, parent=name, prefab="bell")
        entity(name + "_vanes", origin=ROTOR_CENTER, parent=name, mesh=model("vanes_" + name))
        entity(name + "_halo", origin=(0, 0.144, 0), parent=name, prefab="halo")
    for i, (x, z) in enumerate(FEATHERS):
        entity(f"feather_{i}", origin=(x, 0.83, z), prefab="feather")
    for name, pos, scale, phase in BALLOONS:
        entity(
            name, origin=pos, scale=[scale] * 3, prefab="festival", properties={"baseY": pos[1], "phase": phase}
        )
    for i in range(scene["properties"]["birdCount"]):
        entity(f"swift_{i}", origin=(0, 4.2, 32), prefab="swift")
    scene["entities"] = entities
    return scene


def verify(scene):
    ids = {e["id"] for e in scene["entities"]}
    assert len(ids) == len(scene["entities"])
    for obj in scene["entities"]:
        assert "parent" not in obj or obj["parent"] in ids
    # Prevent accidental gaps between the deck ends and the playable cliffs.
    for bridge, island in zip(BRIDGES, BELLS):
        x, z, yaw = bridge
        for side, land in [(1, HOME), (-1, island)]:
            for edge in [-1, 1]:
                dx, _, dz = rotate_y((edge * BRIDGE_WIDTH * 0.5, 0, side * BRIDGE_LENGTH * 0.5), radians(yaw))
                assert hypot(x + dx - land.x, z + dz - land.z) < land.radius - 0.12


def make():
    scene = build()
    verify(scene)
    path = ASSETS.parent / "scenes" / "main.json"
    path.parent.mkdir(exist_ok=True)
    # One entity per line keeps the generated scene easy to diff and to patch.
    lines = []
    for key, val in scene.items():
        if key in ("properties", "prefabs"):
            rows = [json.dumps(k) + ": " + json.dumps(v, ensure_ascii=False) for k, v in val.items()]
            lines.append("  " + json.dumps(key) + ": {\n    " + ",\n    ".join(rows) + "\n  }")
        elif key == "entities":
            rows = [json.dumps(e, ensure_ascii=False, separators=(", ", ": ")) for e in val]
            lines.append('  "entities": [\n    ' + ",\n    ".join(rows) + "\n  ]")
        else:
            lines.append("  " + json.dumps(key) + ": " + json.dumps(val, ensure_ascii=False))
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")
    print(f"{len(scene['entities'])} scene entities")


if __name__ == "__main__":
    make()
