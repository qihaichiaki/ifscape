"""Verify player identities, interaction evidence and the installed Studio component."""
from __future__ import annotations

import hashlib
import math
import re

from toolchain.build.identity import fingerprint
from toolchain.build.package import sha256
from toolchain.projects.project import VERSION, read_object, write_json
from scripts.evidence import (HOST_PROGRAMS_030, IDENTITIES_030, PLATFORMS, STUDIO_REVISION_030,
                            STUDIO_SUMS_030, TRACES_030, check_legacy, check_trace_matrix, require)

GAMES = {"tide", "vale", "lumenrelay", "skyway", "tidal"}
PLAYERS_030 = ("tide-windows", "tide-web", "skyway-dev-windows")
TESTS = {f"{game}-{host}" for game in GAMES for host in PLATFORMS}
DEV = {f"{game}-dev-{host}" for game in ("skyway", "tidal") for host in PLATFORMS}
BUNDLES = {f"Ifscape-v{VERSION}-{host.capitalize()}" for host in PLATFORMS}
CONTROL_CAPTURES = {
    "locations": {"locations/pending-hidden.png"},
    "navigation": {"navigation/flight.png"},
    "shortcuts": {"shortcuts/settings.png", "shortcuts/custom.png", "shortcuts/reopened.png"},
}
STEPS = {"baseline", "paths", "shell", "observe", "sessions", *CONTROL_CAPTURES, "editing", "interval",
         "seek", "handoff", "compare", "perform", "launch"}


def register_captures(studio, name, revision):
    """Register at capture time. Reruns can replace only their own images."""
    receipt = studio/"captures.json"
    data = read_object(receipt) if receipt.exists() else {"version": VERSION, "revision": revision, "steps": {}}
    require(name in STEPS and data["version"] == VERSION and data["revision"] == revision
            and data["steps"].keys() <= STEPS, "Different Studio batch")
    others = {k: v for stage, part in data["steps"].items() if stage != name for k, v in part.items()}
    images = {f.relative_to(studio).as_posix(): sha256(f) for f in studio.rglob("*.png")}
    require(all(images.get(k) == v for k, v in others.items()), "An earlier screenshot changed")
    part = {k: v for k, v in images.items() if k not in others}
    if name in CONTROL_CAPTURES:
        require(part.keys() == CONTROL_CAPTURES[name], f"Unexpected or missing screenshot for {name}")
    data["steps"][name] = part
    write_json(receipt, data)


def images(root):
    """Supplement the existing game's capture-time hashes. Do not trust a later directory listing."""
    receipt = read_object(root/"studio/captures.json")
    require(receipt["version"] == VERSION and receipt["steps"].keys() == STEPS
            and receipt["revision"] == read_object(root/"build.json")["revision"], "Incomplete Studio screenshots")
    for step, part in receipt["steps"].items():
        for name, digest in part.items():
            require(not name.startswith("/") and ".." not in name and "\\" not in name,
                    f"Invalid screenshot at {step}")
            yield "studio/" + name, digest
    for stem, run in read_object(root/"retail.json")["packages"].items():
        for name, digest in run["captures"].items():
            yield f"retail/{stem}/{name}", digest
        yield f"retail/{stem}/reference.png", run["reference"]["sha256"]
        if stem.startswith("vale-"):
            for stage in ("tide", "maple", "snow", "gate"):
                yield f"retail/{stem}/reference-{stage}.png", run["referenceStages"][stage]["sha256"]


def check_controls(base, projects, revision):
    """Verify the three independently runnable Studio checks, including original PNG receipts."""
    receipt = read_object(base/"captures.json")
    require(receipt["version"] == VERSION and receipt["revision"] == revision
            and CONTROL_CAPTURES.keys() <= receipt["steps"].keys(), "Missing Studio control checks")
    for step, names in CONTROL_CAPTURES.items():
        recorded = receipt["steps"][step]
        require(recorded.keys() == names and all(
                (base/name).is_file() and sha256(base/name) == recorded[name] for name in names),
                f"Missing or changed screenshot for {step}")

    def report(path, project):
        require((base/path).is_file(), f"Missing Studio report: {path}")
        doc = read_object(base/path)
        expected = projects[project]
        require(doc["ok"] and doc["version"] == VERSION and doc["browser"]
                and doc["project"] == expected["id"] and doc["stamp"] == expected["identity"],
                f"Different build or failed Studio check: {path}")
        return doc

    nav = report("navigation/navigation.json", "ash")
    bindings = report("shortcuts/bindings.json", "ash")
    paths = report("locations/locations.json", "skyway")
    before, after = nav["cameraBefore"], nav["cameraAfterEscape"]

    def forward(camera):
        return [t-e for t, e in zip(camera["target"], camera["eye"], strict=True)]

    require(nav["ticks"] == 7 and nav["recording"] == [{"op": "advance", "frames": 7}]
            and nav["playingInput"] == [{"op": "key", "key": "W", "down": True}, {"op": "clear"}]
            and nav["simulationValues"] > 0 and nav["releasedOn"] == ["windowBlurEvent", "panelFocus", "F8"]
            and len(before["eye"]) == len(after["eye"]) == 3 and before["eye"] != after["eye"]
            and math.dist(forward(before), forward(after)) > 1e-5, "Flight isolation or camera check missing")
    require(bindings["reopened"] == {"fly": "KeyB", "fly.forward": "KeyI", "tool:move": "Digit1", "look": "Mouse1"}
            and all(bindings[key] for key in ("rightDragIgnored", "legacyOptIn", "restored", "conflicts")),
            "Missing shortcut conflict, reset or reopen evidence")
    require(
        paths["previewConflicts"] == 3
        and paths["sessions"] == paths["oldNotes"] == 2
        and paths["newNotes"] == 1
        and paths.get("previousProjectProtected") is True
        and all(
            paths[key]
            for key in (
                "rechecked",
                "draftRetained",
                "queuedLayout",
                "privateHidden",
                "overrides",
                "restored",
                "staleIgnored",
            )
        ),
        "Location switching incomplete",
    )


def check_upgrade(report, hosts, players):
    """Verify the v0.3.0 upgrade offline, without access to any previous installation."""
    require(report["ok"] and report["previous"] == "0.3.0" and report["version"] == VERSION
            and report["unchangedProjects"] and report["originalRevision"] == STUDIO_REVISION_030
            and report["ignored"] == ["performance", "resources", "audio", "logs", "version", "generation"],
            "Missing or mixed Studio upgrade")
    sums = report["checksums"]
    table = "".join(f"{sums[name]}  {name}\n" for name in sorted(sums))
    require(hashlib.sha256(table.encode("ascii")).hexdigest() == STUDIO_SUMS_030, "Wrong v0.3.0 checksums")
    old = report["previousPackages"]
    require(old.keys() == report["packages"].keys() == report["traces"].keys() == TRACES_030.keys()
            and fingerprint({s: p["archivedPrograms"] for s, p in old.items()}) == HOST_PROGRAMS_030,
            "Missing or changed v0.3.0 test host records")
    for stem, before in old.items():
        after = report["packages"][stem]
        require(before["profile"] == after["profile"] == "test" and after["sha256"] == hosts[stem]
                and before["identity"] == IDENTITIES_030[stem.split("-")[0]]
                and before["sha256"] not in (sums[stem+".zip"], after["sha256"])
                and re.fullmatch("[0-9a-f]{64}", before["sha256"])
                and before["programs"].keys() == before["archivedPrograms"].keys()
                and all(re.fullmatch("[0-9a-f]{64}", value) for value in before["programs"].values())
                and before["samePrograms"] is (before["programs"] == before["archivedPrograms"])
                and after["identity"] == players[stem]["identity"], "Wrong rebuilt host: " + stem)
    reference = {k: (old[k]["sha256"], *v) for k, v in TRACES_030.items()}
    check_trace_matrix(report, hosts, "0.3.0", reference, ordinary=0)
    require(report["players"].keys() == set(PLAYERS_030), "Missing upgrade player")
    for stem, row in report["players"].items():
        previous, current = row["previous"], row["current"]
        require(previous["sha256"] == sums[stem+".zip"] and current["sha256"] == players[stem]["sha256"]
                and previous["identity"] == IDENTITIES_030[stem.split("-")[0]]
                and previous["profile"] == current["profile"] == ("dev" if "-dev-" in stem else "release")
                and current["identity"] == players[stem]["identity"], "Wrong upgrade player: " + stem)
    for host in PLATFORMS:
        item = report["saves"][host]
        require(item["sharedAssociation" if host == "windows" else "sameOrigin"] and item["events"] > 0
                and item["saved"]["best"] > 0 and item["saved"]["muted"] is True
                and item["afterToggle"] == {**item["saved"], "muted": False}, "Old save not retained: " + host)
    data = report["upgrade"]
    before, after = data["previous"], data["current"]
    require(data["layoutLeft"] == 287 and before["layout"] == after["layout"]
            and re.fullmatch("[0-9a-f]{64}", before["layout"]) and data["absentBindings"]
            and data["firstFlightKey"] == "V" and data["sameBuildDirectories"] == [*PLATFORMS, "web-dev"]
            and data["staleRejected"] and data["blocked"] == "version_mismatch" and data["preserved"]
            and before["stamp"] == IDENTITIES_030["skyway"] and after["stamp"] == players["skyway-dev-windows"]["identity"]
            and before["feedbackSha256"] != after["feedbackSha256"], "Studio preferences or old feedback lost")
    for item in (before, after):
        require(re.fullmatch("[0-9a-f]{64}", item["feedbackSha256"]) and item["replays"].keys() == set(PLATFORMS)
                and all(stats["ok"] and stats["compared"] > 0 and stats["changed"] == stats["tolerance"] == 0
                        for stats in item["replays"].values()), "Incomplete version-matched feedback replay")


def check_vale(played, platform, baseline):
    """Require both the actual release frames and the matching host's reference stages."""
    stages = ("tide", "maple", "snow", "gate", "won")
    require(played.get("coverage") == "full" and not played.get("failure")
            and played["stages"].keys() == played["referenceStages"].keys() == set(stages)
            and played["reference"]["phase"] == "won", "Missing Vale release observations")
    previous = 0
    for label, stage in enumerate(stages):
        observed, reference = played["stages"][stage], played["referenceStages"][stage]
        name = stage if stage != "won" else "victory"
        require(previous <= observed["beforeMs"] <= observed["atMs"] <= observed["confirmedMs"]
                and name+".png" in played["captures"]
                and reference["file"] == ("reference-"+stage+".png" if stage != "won" else "reference.png")
                and (stage != "won" or reference["sha256"] == played["reference"]["sha256"]),
                "Missing Vale stage timing or image: " + stage)
        previous = observed["confirmedMs"]
        for row in (observed, reference):
            if stage == "won":
                require(row["view"] == "won" and row["finalPixels"] >= 650, "Missing Vale victory panel")
            elif stage == "gate":
                require(row["view"] == "gate" and row["order"] == [3, 1, 2] and len(row["buttonPixels"]) == 3
                        and min(row["buttonPixels"]) >= 250 and len(row["gatePixels"]) == 3
                        and all(len(pixels) == 3 and pixels[k-1] == max(pixels) >= 70
                                for pixels, k in zip(row["gatePixels"], row["order"])), "Wrong Vale echo order")
            else:
                expected = sorted([3, 1, 2][:label+1])
                require(row["view"] == "hud" and row["lights"] == expected
                        and len(row["donePixels"]) == len(row["bellPixels"]) == 3 and all(
                            (d >= 10 and b < 30) if k in expected else (d < 10 and b >= 60)
                            for k, (d, b) in enumerate(zip(row["donePixels"], row["bellPixels"]), 1)),
                        "Missing Vale bell: " + stage)
    keys = ("ENTER", "W", "D", "E", "A", "E", "D", "W", "E", "S", "E", "3", "1", "2")
    holds = (3, 84, 240, 3, 480, 3, 240, 240, 3, 162, 3, 3, 3, 3)
    require(len(played["events"]) == 2*len(keys), "Missing Vale key events")
    last = paused = tick = 0
    for i, (key, hold) in enumerate(zip(keys, holds)):
        down, up = played["events"][2*i:2*i+2]
        require(down["op"] == up["op"] == "key" and down["key"] == up["key"] == key
                and down["down"] is True and up["down"] is False and down["tick"] == tick
                and up["tick"] == tick+hold and last <= down["actualMs"] <= down["sentMs"]
                <= up["actualMs"] <= up["sentMs"] and paused <= down["captureMs"] == up["captureMs"]
                <= down["actualMs"], "Wrong Vale timing: " + key)
        last, paused = up["sentMs"], up["captureMs"]
        tick += hold + (21 if key in ("W", "A", "S", "D") else 6)
    require(paused > 0 and played["saved"]["journey"]["best"] > 0
            and played["saved"]["journey"]["muted"] is True
            and played["afterToggle"]["journey"] == {**played["saved"]["journey"], "muted": False},
            "Vale capture timing or save verification missing")
    if platform == "windows":
        check_vale_timing(played["timing"], baseline, played["hostSha256"])


def check_vale_timing(timing, baseline, host_sha256):
    fixed, live = timing["fixed"], timing["live"]
    offsets = [case["offsets"] for case in live["cases"]]
    require(timing["host"] == "test" and timing["baselineSha256"] == baseline
            and timing["hostSha256"] == host_sha256 and timing["runs"] == len(offsets) == live["won"] == 23
            and offsets == [case["offsets"] for case in fixed["cases"]]
            and offsets[:19] == [[d, 0, 0, 0, 0, 0] for d in range(-9, 10)]
            and len({tuple(row) for row in offsets}) == 23
            and all(len(row) == 6 and sum(abs(n) for n in row) >= 2 and max(map(abs, row)) == 1
                    for row in offsets[19:])
            and fixed["cases"][9]["phase"] == "won"
            and fixed["won"] == sum(c["phase"] == "won" for c in fixed["cases"])
            and all(c["phase"] == "won" and c["order"] == [3, 1, 2] and c["rescues"] == 0
                    for c in live["cases"]), "Incomplete Vale timing matrix")


def check_players(root, tested, revision):
    """Separate the tested automation binaries from the games actually distributed."""
    built = read_object(root/"players.json")
    retail = read_object(root/"retail.json")
    dirty = read_object(root/"package-edges.json")
    require(all(o["ok"] and o["version"] == VERSION for o in (built, retail, dirty))
            and built["revision"] == revision and retail["packages"].keys() == TESTS
            and built["packages"].keys() == TESTS | DEV and built["hosts"].keys() == TESTS
            and tested.keys() == TESTS | DEV | BUNDLES, "Incomplete player matrix")
    check_legacy(read_object(root/"legacy-020.json"), tested, "0.2.0")
    check_upgrade(read_object(root/"studio/v030/upgrade.json"), tested, built["packages"])
    deliver = dict(tested)
    parity = read_object(root/"studio/parity.json")
    previous = parity["packages"]
    require(previous.keys() == TESTS, "Missing 0.2.0 baseline")
    for stem, row in built["packages"].items():
        game, host = row["project"], row["platform"]
        if stem in DEV:
            require(row["profile"] == "dev" and row["sha256"] == tested[stem]
                    and row["identity"] == built["packages"][game+"-"+host]["identity"],
                    "Different development player: " + stem)
            continue
        played = retail["packages"][stem]
        require(row["profile"] == "release" and row["emptyBuildDirectory"] and game+"-"+host == stem
                and played["ok"] and played == read_object(root/"retail"/stem/"play.json")
                and played["identity"] == row["identity"] and played["sha256"] == row["sha256"]
                and played["previousSha256"] == previous[stem]["before"]
                and tested[stem] == built["hosts"][stem] == previous[stem]["after"] == played["hostSha256"]
                and played["sha256"] != tested[stem] and played["zipBytes"] == row["bytes"]
                and played["deltaBytes"] == row["bytes"] - played["previousBytes"], "Untested release: " + stem)
        require(played["events"] and set(played["shortcuts"]) == {"F3","F5","F6","F7","F8","F9"}
                and {"opening.png", "victory.png", "after-keys.png"} <= played["captures"].keys()
                and played["reference"]["phase"] in ("won", "complete")
                and played["reference"]["meanRGB"]["victory"] < 28, "Incomplete playthrough: " + stem)
        if stem == "tide-windows":
            timing = played["timing"]
            require(timing["host"] == "test" and timing["won"] == timing["runs"] >= 96
                    and 0 < timing["minTicks"] <= timing["maxTicks"], "Missing live-route timing checks")
        if game == "vale":
            check_vale(played, host, parity["projects"]["vale"]["inputs"]["journey.json"])
        if game in ("skyway", "tidal"):
            trial = read_object(root/"alpha/examples/examples.json")["games"][game][host]
            require(not played["saved"] and trial["code"] == built["hostPrograms"][stem],
                    "Script reload ran on a different build: " + stem)
        else:
            require(played["saved"] and "reopened.png" in played["captures"], "Missing save check: " + stem)
        if host == "web":
            require(played["exports"] and not any(played[k] for k in ("globals", "outside", "pageErrors", "downloads")),
                    "Web release leaked development controls: " + stem)
        else:
            require(played["rejectedOptions"] and played["directDLLs"], "No executable audit: " + stem)
        if game == dirty["project"]:
            probe = dirty["platforms"][host]
            require(probe["sha256"] == row["sha256"] and probe["sameAfterResidue"]
                    and probe["rejectedMismatchedProfiles"] == 3, f"Build directory contamination: {stem}")
        deliver[stem] = row["sha256"]
    return deliver


def check_performance(performance, base, game):
    rows = performance["games"][game]
    runs, cycles = performance["runs"], performance["cycles"]
    require(performance["ok"] and performance["version"] == VERSION and runs >= 3 and cycles >= 2
            and len(rows["trials"]) == runs and performance["device"]["cpu"] and performance["device"]["graphics"]
            and rows == read_object(base/"performance.json") and rows["timingImage"] == sha256(base/"timing.png"),
            f"Incomplete measurements for {game}")
    for trial in rows["trials"]:
        require(trial["renderer"] and trial["firstSceneMs"] > 0 and trial["firstSeekMs"] > 0
                and trial["mountMs"] > 0 and trial["closeMs"] > 0 and len(trial["events"]) == 8
                and len(trial["single"]) == len(trial["double"]) == cycles
                and {v["side"] for v in trial["released"]} == {"original", "proposal"}
                and not any(any(row["stats"].values()) for row in trial["released"]), "Studio teardown incomplete")
        for cycle in trial["single"] + trial["double"]:
            require(cycle["ticks"] == trial["ticks"][3] - trial["ticks"][1] and cycle["loopBackMs"] > 0
                    and cycle["draws"] > 1 and cycle["workMs"] > 0, "Invalid playback cycle")


def check_handoff(base, game, performance, seek):
    flat = game == "skyway"
    motion = base/"motion"/game
    review = read_object(motion/"review.json")
    author = read_object(motion/"author.json")
    task = read_object(motion/"handoff.json")
    require(review["ok"] and review["engine"] == author["version"] == VERSION and author["simulated"]
            and review["simulated"] and review["id"] == author["id"] == task["id"]
            and task["version"] == author["stamp"] and task["edits"] and task["events"] and task["edges"]
            and not task["reusedProposal"] and task["readAndReproduceMs"] > 0 and task["proposalSeconds"] > 0
            and author["freshBuildDirectory"] and author["coldBuildAndServerMs"] > 0
            and review["initial"]["verified"] and review["directLaunch"] and review["reopened"]
            and review["preserved"] and review["muted"] and review["originalAudio"]["peak"] > 0
            and review["proposalAudio"]["peak"] > 0 and set(review["takeovers"]) == {"original", "proposal"},
            f"Missing interaction evidence for {game}")
    require(review["simulatedDecision"]["status"] == ("changes" if flat else "accepted")
            and review["changedPixels"]["changedPixels"] > 0 and (flat or review["endPixels"]["meanRGB"] <= .002),
            f"Missing simulated decision or wrong final frame for {game}")
    expected = [75,76,102,110,115] if flat else [437,438,441,443,475]
    require([str(t) for t in expected] == list(review["examples"]), "Missing key frames")
    for tick, sample in review["examples"].items():
        require(sample["images"].keys() == {tick+"-game.png",tick+"-proposal.png"}
                and sample["dimensions"] == [1280,720] and all(
                    sha256(motion/"frames"/file) == digest for file, digest in sample["images"].items()),
                "Changed comparison image at " + tick)
    for host in PLATFORMS:
        check = read_object(motion/f"compare-{host}.json")
        sample = check["window"]
        require(check["ok"] and check["originalVerified"] and check["proposalVerified"]
                and check["id"] == task["id"] and check["platform"] == host
                and check["files"] == [{"kind":"scripts", "path":"assets/scripts/main.lua", "change":"changed"}]
                and sample["ranges"] == [{"start": 76, "end": 115} if flat else {"start": 438, "end": 445}]
                and sample["sameAtEnd"] == (not flat)
                and check["event"]["deltaTicks"] == review["deltaTicks"] == (8 if flat else 5)
                and sample["samples"] == 1+sample["end"]-sample["start"]
                and review["initial"]["measurement"]["ranges"] == sample["ranges"]
                and task["compareMs"][host] > 0, f"Different comparison results: {game}/{host}")
    edits = read_object(base/"editing"/game/"editing.json")
    interval = read_object(base/"interval"/game/"interval.json")
    require(edits["ok"] and edits["externalConflict"] and edits["groupedUndo"] and edits["sameInputCompared"] > 0
            and edits["retainedInput"] and interval["ok"] and interval["secondSessionByID"]
            and interval["platforms"].keys() == set(PLATFORMS) and interval["markers"]
            and interval["failureChecks"]["snap"] == "state_drift"
            and interval["failureChecks"]["history"] == "missing_history"
            and (flat or interval["lateByTicks"] == 750), f"Editing or interval drift for {game}")
    require(seek["ok"] and seek["version"] == VERSION and seek["pairsPerTick"] >= 3
            and len(seek["games"][game]) == 4, "Missing seek results")
    for point in seek["games"][game].values():
        require(len(point["mounted"]) == len(point["fresh"]) == seek["pairsPerTick"] and point["audio"]
                and point["state"] and len(point["images"]) == 2*seek["pairsPerTick"]
                and max(row["mean"] for row in point["images"]) <= .002, "Reconstruction image drift")
    check_performance(performance, motion, game)


def verify_batch(root, tested, revision, component):
    """Called again after extracting the offline review, without using Git or a live server."""
    deliver = check_players(root, tested, revision)
    offline = read_object(root/"devkit.json")
    app = offline["studio"]
    require(app["archive"] == app["rebuilt"] == component and app["version"] == VERSION
            and app["closed"] and app["editAndUndo"] and app["cliFrame"] == 7
            and offline["noStudio"]["players"].keys() == set(PLATFORMS)
            and all(p["profile"] == "release" and p["cases"] for p in offline["noStudio"]["players"].values()),
            "Missing CLI independence or installed component test")
    base = root/"studio"
    shell = read_object(base/"shell/shell.json")
    paths = read_object(base/"paths.json")
    inputs = read_object(base/"input/input.json")
    sessions = read_object(base/"sessions/sessions.json")
    require(shell["ok"] and shell["closed"] and shell["paths"] and shell["hiddenPaths"] and shell["unchangedSource"]
            and shell["undo"] and shell["detachAndDock"] and shell["detachedMenu"] and shell["staleRejected"] and shell["privateOptOut"]
            and len(shell["resolution"]) >= 8 and all(not r["missed"] and not r["overflow"]
            for r in shell["resolution"].values()), "Studio layout or lifecycle drift")
    displays = shell["desktop"]
    if displays["tested"]:
        require(displays["screenCount"] >= 2 and displays["primary"]["primary"] and all(
                not displays[name]["primary"] for name in ("tree", "moved", "inspector")) and all(
                displays[name]["hit"] and not displays[name]["overflow"] and displays[name]["dpi"] > 0
                for name in ("primary", "tree", "moved", "inspector")) and all(
                displays[key] for key in ("selectionLinked", "editUndone", "recovered", "localMenu", "closed"))
                and all((base/"shell"/(image+".png")).is_file() for image in ("second-tree","second-inspector")),
                "Incomplete multi-display interaction")
    else:
        require(displays["reason"] in {"singleMonitor", "notRequested"}, "Unexplained desktop omission")
    require(paths["ok"] and paths["concurrentPlayers"] and paths["idAfterRestart"] and paths["browserImport"]
            and paths["webInputFocus"] and paths["backgroundCli"]
            and paths["legacyRead"] and paths["missingVersionRejected"] and paths["retryDeduplicated"]
            and inputs["ok"] and inputs["observerCameraAppliedAndUndone"] and inputs["hierarchy"]["ok"]
            and sessions["ok"] and sessions["crossCopyRejected"] and sessions["staleSessionRejected"]
            and sessions["copies"] == 2 and sessions["independentFrames"] == [61, 0], "Isolation checks missing")
    previous = read_object(base/"v020/beta.json")
    parity = read_object(base/"parity.json")
    check_controls(base, parity["projects"], revision)
    require(previous["ok"] and previous["version"] == parity["original"] == "0.2.0"
            and previous["simulatedOnly"] and parity["ok"] and parity["changed"] == 0
            and parity["projects"].keys() == GAMES | {"ash", "ashold"} and parity["pairs"] == len(parity["cases"])
            and parity["devkit"] == offline["devkit"]["sha256"] and parity["pairs"] >= 50,
            "Old-version baseline missing or mixed")
    perf = read_object(base/"motion/performance.json")
    seek = read_object(base/"seek.json")
    launch = read_object(base/"launch.json")
    require(launch["ok"] and set(launch["entries"]) == {"Skyway","Dragon","Compare-Skyway","Compare-Dragon","Studio"}
            and all(k["closed"] for k in launch["entries"].values()), "Missing launchers")
    for game in ("skyway", "ash"):
        check_handoff(base, game, perf, seek)
    return deliver
