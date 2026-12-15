"""Exercise atlas filtering, orientation and hot-reload rollback on both real GPUs."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile

from host import ROOT, Native, browser, capture, native, require
from tools.cli.project import Project, VERSION, build, scratch_dir, write_json
from PIL import Image


def patch(host, game):
    if not isinstance(host, Native):
        return host.page.evaluate("data=>window.ifscape.patch('game.json',data,'reloadData')", game)
    path = host.exe.parent / "data/game.json"
    old = path.read_bytes()
    path.write_bytes(json.dumps(game).encode())
    try:
        status = host.send({"op": "reloadData"})
    except Exception:
        path.write_bytes(old)
        raise
    if not status["ok"]:
        path.write_bytes(old)
    return status


def check(host, manifest, directory):
    directory.mkdir(parents=True, exist_ok=False)
    record = {}
    def sample(name):
        data = capture(host, name)
        (directory / (name + ".png")).write_bytes(data)
        record[name] = hashlib.sha256(data).hexdigest()
        return Image.open(io.BytesIO(data)).convert("RGB")

    first = host.send({"op":"pause", "value": True}, {"op":"reset"},
                      {"op":"key", "key":"SPACE", "down":True}, {"op":"step","frames":1})
    require(first["ok"], first["errors"])
    image = sample("nearest")
    w,h = image.size
    scale = min(w/320,h/180)
    def px(im,x,y):
        return im.getpixel((int((w-320*scale)/2+x*scale), int((h-180*scale)/2+y*scale)))
    red, green, blue = (255,0,0), (0,255,0), (0,0,255)
    for dx in range(64):
        normal = red if dx<32 else green
        flipped = green if dx<32 else red
        for x,y,color in ((144,64,normal), (144,104,flipped), (216,64,blue), (216,104,flipped)):
            value = px(image, x+dx+.5, y)
            require(value == color, (x+dx,y,value,color))
    flashes = [px(image,124,y) for y in (60,100,122)]
    for actual, expected in zip(flashes, ((128,128,128),(136,144,152),(255,255,255))):
        require(max(abs(a-b) for a,b in zip(actual,expected))<=1, ("RGB or opacity changed",actual,expected))
    sample("repeat")
    state = host.send({"op":"snapshot"})["final"]
    require(record["nearest"] == record["repeat"] and state["state"] == first["final"]["state"]
            and state["events"] == first["final"]["events"], "Repeated drawing changed state or pixels")
    invalid = patch(host, dict(manifest, pixelArt="false"))
    require(not invalid["ok"] and "pixelArt" in str(invalid["errors"]) and
            invalid["final"]["generation"] == state["generation"], "Invalid sampling mode was committed")
    changed = patch(host, dict(manifest, pixelArt=False))
    require(changed["ok"] and changed["reload"]["pixelArtChanged"] and
            not changed["reload"]["reusedGraphics"], changed.get("reload"))
    linear = sample("linear")
    r,g,b = px(linear,175.5,64)
    require(0<r<255 and 0<g<255 and b==0, ("Expected a red/green blend", r,g,b))
    restored = patch(host, manifest)
    require(restored["ok"] and restored["reload"]["mode"]=="full", restored.get("reload"))
    host.send({"op":"key","key":"SPACE","down":True},{"op":"step","frames":1})
    sample("restored")
    require(record["nearest"]==record["restored"], "Restored atlas differs")
    return {"size":[w,h], "samples":256, "mixed":[r,g,b], "flashes":flashes, "images":record}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    project = Project.load(str(ROOT / "tests/platform2d"))
    report = {"version": VERSION, "platforms": {}}
    for platform in ("windows","web"):
        binary = build(project, platform, args.work.resolve() / platform, clean=False, no_build=False,
                       quiet=True, jobs=args.jobs)
        with tempfile.TemporaryDirectory(prefix="filter-",dir=scratch_dir()) as root:
            tree = Path(root)/"player"
            shutil.copytree(binary,tree)
            with (native(tree / "platform_probe.exe") if platform=="windows" else browser(tree)) as host:
                result = check(host, project.game, args.reports / platform)
            result["released"] = host.released
        report["platforms"][platform] = result
    report["ok"] = True
    write_json(args.reports / "render.json", report)
    print(json.dumps(report))


if __name__=="__main__":
    main()
