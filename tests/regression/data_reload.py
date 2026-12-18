"""Check and time reloadData against a full reload in the same paused player."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import shutil
import statistics
import tempfile
from time import perf_counter
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import require
from tests.support.package_support import GAMES, PLATFORMS, VERSION, game, now
from toolchain.inspection.compare import OBSERVATIONS
from toolchain.projects.project import read_object, scratch_dir, write_json
from PIL import Image, ImageChops


def patch(player, changes, op="reloadData"):
    if isinstance(player, host.Web):
        payload = {key: base64.b64encode(data).decode() for key, data in changes.items()}
        return player.page.evaluate("""([files, op]) => {
            const updates = {};
            for (const [key, data] of Object.entries(files))
                updates[key] = Uint8Array.from(atob(data), c => c.charCodeAt(0));
            return ifscape.patchFiles(updates, op);
        }""", [payload, op])
    folder = player.exe.parent / "data"  # only a private test copy
    saved = {folder / key: (folder / key).read_bytes() for key in changes}
    accepted = False
    try:
        for key, data in changes.items():
            (folder / key).write_bytes(data)
        result = player.send({"op": op})
        accepted = result.get("reload", {}).get("accepted", False)
        return result
    finally:
        if not accepted:
            for path, data in saved.items():
                path.write_bytes(data)


def mean_rgb(a, b):
    with Image.open(io.BytesIO(a)) as left, Image.open(io.BytesIO(b)) as right:
        require(left.size == right.size == (1280, 720), "Unexpected framebuffer")
        delta = ImageChops.difference(left.convert("RGB"), right.convert("RGB"))
        return sum(i % 256 * n for i, n in enumerate(delta.histogram())) / (3 * delta.width * delta.height)


def simulation(state):
    return {k: v for k, v in state.items() if k not in (*OBSERVATIONS, "generation")}


def resources(state):
    data, audio = state["resources"], state["audio"]
    gpu = data["gpu"]
    require(len(data["files"]) == data["count"] and sum(data["files"].values()) == data["bytes"],
            "Inconsistent combined cache inventory")
    return {"files": data["count"], "bytes": data["bytes"], "pcm": audio["decodedBytes"],
            "objects": gpu["objects"], "textures": gpu["textures"], "models": gpu.get("stage", {}).get("modelCount")}


def exercise(player, source, out, runs, cycles):
    def accepted(reply):
        require(reply["ok"] and reply["reload"]["accepted"], reply["errors"])
        state = reply["final"]
        require(state["paused"] and state["frame"] == 0 and state["seed"] == initial["seed"], "Bad restart")
        return state

    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()

    cfg = read_object(source / "game.json")
    level = cfg["scene"]
    scene = read_object(source / level)
    original = {name: (source / name).read_bytes() for name in ("game.json", level)}
    if cfg["id"] == "tide":
        camera, parameter, zoom, volume = "camera2d", "zoom", 1.25, "masterVolume"
    else:
        camera, parameter, zoom, volume = "camera3d", "fov", 59, "volume"
    cfg["config"][volume] = .25
    scene[camera][parameter] = zoom
    changed = {"game.json": encode(cfg), level: encode(scene)}
    title = "assets/ui/title.png"
    sound = next(p for p in cfg["preload"] if p.endswith(".wav"))
    scene["entities"].append({"id": "missingTexture", "sprite": {"texture": "assets/not-loaded.png"}})
    invalid = {"manifest": {"game.json": b"{"}, "scene": {level: b"{"},
               "binding": {level: encode(scene)}, "image": {title: b"invalid"}, "audio": {sound: b"invalid"}}
    if cfg["id"] == "tide":
        # Journey emits a textured bubble in start(). Remove it from preload
        # so only the particle itself can trigger first-frame validation.
        bubble = "assets/world/bubble.png"
        manifest = read_object(source / "game.json")
        manifest["preload"].remove(bubble)
        invalid["particle"] = {"game.json": encode(manifest), bubble: b"invalid"}

    out.mkdir(parents=True, exist_ok=True)
    initial = player.send({"op": "pause", "value": True})["final"]
    require(initial["version"] == VERSION and initial["frame"] == 0, "Wrong player build")
    start = host.capture(player, "before")
    (out / "before.png").write_bytes(start)
    active = player.send({"op": "step", "frames": 7})["final"]
    require(active["frame"] == 7, "Step failed")
    baseline = host.capture(player, "pending")
    failures = {}
    for name, update in invalid.items():
        reply = patch(player, update)
        require(not reply["ok"] and not reply["reload"]["accepted"] and reply["errors"], name)
        held = reply["final"]
        require(held["generation"] == active["generation"] and simulation(held) == simulation(active),
                f"{name} changed the running session")
        require(resources(held) == resources(active), f"{name} retained resources")
        delta = mean_rgb(baseline, host.capture(player, name))
        require(delta < .001, f"{name} changed the previous frame")
        if name in ("image", "audio"):
            require(reply["reload"]["mode"] == "full" and reply["reload"]["changedFile"] in update, name)
        if name == "particle":
            require(initial["particles"] and "bubble.png" in str(reply["errors"]), "Particle was not checked")
        failures[name] = {"message": host.report_error(player, reply["errors"][0])[:200],
                          "retainedMeanRGB": delta, "reload": reply["reload"]}
    require(player.send({"op": "step", "frames": 1})["final"]["frame"] == 8, "Old gameplay stopped")

    samples = {"reloadData": [], "reload": []}
    frames, reference = {}, None
    for i in range(runs):
        for op in (list(samples) if i % 2 == 0 else reversed(samples)):
            before = accepted(patch(player, original))
            require(simulation(before) == simulation(initial), "Original session drift")
            t0 = perf_counter()
            reply = patch(player, changed, op)
            t1 = perf_counter()
            image = host.capture(player, op)
            t2 = perf_counter()
            after = accepted(reply)
            info = reply["reload"]
            require(after["generation"] == before["generation"] + 1 and after[camera][parameter] == zoom and
                    after["config"][volume] == after["audio"]["volume"] == .25, "Edits not applied at frame zero")
            if op == "reloadData":
                require(info["mode"] == "data" and info["reusedGraphics"] and info["reusedClips"] > 0
                        and info["checkedFiles"] > 0 and info["checkedBytes"] > 0, info)
            else:
                require(info["mode"] == "full" and not info["reusedGraphics"] and info["reusedClips"] == 0, info)
            if reference is None:
                reference = simulation(after)
            require(simulation(after) == reference, "Hot and full states differ")
            if op not in frames:
                frames[op] = image
                (out / (op + ".png")).write_bytes(image)
            require(mean_rgb(image, frames["reloadData"]) < .001, "Hot and full pixels diverged")
            samples[op].append({**info, "patchRoundTripMs": 1000 * (t1-t0), "editToPngMs": 1000 * (t2-t0)})
    effect = mean_rgb(start, frames["reloadData"])
    require(effect > 1, "Camera change was not visible")
    medians = {op: {key: statistics.median(s[key] for s in rows)
                    for key in ("elapsedMs", "patchRoundTripMs", "editToPngMs")} for op, rows in samples.items()}

    counts = {}
    for i in range(cycles):
        key = "original" if i % 2 == 0 else "changed"
        reply = patch(player, original if i % 2 == 0 else changed)
        state = accepted(reply)
        sample = resources(state)
        require(reply["reload"]["reusedGraphics"] and sample == counts.setdefault(key, sample), "Cache growth")
        require(simulation(state) == (simulation(initial) if i % 2 == 0 else reference), "State drift")

    accepted(patch(player, original))
    reply = patch(player, {title: (source / "assets/ui/muted.png").read_bytes()})
    accepted(reply)
    require(reply["reload"]["mode"] == "full" and reply["reload"]["changedFile"] == title,
            "Changed image used old GPU cache")
    texture = host.capture(player, "texture")
    texture_effect = mean_rgb(start, texture)
    require(texture_effect > .1, "Changed texture did not reach the framebuffer")
    (out / "texture.png").write_bytes(texture)
    restored = accepted(patch(player, {title: (source / title).read_bytes()}))
    require(simulation(restored) == simulation(initial) and mean_rgb(start, host.capture(player, "restored")) < .001,
            "Restore did not recover original session")

    # Rebind one sprite to three existing images absent from the opening scene.
    # Keep all three files on disk. Only the referenced one belongs in memory.
    unused = ("loss", "win", "pause_title") if cfg["id"] == "tide" else ("done", "plume", "rule")
    textures = [f"assets/ui/{name}.png" for name in unused]
    manifest = read_object(source / "game.json")
    for path in textures:
        manifest["preload"].remove(path)
    base = accepted(patch(player, {"game.json": encode(manifest)}))
    common = set(base["resources"]["files"])
    require(common.isdisjoint(textures), "Expected three unused textures")
    scene = read_object(source / level)
    sprite = {"size": [120, 80], "layer": 222}
    scene["entities"].append({"id": "probe", "position": [880, 470, 0], "sprite": sprite})
    switches = []
    for path in (*textures, textures[0]):
        sprite["texture"] = path
        response = patch(player, {level: encode(scene)})
        state = accepted(response)
        info = response["reload"]
        require(info["mode"] == "data" and not info["reusedGraphics"] and info["reusedClips"] > 0, info)
        require(set(state["resources"]["files"]) == common | {path}, "Stale or missing media dependency")
        sample = resources(state)
        require(not switches or sample["textures"] == switches[0]["textures"], "Unbounded texture cache")
        switches.append({"texture": path, **sample})
    unbound = accepted(patch(player, {level: original[level]}))
    require(set(unbound["resources"]["files"]) == common, "Unbound sprite retained media")

    # An unlisted WAV used by Game::start must not live in a reusable preload pool.
    manifest = read_object(source / "game.json")
    music = initial["audio"]["music"]
    manifest["preload"].remove(music)
    update = {"game.json": encode(manifest)}
    first = accepted(patch(player, update))
    next_audio = patch(player, update)
    second = accepted(next_audio)
    dynamic = next_audio["reload"]
    require(dynamic.get("dynamicMedia") and dynamic["mode"] == "full" and dynamic["reusedClips"] == 0 and
            first["audio"]["music"] == second["audio"]["music"] == music and resources(first) == resources(second),
            "Dynamic audio retained stale clips")
    final = accepted(patch(player, original))
    require(simulation(final) == simulation(initial) and resources(final) == resources(initial), "Restore drift")
    return {"seed": initial["seed"], "failures": failures, "samples": samples, "median": medians,
            "mediaSwitches": switches, "unlistedAudio": dynamic,
            "cycles": cycles, "resources": counts, "cameraMeanRGB": effect, "textureMeanRGB": texture_effect,
            "fullVsDataMeanRGB": mean_rgb(frames["reload"], frames["reloadData"]),
            "png": {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
                    for name in ("before.png", "reloadData.png", "reload.png", "texture.png")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=host.ROOT / ".local/build")
    parser.add_argument("--reports", type=Path, default=host.ROOT / ".local/reports/local/data-reload")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--cycles", type=int, default=20)
    parser.add_argument("--game", choices=GAMES, action="append")
    args = parser.parse_args()
    require(args.runs >= 1 and args.cycles >= 2, "Expected >=1 run and >=2 cycles")
    report = {"version": VERSION, "startedUtc": now(), "runs": args.runs, "players": {},
              "timing": "elapsedMs is runtime replacement only. Round trip includes local file or MEMFS edit and "
                        "host IPC. editToPngMs also includes a separate synchronized draw, PNG encoding and readback."}
    for name in args.game or GAMES:
        for platform in PLATFORMS:
            key = name + "-" + platform
            with tempfile.TemporaryDirectory(prefix="data-reload-", dir=scratch_dir()) as path:
                tree = Path(path) / "player"
                shutil.copytree(args.build / name / platform / "bin", tree)
                with (host.native(tree / f"{name}.exe") if platform == "windows" else host.browser(tree)) as client:
                    result = exercise(client, game(name).path, args.reports / key, args.runs, args.cycles)
                result["released"] = client.released
                report["players"][key] = result
                print(key, result["median"], flush=True)
    report.update(ok=True, finishedUtc=now())
    write_json(args.reports / "data-reload.json", report)


if __name__ == "__main__":
    main()
