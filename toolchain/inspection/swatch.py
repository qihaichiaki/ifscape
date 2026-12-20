"""Platform-neutral material previews. Display and crop the player output at the caller."""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from math import isfinite
from pathlib import Path

from toolchain.assets.materials import problems

SHAPES = ("sphere", "tile")
VERSION = 2


@lru_cache(maxsize=1)
def _rig():
    root = Path(__file__).with_name("swatches")
    rig, resources = {}, {}
    for file in ("sphere.glb", "tile.glb", "target.glb", "studio.ibl"):
        path = root / file
        data = path.read_bytes()
        key = "assets/_ifscape_swatch/" + sha256(data).hexdigest() + path.suffix
        resources[key] = data
        rig[path.stem] = key
    return rig, resources


def assets():
    """Content-addressed helper assets to mount in a private inspection player."""
    return dict(_rig()[1])


def sheet(settings, *, columns=1, rows=1, aspect=1.0, angle=0.0, shape="sphere"):
    """Build an isolated observe request. aspect is the width/height of one cell."""
    if shape not in SHAPES or not all(type(i) is int and 1 <= i <= 64 for i in (columns, rows)):
        raise ValueError("Choose sphere or tile and a grid of up to 64 cells")
    if not 1 <= len(settings) <= columns * rows <= 64 or not 0.1 <= aspect <= 10 or not isfinite(angle):
        raise ValueError("Invalid swatch count, aspect ratio or angle")
    rig = _rig()[0]
    # All cells share the same orthographic rays and illumination. Do not
    # let one sample tint, reflect, occlude or cast shadows on another.
    additions, targets = [], []
    height = 2.28 / min(1.0, aspect)
    width = height * aspect
    for i, slot in enumerate(settings):
        for field, message in problems(slot, library=True):
            raise ValueError(f"sample {i}/{field}: {message}")
        x = (i % columns + 0.5 - columns * 0.5) * width
        y = (rows * 0.5 - i // columns - 0.5) * height
        rotation = [12, angle % 360, -28] if shape == "sphere" else [-6, (angle + 12) % 360, 0]
        additions.append(
            dict(
                id=f"sample{i}",
                position=[x, y, 0],
                rotation=rotation,
                mesh=dict(model=rig[shape], materials={"surface": dict(slot)}),
            )
        )
        if slot.get("refraction", 0) > 0:
            targets.append(dict(id=f"target{i}", position=[x, y, 0], mesh=dict(model=rig["target"])))
    return dict(
        isolated=True,
        additions=additions + targets,
        camera3d=dict(
            eye=[0, 0, 6], target=[0, 0, 0], up=[0, 1, 0], near=0.08, far=15, ortho=True, height=height * rows
        ),
        environment=dict(
            ibl=rig["studio"],
            iblIntensity=1,
            iblBackground=0,
            sky="#232730",
            horizon="#232730",
            ground="#232730",
            ambient="#bcc6d4",
            sun="#fff6ed",
            direction=[-0.56, 0.72, 0.68],
            intensity=1.45,
            shadows=False,
            ambientOcclusion=0,
            reflections=0,
            # Explicit mirror slots still trace even when global reflections
            # are off. Restrict them to the sample's own near field; the IBL
            # covers farther directions. Transmission uses the camera far plane.
            reflectionDistance=0.1,
            haze=0,
            clouds=0,
            bloom=0,
            vignette=0,
            filmic=True,
            contrast=0.93,
            exposure=0.2,
            samples=4,
            temporalAA=False,
            fxaa=False,
        ),
    )
