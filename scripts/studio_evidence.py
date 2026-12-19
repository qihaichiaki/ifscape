"""Verify player identities, interaction evidence and the installed Studio component."""
from __future__ import annotations

import math

from toolchain.build.package import sha256
from toolchain.projects.project import VERSION, read_object, write_json
from scripts.evidence import require


CONTROL_CAPTURES = {
    "locations": {"locations/pending-hidden.png"},
    "navigation": {"navigation/flight.png"},
    "shortcuts": {"shortcuts/settings.png", "shortcuts/custom.png", "shortcuts/reopened.png"},
}
STEPS = set(CONTROL_CAPTURES)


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


def check_controls(base, projects, revision):
    """Verify the three independently runnable Studio checks, including original PNG receipts."""
    receipt = read_object(base/"captures.json")
    require(
        receipt["version"] == VERSION
        and receipt["revision"] == revision
        and CONTROL_CAPTURES.keys() == receipt["steps"].keys(),
        "Missing Studio control checks",
    )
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

    nav = report("navigation/navigation.json", "basic3d")
    bindings = report("shortcuts/bindings.json", "basic3d")
    paths = report("locations/locations.json", "2d")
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


def check_interaction(root):
    audio = root / "audio_changes"
    studio = read_object(audio / "studio.json")
    require(studio["verified"] and studio["version"] == VERSION and studio["located"] == studio["rail"] == 35
            and studio["range"] == [26, 49] and studio["focus"] == 29 and
            all(studio["previews"][side]["sample"]["signal"]["peak"] > 0 for side in ("original", "proposal")),
            "Incomplete Studio audio comparison")
    paired = []
    for host in ("windows", "web"):
        result = read_object(audio / (host + ".json"))
        changes, window = result["audio"]["changes"], result["window"]
        require(result["ok"] and result["platform"] == host and result["project"] == "motion_probe"
                and result["id"] == studio["id"] and result["originalVerified"] and result["proposalVerified"]
                and result["recordedTicks"] == 92 and window["samples"] == 24 and window["changedTicks"] == 0
                and window["sameAtEnd"] and not changes["truncated"] and result["audio"]["counts"] == [3, 3]
                and changes["total"] == changes["within"] == len(changes["rows"]) == 1,
                f"Unverified playback or extra changes: {host}")
        row = changes["rows"][0]
        first, second = row["original"], row["proposal"]
        require(row["fields"] == ["gain"] and first["tick"] == 35 and first["file"] == "assets/audio/gust.wav"
                and second == dict(first, gain=second["gain"]) and math.isclose(first["gain"], .6, abs_tol=1e-6)
                and math.isclose(second["gain"], .35, abs_tol=1e-6), "Unexpected audio change")
        paired.append(changes)
    require(paired[0] == paired[1], "Different player feedback")
    preview = read_object(root / "preview/preview.json")
    runs = preview["review"]["continuous"]
    require(preview["ok"] and preview["version"] == VERSION and preview["seconds"] == 10
            and preview["unchangedProject"] and preview["pair"]["verified"] and preview["pair"]["matchingFrames"] > 0
            and [row["cli"]["limit"] for row in runs] == [0, 30, 60, 0]
            and all(row["stateFields"] > 0 and row["draws"] > 0 and row["verifiedTick"] > 0 for row in runs)
            and preview["shutdown"] and all(not row["exitCode"] and row["registryRemoved"] and row["portReleased"]
                                          for row in preview["shutdown"]), "Incomplete real-time preview")
    require(preview["shots"] == {p.name: sha256(p) for p in (root / "preview").glob("*.png")}
            and preview["shots"], "Missing or changed preview screenshots")
