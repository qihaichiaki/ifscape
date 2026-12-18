"""Wall-clock soak of extracted native and ordinary Web players, without time acceleration."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from statistics import median
import tempfile
import time
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, VERSION, GAMES, PLATFORMS, extract, game, now
from toolchain.build.package import sha256
from toolchain.projects.project import read_object, scratch_dir, write_json
from PIL import Image, ImageStat


def setup(name):
    if name == "tide":
        return read_object(game(name).path / "tests/visual/reef.json")["steps"]
    if name == "vale":
        return [{"op": "tap", "key": "ENTER"}, {"op": "key", "key": "W", "down": True},
                {"op": "advance", "frames": 85}, {"op": "key", "key": "W", "down": False},
                {"op": "advance", "frames": 15}]
    return [{"op": "tap", "key": "H"}, {"op": "tap", "key": "SPACE"}]


def observe(player, name, *steps):
    reply = player.send(*steps)
    require(reply["ok"], reply["errors"])
    final = reply["final"]
    require(final["version"] == VERSION and final["running"] and not final["paused"], name)
    require(not final["errors"] and not final["warnings"], [name, final["errors"], final["warnings"]])
    state = final["state"]
    if name == "lumenrelay":
        require(state["level"] == 1 and state["turns"] == 1 and state["lit"] == 3, state)
    else:
        require(state["phase"] == "playing", state)
    return final


def snapshot(final, seconds):
    perf, assets = final["performance"], final["resources"]
    return {"elapsed": round(seconds, 3), "generation": final["generation"],
            "frame": final["frame"], "renders": perf["renderedFrames"], "dropped": perf["droppedSteps"],
            "fps": round(perf["fps"], 2), "memory": perf["memoryBytes"], "memoryKind": perf["memoryKind"],
            "particles": final["particles"], "entities": len(final["entities"]),
            "gpuObjects": assets["gpu"]["objects"], "textureBytes": assets["gpu"]["textureBytesEstimate"],
            "files": assets["count"], "assetBytes": assets["bytes"], "decodedBytes": final["audio"]["decodedBytes"]}


def summarize(samples):
    first, last = samples[0], samples[-1]
    memory = [item["memory"] for item in samples[1:]]
    n = min(len(memory)//2 or 1, 8)
    stable = {key: sorted({s[key] for s in samples[1:]}) for key in
              ("generation", "gpuObjects", "textureBytes", "files", "assetBytes", "decodedBytes")}
    require(all(len(values) == 1 for values in stable.values()), f"Resource drift: {stable}")
    return {"elapsedSeconds": last["elapsed"], "ticks": last["frame"]-first["frame"],
            "renders": last["renders"]-first["renders"], "dropped": last["dropped"]-first["dropped"],
            "fpsRange": [min(s["fps"] for s in samples[1:]), max(s["fps"] for s in samples[1:])],
            "memoryKind": last["memoryKind"], "memoryPeakSample": max(memory),
            "memoryEarlyMedian": median(memory[:n]), "memoryLateMedian": median(memory[-n:]),
            "stable": stable, "samples": samples}


def exercise(args, name, root):
    native, web = root / "windows", root / "web"
    packages = {platform: extract(args.dist, name+"-"+platform, root / platform) for platform in PLATFORMS}
    with host.native(native / (name + ".exe"), paused=False) as windows, host.browser(web, test=False) as browser:
        browser.page.keyboard.press("ShiftLeft")  # activate Web Audio via a real browser gesture
        players = {"windows": windows, "web": browser}
        series, result = {}, {"packages": packages, "browser": browser.version}
        for platform, player in players.items():
            initial = observe(player, name, {"op": "reset"}, *setup(name))
            series[platform] = [snapshot(initial, 0)]
        start = time.monotonic()
        end = start + args.seconds
        next_sample = start
        while next_sample < end:
            next_sample = min(end, next_sample + args.interval)
            time.sleep(max(0, next_sample - time.monotonic()))
            for platform, player in players.items():
                current = observe(player, name, {"op": "inspect"})
                sample = snapshot(current, time.monotonic()-start)
                previous = series[platform][-1]
                require(sample["frame"] > previous["frame"] and sample["renders"] > previous["renders"],
                        (name, platform, previous, sample))
                require(sample["generation"] == previous["generation"], "Unexpected scene restart")
                require(current["audio"]["activated"], (name, platform, "inactive audio"))
                series[platform].append(sample)
            write_json(args.progress / (name + ".json"), series)
            if len(series["windows"]) == 2 or (len(series["windows"])-1) % 10 == 0:
                print(name, round(time.monotonic()-start, 1), "seconds", [seq[-1]["frame"] for seq in series.values()],
                      flush=True)
        for platform, player in players.items():
            summary = result[platform] = summarize(series[platform])
            frame = host.capture(player, "last")
            with Image.open(BytesIO(frame)) as image:
                require(max(ImageStat.Stat(image.convert("RGB")).stddev) > 8, "Flat end frame")
            dest = args.reports / "soak" / (name + "-" + platform + ".png")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(frame)
            summary["screenshot"] = {"file": dest.relative_to(args.reports).as_posix(), "sha256": sha256(dest)}
    for platform, player in players.items():
        result[platform]["released"] = player.released
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/soak")
    parser.add_argument("--progress", type=Path, default=ROOT / ".local/reports/local/soak-progress")
    parser.add_argument("--seconds", type=int, default=7200)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--lumen", action="store_true", help="include the independent LumenRelay archives")
    args = parser.parse_args()
    require(1 <= args.interval <= args.seconds and args.seconds % args.interval == 0, "Use whole intervals")
    targets = (*GAMES, "lumenrelay") if args.lumen else GAMES
    report = {"version": VERSION, "startedUtc": now(), "durationSeconds": args.seconds,
              "intervalSeconds": args.interval, "games": {}}
    with tempfile.TemporaryDirectory(prefix="soak-", dir=scratch_dir()) as tmp:
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            workers = {pool.submit(exercise, args, name, Path(tmp) / name): name for name in targets}
            for future in as_completed(workers):
                name = workers[future]
                try:
                    report["games"][name] = future.result()
                except Exception as error:
                    write_json(args.progress / (name + "-failed.json"), {"utc": now(), "error": str(error)})
                    raise
                write_json(args.progress / (name + "-completed.json"), report["games"][name])
                print(name, "closed cleanly", flush=True)
    report.update(finishedUtc=now(), ok=True)
    write_json(args.reports / "soak.json", report)


if __name__ == "__main__":
    main()
