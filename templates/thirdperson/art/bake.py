"""Rebuild the original glTF assets and PCM sounds. Leaves the scene and scripts alone."""

from argparse import ArgumentParser
from pathlib import Path
import sys


def generate():
    from toolchain.assets import BinaryScene
    import courier
    import station
    import chimes
    import sky

    materials = {
        "lamp": {"roughness": 0.36, "emissive": [0.08, 1.43, 1.35]},
        "sun": {"roughness": 0.4, "emissive": [2, 0.88, 0.12]},
        "glass": {"metallic": 0.32, "roughness": 0.18},
        "flag": {"roughness": 0.84, "doubleSided": True, "ifscape": {"sway": 0.11, "pin": True, "transmission": 0.2}},
    }

    def model(mesh, rig=None):
        return BinaryScene(mesh, rig=rig, materials=materials, generator="Ifscape / Sky Courier").bytes()

    yield "models/courier.glb", model(*courier.courier())
    yield "models/ferry.glb", model(station.deck(ferry=True))
    yield "models/packet.glb", model(*sky.packet())
    yield "models/gull.glb", model(*sky.gull())
    for builder in (
        station.deck,
        station.pier,
        station.lamp,
        station.stamp,
        station.bell,
        station.pillar,
        station.gate,
        station.postbox,
        station.pennant,
        station.tower,
        station.rock,
        station.cords,
        station.garden,
        station.compass,
        station.winch,
        station.cables,
        station.paper,
        station.launch,
    ):
        yield f"models/{builder.__name__}.glb", model(builder())
    for name, wave in chimes.render():
        yield f"sound/{name}.wav", wave


def main():
    sys.dont_write_bytecode = True
    project = Path(__file__).resolve().parents[1]
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, default=project.parents[1], help="Ifscape root, containing toolchain/")
    parser.add_argument("--check", action="store_true", help="verify the existing files without overwriting")
    options = parser.parse_args()
    sys.path.insert(0, str(options.engine.resolve()))
    from toolchain.paths import TOOLS

    sys.path.insert(0, str(TOOLS / "python"))
    for name, data in generate():
        path = project / "assets" / name
        if options.check:
            if not path.is_file() or path.read_bytes() != data:
                raise SystemExit(f"Out of date: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        print(f"{name:24} {len(data):8} bytes")


if __name__ == "__main__":
    main()
