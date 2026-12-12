"""Replay the four original v0.1.1 recordings against the original players and current matching test hosts.

Run from the source root with --old <v0.1.1 dist> --dist <current dist> --reports <batch>.
The old Review ZIP supplies the inputs when historical reports are absent from Source.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import zipfile

import host
from host import ROOT, require
from package_support import VERSION, PLATFORMS, extract, game, now, run
from playtest_driver import Driver
from tools.cli.compare import OBSERVATIONS, differences
from tools.cli.package import sha256
from tools.cli.project import parse_object, read_object, scratch_dir, write_json
from tools.cli.replay import validate_replay
from tools.evidence import personal

PREVIOUS = "0.1.1"
IGNORED = (*OBSERVATIONS, "version", "generation")
# Original unmodified bytes in reports/v0.1.1/traces and the corresponding Review ZIP.
TRACES = {
    "tide-windows": "5d921ab955bf6c08274e777ba3ae1f989e85517353c868153ab77feb9144c6c1",
    "tide-web": "15c39a91c92e1abb7372cc501c68ca500e5a78d9c05fb4fd48f46344066a41c0",
    "vale-windows": "afaa46d60b8eed4db0c24e66c602de15f196add9f35c6fb76ded6b7a5a2fd206",
    "vale-web": "e81b04ed5eb5152a1e83776d7184db9e50632b985d5970e031ede7a5ed490501",
}


def recording(old, name, project):
    member = f"traces/{name}.json"
    report = ROOT / "reports" / ("v" + PREVIOUS) / member
    if report.is_file():
        raw = report.read_bytes()
        origin = report.relative_to(ROOT).as_posix()
    else:
        prefix = f"Ifscape-v{PREVIOUS}-Review"
        with zipfile.ZipFile(old / (prefix + ".zip")) as archive:
            raw = archive.read(prefix + "/" + member)
        origin = prefix + ".zip/" + prefix + "/" + member
    digest = hashlib.sha256(raw).hexdigest()
    require(digest == TRACES[name], f"Original recording changed: {origin}")
    script = parse_object(raw, origin)
    validate_replay(project, script, origin)
    steps = script["steps"]
    ticks = sum(s["frames"] for s in steps if s["op"] == "advance")
    require(script["recordedWith"] == PREVIOUS and ticks == script["recordedTicks"] > 0, origin)
    return script, {"script": origin, "scriptSha256": digest, "bytes": len(raw), "ticks": ticks,
                    "operations": len(steps), "events": dict(Counter(s["op"] for s in steps)),
                    "scene": script["scene"], "seed": script["seed"], "targets": {}}


def unpack(dist, stem, folder):
    manifest = dist / (stem + ".manifest.json")
    metadata = read_object(manifest)
    require(f"{metadata['project']}-{metadata['platform']}" == stem, f"Wrong package owner for {stem}")
    require(not any(personal(path) for path in metadata["files"]), f"Personal files in {stem}")
    info = extract(dist, stem, folder)
    info["manifestSha256"] = sha256(manifest)
    return info


def web_project(folder):
    """Check the embedded resource index as well as the visible browser controls."""
    archive = folder / "game.data"
    with archive.open("rb") as data:
        require(data.read(8) == b"IFSRES1\n", "Unknown Web resource archive")
        length, = struct.unpack("<I", data.read(4))
        require(0 < length <= archive.stat().st_size - 12, "Invalid Web resource index")
        entries = json.loads(data.read(length))
        project = None
        for name, size, digest in entries:
            require(name != "engine/playtest.json" and not personal(name), f"Unexpected Web resource: {name}")
            if name == "game.json":
                raw = data.read(size)
                require(project is None and hashlib.sha256(raw).hexdigest() == digest, "Wrong embedded game.json")
                project = parse_object(raw, name)
            else:
                data.seek(size, 1)
        require(project and data.tell() == archive.stat().st_size, "Incomplete Web resource archive")
    return project


def ordinary(stem, folder, temp):
    name, platform = stem.rsplit("-", 1)
    if platform == "windows":
        project = read_object(folder / "data/game.json")
        require(not (folder / "data/engine/playtest.json").exists(), f"Development metadata in {stem}")
        session = host.native(folder / (name + ".exe"), paused=True)
    else:
        project = web_project(folder)
        # In ?test=1 even a development build would skip creating its panel.
        session = host.browser(folder, test=False)
    require(project["id"] == name, f"Wrong game in {stem}")
    with session as player:
        driver = Driver(player, temp)
        samples = []
        for phase in ("startup", "afterF8"):
            if phase == "afterF8":
                driver.tap("F8")
            state = driver.state()
            require(state["version"] == VERSION and state["running"] and not state["errors"], (stem, phase))
            require("playtest" not in state, f"Development panel in {stem} at {phase}")
            if platform == "web":
                fields = player.page.locator("#ifscape-note, #ifscape-details, #ifscape-import").count()
                require(fields == 0, f"Development DOM in {stem} at {phase}")
            samples.append({"phase": phase, "frame": state["frame"], "paused": state["paused"]})
        require(samples[0]["paused"] == samples[1]["paused"], f"F8 changed pause in ordinary {stem}")
    return {"version": state["version"], "project": name, "platform": platform,
            "host": player.version if platform == "web" else "hidden GLFW",
            "playtest": False, "developmentMetadata": False, "samples": samples, "released": player.released}


def replay(project, platform, folder, script, temp, expected):
    # Send the original event sequence unchanged, with no inserted assertions or capture steps.
    report = run(project, platform, folder, script, temp, render=True)
    state = report["final"]
    require(report["version"] == state["version"] == expected, "Wrong player version")
    require(state["running"] and state["frame"] == script["recordedTicks"] and
            state["scene"] == script["scene"] and state["seed"] == script["seed"], "Wrong recording endpoint")
    simulation = {k: v for k, v in state.items() if k not in IGNORED}
    return simulation, {"version": expected, "host": report["host"], "frame": state["frame"],
                        "generation": state["generation"], "phase": state["state"].get("phase"),
                        "released": report["released"]}


def compare(left, right, label, tolerance):
    stats = differences(left, right, tolerance, 8)
    require(stats["ok"] and stats["compared"] > 0, (label, stats))
    return stats


def check(args, temp):
    result = {"version": VERSION, "previous": PREVIOUS, "startedUtc": now(), "ignored": list(IGNORED),
              "packages": {}, "previousPackages": {}, "traces": {}}
    names = ["tide", "vale", "lumenrelay"]
    for name in ("skyway", "tidal"):
        # One present member means both platforms must have complete ordinary packages.
        if any((args.dist / f"{name}-{platform}{suffix}").exists()
               for platform in PLATFORMS for suffix in (".zip", ".manifest.json")):
            names.append(name)
    for name in names:
        for platform in PLATFORMS:
            stem = name + "-" + platform
            current = temp / "current" / stem
            info = unpack(args.dist, stem, current)
            info["ordinary"] = ordinary(stem, current, temp)
            result["packages"][stem] = info
            if stem in TRACES:
                result["previousPackages"][stem] = unpack(args.old, stem, temp / "previous" / stem)
            print(stem, "ordinary player verified", flush=True)

    comparisons = []
    for key in TRACES:
        name, source = key.rsplit("-", 1)
        project = game(name)
        script, trace = recording(args.old, key, project)
        result["traces"][key] = trace
        states = {}
        for platform in PLATFORMS:
            stem = name + "-" + platform
            entry = trace["targets"][platform] = {"sameHostAsRecording": platform == source}
            for batch, version, packages in (("previous", PREVIOUS, "previousPackages"),
                                             ("current", VERSION, "packages")):
                state, run_info = replay(project, platform, temp / batch / stem, script,
                                         temp / "runs" / key / platform / batch, version)
                states[batch, platform] = state
                entry[batch] = {**run_info, "packageSha256": result[packages][stem]["sha256"]}
            entry["comparison"] = compare(states["previous", platform], states["current", platform],
                                          (key, platform), 0)
            comparisons.append(entry["comparison"])
        trace["crossPlatform"] = {}
        for batch in ("previous", "current"):
            # Match tests/recording.py's cross-host tolerance. Upgrades on one host stay exact.
            stats = compare(states[batch, "windows"], states[batch, "web"], (key, batch), .0001)
            trace["crossPlatform"][batch] = stats
            comparisons.append(stats)
        print(key, trace["ticks"], "ticks, original and current Windows/Web passed", flush=True)

    targets = [entry for trace in result["traces"].values() for entry in trace["targets"].values()]
    result["counts"] = {"ordinaryPlayers": len(result["packages"]), "recordings": len(result["traces"]),
                        "replays": 2 * len(targets), "upgrades": len(targets),
                        "crossPlatform": len(comparisons) - len(targets),
                        "compared": sum(c["compared"] for c in comparisons),
                        "changed": sum(c["changed"] for c in comparisons),
                        "maxAbsoluteDelta": max(c["maxAbsoluteDelta"] for c in comparisons)}
    result.update(ok=True, finishedUtc=now())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True, help="v0.1.1 ZIPs and manifests")
    parser.add_argument("--dist", type=Path, required=True, help="current ZIPs and manifests")
    parser.add_argument("--reports", type=Path, required=True, help="current batch report directory")
    args = parser.parse_args()
    args.old, args.dist, args.reports = (p.resolve() for p in (args.old, args.dist, args.reports))
    require(args.old != args.dist and not any(args.reports.is_relative_to(p) for p in (args.old, args.dist)),
            "Use separate paths for the two distributions and the reports")
    with tempfile.TemporaryDirectory(prefix="legacy-inputs-", dir=scratch_dir()) as tmp:
        result = check(args, Path(tmp))
    write_json(args.reports / "legacy.json", result)
    print("Legacy inputs passed:", result["counts"], flush=True)


if __name__ == "__main__":
    main()
