"""An asset reached from a prefab, a scene and the project preload list."""

from io import BytesIO
from pathlib import Path
import shutil
import wave

from apps.studio.tests.environment import ROOT
from toolchain.projects.project import Project, write_json

ART = "assets/图样/信标.png"
NEW = "assets/岛 #2/信标 01.png"
SET = "assets/图样/条纹.png"
KIT = "assets/kits/bridge.prefab.json"
SCENE = "scenes/main.json"


def imports():
    from PIL import Image

    picture, sound = BytesIO(), BytesIO()
    Image.new("RGB", (40, 30), "#698093").save(picture, "JPEG")
    with wave.open(sound, "wb") as clip:
        clip.setparams((2, 2, 44100, 0, "NONE", ""))
        clip.writeframes(b"\0\0\0\0" * 44100 * 20)  # Deliberately larger than one request chunk.
    return {
        "灯架.glb": (ROOT / "templates/thirdperson/assets/models/lamp.glb").read_bytes(),
        "色卡.png": (ROOT / "templates/2d/assets/pilot.png").read_bytes(),
        "雾岸.jpg": picture.getvalue(),
        "静默.wav": sound.getvalue(),
        "双音.ogg": (ROOT / "tests/fixtures/media/pair.ogg").read_bytes(),
    }


def fixture(work: Path):
    root = work / "game"
    (root / "assets/scripts").mkdir(parents=True)
    (root / "assets/图样").mkdir()
    (root / "assets/scripts/main.lua").write_text("return {update=function() end}\n", encoding="utf-8")
    for name in (ART, SET):
        shutil.copyfile(ROOT / "templates/2d/assets/pilot.png", root / name)
    write_json(
        root / "game.json",
        dict(
            id="harbour",
            title="灯港",
            width=768,
            height=432,
            scene=SCENE,
            script="assets/scripts/main.lua",
            preload=[ART],
        ),
    )

    def panel(texture):
        return dict(model="@cube", materials={"*": dict(albedo=texture)})

    write_json(root / KIT, {"mesh": panel(ART)})
    write_json(
        root / SCENE,
        {
            "name": "码头",
            "camera3d": dict(eye=[0, 1.1, 4], target=[0, 0, 0], fov=42),
            "prefabs": {"Bridge": {"source": KIT}},
            "entities": [
                dict(id="lamp", position=[-1.3, 0, 0], mesh=panel(ART)),
                dict(id="gate", prefab="Bridge"),
                dict(id="sign", position=[1.3, 0, 0], mesh=panel(SET)),
            ],
        },
    )
    return Project.load(str(root))
