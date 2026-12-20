"""Small, original faceted valley with an external, two-part tree prefab."""

from math import cos, pi, sin
import shutil
import struct

from apps.studio.tests.environment import ROOT
from toolchain.assets.instances import compile_instances
from toolchain.projects.project import Project, write_json

MAIN = "scenes/main.json"
TREE = "assets/kits/larch.prefab.json"
HILL = "assets/valley.gltf"
GROUP = "assets/林地.instances"
NURSERY = "scenes/nursery.json"


def model(path, colors, faces):
    data = bytearray()
    views, accessors, primitives, materials = [], [], [], []
    for color, triangles in zip(colors, faces):
        points = [p for face in triangles for p in face]
        if not points:
            continue
        slot, start = len(views), len(data)
        for p in points:
            data.extend(struct.pack("<3f", *p))
        views.append({"buffer": 0, "byteOffset": start, "byteLength": len(data) - start})
        accessors.append(
            {
                "bufferView": slot,
                "componentType": 5126,
                "count": len(points),
                "type": "VEC3",
                "min": list(map(min, *points)),
                "max": list(map(max, *points)),
            }
        )
        primitives.append({"attributes": {"POSITION": slot}, "material": slot})
        rgb = [(int(color[i : i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4)]
        materials.append({"name": color, "pbrMetallicRoughness": {"baseColorFactor": [*rgb, 1], "metallicFactor": 0}})
    file = path.with_suffix(".bin")
    file.write_bytes(data)
    write_json(
        path,
        {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "buffers": [{"byteLength": len(data), "uri": file.name}],
            "bufferViews": views,
            "accessors": accessors,
            "meshes": [{"primitives": primitives}],
            "materials": materials,
        },
    )


def valley():
    def point(x, z):
        y = 0.015 * x**2 + 0.007 * z**2 + 0.85 * cos(z * 0.45 + x * 0.18) + sin(x * 0.35 - z * 0.15)
        return x, y, z

    facets = [[], [], [], [], []]
    for z in range(-12, 12):
        for x in range(-16, 16):
            p, q, r, s = point(x, z), point(x + 1, z), point(x, z + 1), point(x + 1, z + 1)
            for face in ((p, r, q), (r, s, q)):
                y = sum(v[1] for v in face) / 3
                facets[sum(y > t for t in (0.2, 0.8, 2.5, 3.6))].append(face)
    return facets


def cliffs():
    # Close the perimeter down to a flat plinth. Keep it separate from the
    # paint target so the test verifies projection against only one mesh.
    edges = {}
    for group in valley():
        for face in group:
            for a, b in zip(face, (*face[1:], face[0])):
                if (b, a) in edges:
                    del edges[b, a]
                else:
                    edges[a, b] = None
    layers = [[], [], []]
    for a, b in edges:
        for i, y in enumerate((0.35, -0.12, -1.45)):
            p, q = (a[0], y, a[2]), (b[0], y, b[2])
            layers[i].extend([(b, a, p), (p, q, b)])
            a, b = p, q
    return layers


def crown():
    def ring(height, radius, a):
        return radius * cos(a), height, radius * sin(a)

    result = []
    for y, radius in ((0.55, 0.68), (1.12, 0.53), (1.64, 0.38)):
        row = []
        for i in range(8):
            a = pi * i / 4 + y
            p, q = ring(y, radius, a), ring(y, radius, a + pi / 4)
            row.extend([((0, y + 1.03, 0), q, p), ((0, y - 0.09, 0), p, q)])
        result.append(row)
    return result


def fixture(work):
    path = work / "game"
    shutil.copytree(ROOT / "templates/basic3d", path)
    game = Project.load(str(path))
    (path / game.game["script"]).write_text(
        "return {start=function(c) c.state={} end, update=function(c) end}", encoding="utf-8"
    )
    model(path / HILL, ["ad8361", "d8ba72", "c59b56", "8c8c71", "7c716d"], valley())
    (path / GROUP).write_bytes(compile_instances([{"position": [i, i * 0.5, -i]} for i in range(73)]))
    model(path / "assets/cliffs.gltf", ["865f47", "6e4839", "493a41"], cliffs())
    model(path / "assets/larch.gltf", ["196050", "228473", "5db872"], crown())
    write_json(
        path / TREE,
        {
            "mesh": {"model": "assets/larch.gltf"},
            "children": {
                "trunk": {
                    "position": [0, 0.4, 0],
                    "scale": [0.22, 0.8, 0.22],
                    "mesh": {"model": "@cube", "color": "#633f38"},
                }
            },
        },
    )
    write_json(
        path / MAIN,
        {
            "name": "松风谷",
            "prefabs": {"Larch": {"source": TREE}},
            "camera3d": {"eye": [8, 13, 20], "target": [0, 1.7, 0], "fov": 44},
            "environment": {
                "sky": "#477ea3",
                "horizon": "#f7d8af",
                "ground": "#897274",
                "ambient": "#94b5d2",
                "sun": "#ffdeab",
                "direction": [-0.75, 0.68, 0.48],
                "intensity": 1.4,
                "shadows": True,
                "shadowSize": 44,
            },
            "entities": [
                {"id": "larch", "prefab": "Larch", "position": [0, 0.85, 0]},
                {"id": "hills", "mesh": {"model": HILL}, "body3d": {"shape": "mesh", "type": "static"}},
                {"id": "cliffs", "mesh": {"model": "assets/cliffs.gltf"}},
                {
                    "id": "lake",
                    "position": [0, -0.12, 0],
                    "scale": [31.8, 0.2, 23.8],
                    "mesh": {"model": "@cube", "color": "#3e96ab", "roughness": 0.35},
                },
            ],
        },
    )
    beds = [
        {
            "id": f"苗床_{i}",
            "mesh": {"model": "@cube", "color": "#997658" if i % 3 else "#7c5c4a"},
            "position": [(i % 16 - 7.5) * 2, 0.17, (i // 16 - 7.5) * 1.5],
            "scale": [1.55, 0.32, 1.2],
        }
        for i in range(256)
    ]
    write_json(
        path / NURSERY,
        {
            "name": "苗圃",
            "camera3d": {"eye": [8, 13, 20], "target": [0, 1, 0]},
            "entities": [
                {"id": "seedling", "mesh": {"model": "assets/larch.gltf"}, "position": [-15, 0.34, -11.25]},
                {"id": "garden", "mesh": {"model": "@cube", "color": "#789463"}, "scale": [34, 0.1, 26]},
                *beds,
                {"id": "小山", "mesh": {"model": HILL}, "position": [14, 0.5, 9], "scale": [0.03] * 3},
                {"id": "中心", "mesh": {"model": "@cube", "color": "#c69451"}, "scale": [0.4, 1.0, 0.4]},
            ],
        },
    )
    return game
