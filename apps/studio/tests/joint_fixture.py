"""A motorised wooden gate and a cart on a low rail."""

from apps.studio.examples import copy_game
from apps.studio.tests.environment import ROOT
from toolchain.projects.project import read_object, write_json

SWING = dict(
    id="大门",
    type="hinge",
    a="post",
    b="door",
    anchor=[-1, 1, 0],
    axis=[0, 1, 0],
    limits=[-80, 80],
    motor=dict(speed=55, maxForce=140),
)
SLIDE = dict(
    id="rail",
    type="slider",
    a="track",
    b="cart",
    anchor=[0, 0.5, 2.1],
    axis=[1, 0, 0],
    limits=[-1.25, 1.25],
    motor=dict(speed=0.8, maxForce=120),
)


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    path = game.path / game.game["scene"]
    scene = read_object(path)
    scene["camera3d"] = dict(eye=[4.8, 4.5, 7.1], target=[0, 1, 0.7], fov=38)
    scene["environment"].update(sky="#7290b1", horizon="#f9dcc3", shadows=True, shadowSoftness=0.35)
    scene["prefabs"] = {"wagon": {"body3d": dict(type="dynamic", size=[0.6, 0.5, 0.72], density=12)}}
    entities = []

    def box(key, p, size, color, *, rigid=None, **props):
        entry = dict(id=key, position=p, scale=size, mesh=dict(model="@cube", color="#" + color), **props)
        if rigid is not None:
            entry["body3d"] = {"size": size, **rigid}
        entities.append(entry)

    box("ground", [0, -0.15, 0], [9, 0.3, 7], "556c74", rigid={})
    box("post", [-1, 1, 0], [0.18, 2.2, 0.32], "364960", rigid={})
    box("pillar", [1.08, 1, 0], [0.18, 2.2, 0.32], "364960")
    for x in (-1, 1.08):
        box("cap" + str(x), [x, 2.16, 0], [0.25, 0.12, 0.4], "c79c63")
    entities.append(
        dict(
            id="door",
            position=[0, 1, 0],
            body3d=dict(
                type="dynamic",
                size=[1.8, 1.8, 0.12],
                lockRotation=False,
                density=10,
                angularDamping=0.08,
                gravity=False,
            ),
        )
    )
    for i in range(6):
        box(f"board{i}", [-0.75 + i * 0.30, 0, 0], [0.28, 1.8, 0.12], "a3522c" if i % 2 else "b76535", parent="door")
    for i in (-1, 1):
        box("brace" + str(i), [0, i * 0.61, 0.095], [1.85, 0.13, 0.08], "443937", parent="door")
        box("pin" + str(i), [-0.96, i * 0.61, 0.095], [0.20, 0.19, 0.14], "ffbe70", parent="door")
    box("handle", [0.68, 0.02, 0.09], [0.08, 0.28, 0.1], "ffc67c", parent="door")
    box("track", [0, 0.14, 2.1], [3.8, 0.28, 0.42], "394961", rigid={})
    box("cart", [0, 0.55, 2.1], [0.6, 0.5, 0.72], "22ac9d", prefab="wagon")
    box("stop", [1.86, 0.38, 2.1], [0.14, 0.55, 0.54], "d89c4c", rigid={})
    entities.append(dict(id="trigger", position=[0, 1, -2], body3d=dict(sensor=True)))
    scene.update(entities=entities, joints3d=[SWING])
    write_json(path, scene)
    (game.path / game.game["script"]).write_text("return { update = function(c) end }", encoding="utf-8")
    return game
