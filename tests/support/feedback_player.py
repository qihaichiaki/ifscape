"""Drive native and Web F8 panels, including real selection, annotation and text entry."""

from contextlib import contextmanager
import io

from tests.support import host
from PIL import Image
from tests.support.host import require
from tests.support.playtest_driver import Driver
from toolchain.projects.project import read_object


@contextmanager
def client(binary, platform, project, folder, feedback=None):
    session = (
        host.native(binary / (project.id + ".exe"), feedback=feedback)
        if platform == "windows"
        else host.browser(binary, test=False, route="?paused=1")
    )
    with session as player:
        d = Driver(player, folder)
        if feedback and platform == "web":
            d.tap("F8")
            d.open(feedback)
        yield d
    host.released(player.released)


def probe(driver, frames, key):
    driver.key(key, True)
    held = driver.state()
    require(key in held["input"]["keys"] and held["paused"], "Gameplay key did not reach the player")
    moved = driver.player.send({"op": "step", "frames": frames})["final"]
    driver.tap("F8")
    driver.key(key, False)
    paused = driver.wait(lambda s: s["playtest"]["open"] and s["paused"])
    require(
        paused["frame"] == moved["frame"] == frames and not paused["input"]["keys"], "Pause advanced or leaked input"
    )
    return paused


def editor(driver, game, out, expected, suffix=""):
    x, y = game["point"]
    plain = host.capture(driver.player, "unselected")
    before = driver.state()["resources"]["gpu"]
    driver.click(x, y)
    highlighted = host.capture(driver.player, "selected")
    inspected = driver.state()
    selected = inspected["playtest"]["selected"]
    after = inspected["resources"]["gpu"]
    require(
        all(before[k] == after[k] for k in ("objects", "textures", "textureBytesEstimate")),
        "Temporary picking resources retained",
    )
    require(selected == game["entity"], ("pick", x, y, selected, game["entity"]))
    driver.button("画框")
    driver.drag(x - 48, y - 44, x + 48, y + 44)
    driver.button("箭头")
    driver.drag(x - 190, y + 116, x - 52, y + 14)
    driver.button("撤销")
    driver.drag(x - 190, y + 116, x - 52, y + 14)
    description = driver.read(1)
    require(selected in description and "关联状态" in description, description[:200])
    driver.tap("R")
    driver.note(game["note"] + suffix)
    current = driver.state()
    require(
        current["playtest"]["marks"] == 2
        and current["frame"] == expected["frame"]
        and current["state"] == expected["state"]
        and not current["input"]["keys"]
        and not current["input"]["buttons"],
        "Panel input escaped",
    )
    if not suffix and isinstance(driver.player, host.Web):
        driver.player.page.screenshot(path=out / "editor.png")
    path = driver.save()
    record = read_object(path)
    require(driver.state()["input"]["mouse"] == current["input"]["mouse"], "Panel button moved game cursor")
    lx, ly, w, h = record["selection"]["bounds"]
    require(lx <= x <= lx + w and ly <= y <= ly + h, "Pick bounds miss the selected point")
    vx, vy, vw, vh = record["anchor"]["fit"]
    with Image.open(io.BytesIO(plain)) as a, Image.open(io.BytesIO(highlighted)) as b:
        require(list(a.size) == record["anchor"]["viewport"] and a.size == b.size, "Pick viewport mismatch")
        region = (
            int(vx + (lx - 7) * vw / 1280),
            int(vy + (ly - 7) * vh / 720),
            int(vx + (lx + w + 7) * vw / 1280),
            int(vy + (ly + h + 7) * vh / 720),
        )

        def mint(image):
            return sum(
                count
                for count, color in image.crop(region).convert("RGB").getcolors(1_000_000)
                if max(abs(v - ref) for v, ref in zip(color, (102, 240, 207))) < 5
            )

        require(mint(b) > mint(a) + 60, "No visible highlight near selected bounds")
    require(record["note"] == game["note"] + suffix and record["selection"]["id"] == selected, "Feedback mismatch")
    selection = record["selection"]
    linked = current["state"].get("entities", {}).get(selected)
    require(
        selection["state"] == linked and selection["entity"] == current["entities"][selected],
        "Object or script state differs from the selected frame",
    )
    if "binding" in game:
        require((linked, selection["resources"]) == game["binding"], "Unexpected object binding")
    else:
        require(linked is not None and selection["resources"], "Object or script state missing")
    for mark, kind, pos in zip(record["marks"], ("rect", "arrow"), [(x - 48, y - 44), (x - 190, y + 116)]):
        require(mark["kind"] == kind and all(abs(a - b) < 2 for a, b in zip(mark["from"], pos)), mark)
    require(
        record["anchor"]["frame"] == current["frame"] and record["anchor"]["ticks"] == current["playtest"]["ticks"],
        "Wrong feedback timestamp",
    )
    require(
        record["snapshot"]["state"] == current["state"] and record["snapshot"]["input"] == current["input"],
        "Stored state differs from the paused frame",
    )
    require(not record["requiresHistory"], "Ordinary play should be reproducible")
    return path, record
