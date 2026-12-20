"""Validate current source, player and report evidence without installed games or Git history."""

from pathlib import Path
import re

from toolchain.build.package import inventory, sha256
from toolchain.projects.project import BUNDLED_EXAMPLES, VERSION, read_object
from toolchain.sessions.runner import png_size


PLATFORMS = ("windows", "web")
# This is the non-unit portion of the public test plan. All discovered unit modules are required too.
QUALITY = (
    "tooling",
    "core",
    "templates",
    "tutorial",
    "replay.platform2d",
    "replay.motion",
    "locations",
    "navigation",
    "shortcuts",
    "audio_changes",
    "preview",
    "regions",
    "runtime_edges",
    "trace_coverage",
    "paced_replay",
    "music_fades",
    "audio_balance",
    "build_identity",
    "build_cache",
    "platform2d_render",
    "scripting",
)
# The final two operations (export and independent verification) consume these results.
STEPS = (
    "quality",
    "fixture",
    "render",
    "players",
    "retail-windows",
    "retail-web",
    "source",
    "offline",
    "workbench",
    "desktop",
    "report",
    "review",
)
ROUTES = {
    "starter2d": ("templates/2d", "collect.json", "score", 0),
    "starter3d": ("templates/3d", "lights.json", "lit", 0),
    "motion_probe": ("tests/fixtures/motion", "move.json", "gold", 1),
    "lanternstep": ("templates/platformer", "finish.json", "phase", "won"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def personal(name: str):
    name = name.casefold()
    return (bool({"feedback", "userdata", ".ifscape.local.json", ".ifscape.local.json.lock",
                  ".ifscape-engine.json", ".ifscape-sessions"} & set(name.split("/")))
            or name.endswith((".iffeedback", ".iffeedback.json")))


def check_text_locations(root: Path, files):
    """Reject absolute workstation paths before publishing or opening an offline review."""
    drive = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+|\\\\\\\\[^\\\s]+\\\\")
    for name in files:
        path = root / name
        if path.suffix.casefold() in {".json", ".jsonl", ".md", ".html", ".txt", ".csv", ".log"}:
            require(not drive.search(path.read_text(encoding="utf-8")), f"Machine path in report: {name}")


def report_files(reports: Path):
    files = inventory(reports)
    check_text_locations(reports, files)
    for name in files:
        require(not personal(name) and name.casefold() != "evidence.json" and
                name.split("/")[0].casefold() not in {".git", "build", "dist", "reviews"},
                f"Private or reserved report entry: {name}")
    return files


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def checked(root, name, revision):
    doc = read_object(root / name)
    require(doc["version"] == VERSION and doc["revision"] == revision, f"Different version or revision: {name}")
    return doc


def check_steps(record, files):
    rows = record["steps"]
    require([row["id"] for row in rows] == list(STEPS), "Incomplete or repeated release steps")
    registered = {}
    for row in rows:
        name = row["id"]
        require(
            row["exitCode"] == 0 and row["seconds"] > 0 and digest(row["logSha256"]),
            f"Missing successful run for {name}",
        )
        require(not (registered.keys() & row["files"].keys()), f"Overwritten files at {name}")
        registered.update(row["files"])
    require(
        registered == {k: v for k, v in files.items() if k != "verification.json"},
        "Unregistered, missing or changed release evidence",
    )


def parity(doc, name, scripts):
    cases = doc["cases"]
    require(
        doc["ok"]
        and doc["version"] == VERSION
        and doc["project"] == name
        and cases
        and cases.keys() == set(scripts)
        and doc["pairs"] == len(cases)
        and doc["changed"] == doc["tolerance"] == doc["maxAbsoluteDelta"] == 0,
        f"Unpaired replay: {name}",
    )
    for key in ("assertions", "checkpoints", "values"):
        require(
            all(row[key] > 0 for row in cases.values()) and doc[key] == sum(row[key] for row in cases.values()),
            f"Incomplete {key}: {name}",
        )


def scripts(source, folder):
    prefix = folder + "/tests/"
    return {
        p.removeprefix(prefix)
        for p in source
        if p.startswith(prefix) and p.endswith(".json") and "/" not in p.removeprefix(prefix)
    }


def check_plan(rows, source):
    units = {}
    for path in source:
        match = re.fullmatch(r"(?:tests/([^/]+)|apps/studio/tests)/test_(\w+)\.py", path)
        if match:
            units[(match[1] or "studio") + "." + match[2]] = path
    require(
        units and len(rows) == len(units) + len(QUALITY) and {r["id"] for r in rows} == units.keys() | set(QUALITY),
        "Incomplete or duplicate check plan",
    )
    for row in rows:
        name = row["id"]
        require(
            row["ok"] and row["exitCode"] == 0 and row["source"] in source and digest(row["logSha256"]),
            f"Missing test evidence: {name}",
        )
        if name in units:
            require(
                row["source"] == units[name] and row["tests"] > 0 and row["skipped"] == row["failed"] == [],
                f"Skipped or empty module: {name}",
            )
        if name == "tooling":
            require(row["artOnly"], "Duplicate CLI suite")


def check_quality(root, files, source, revision):
    from scripts.studio_evidence import check_controls, check_interaction

    result = checked(root, "suite.json", revision)
    check_plan(result["checks"], source)
    require(
        result["core"] == {"project": "starter2d", "platform": "windows", "profile": "test", "coreTestsRun": True},
        "Missing native core tests",
    )
    require(
        result["files"]
        == {
            k.removeprefix("quality/"): v
            for k, v in files.items()
            if k.startswith("quality/") and k != "quality/suite.json"
        },
        "Changed test outputs",
    )
    for folder, name in (("motion", "motion_probe"), ("platform2d", "platform_probe")):
        parity(read_object(root / f"replay.{folder}.json"), name, scripts(source, "tests/fixtures/" + folder))
    for key, name in (("2d", "starter2d"), ("basic3d", "basic3d")):
        project = result["controls"][key]
        require(project["id"] == name and digest(project["identity"]), f"Unexpected control project {key}")
    check_controls(root / "studio", result["controls"], revision)
    check_interaction(root)
    summary = read_object(root / "templates/summary.json")
    cases = summary["cases"]
    expected = {f"{dim}-{p}.png" for dim in ("2d", "3d") for p in PLATFORMS}
    require(len(cases) == 4 and {c["image"] for c in cases} == expected, "Incomplete new-project exercises")
    for row in cases:
        require(
            row["engine"] == VERSION
            and row["suiteAssertions"] > 0
            and row["intentionalFailuresDetected"] > 0
            and row["identicalStateFieldsAfterExtraction"] > 0
            and row["samePngAfterExtraction"]
            and sha256(root / "templates" / row["image"]) == row["imageSha256"],
            "Broken template evidence",
        )
    require(
        summary["windowsVsWebMeanAbsoluteRgbDifferenceOutOf255"].keys() == {"2d", "3d"}
        and all(0 <= d <= 3 for d in summary["windowsVsWebMeanAbsoluteRgbDifferenceOutOf255"].values()),
        "Template frame divergence",
    )


def check_renderer(root):
    modes = {"glb", "external", "embedded", "ortho", "unshadowed", "pose", "material", "sprite", "layer"}
    report = read_object(root / "verification.json")
    cross = report["crossPlatform"]
    require(
        report["ok"] and cross.keys() == modes and all(0 <= r["meanRGB"] < 3 for r in cross.values()),
        "Renderer coverage or cross-host drift",
    )
    for host in PLATFORMS:
        run = report["platforms"][host]
        require(
            run["hashes"].keys() == modes
            and run["differenceFromGLB"].keys() == modes - {"glb"}
            and run["reload"]
            and run["afterReload"]["sessionActive"] is False,
            f"Missing renderer run: {host}",
        )
        for name, signature in run["hashes"].items():
            require(sha256(root / "screens" / host / (name + ".png")) == signature, f"Changed renderer frame: {name}")
        for name, diff in run["differenceFromGLB"].items():
            pixels = diff["changedPixels"]
            require(pixels == 0 if name in ("external", "embedded") else pixels > 100, f"Renderer mismatch: {name}")


def check_players(packages):
    from scripts.release import players

    require(packages.keys() == {stem for stem, *_ in players()}, "Incomplete release and developer player set")
    identities = {}
    for stem, project, host, profile in players():
        row = packages[stem]
        require(
            (row["project"], row["platform"], row["profile"]) == (project, host, profile)
            and all(digest(row[k]) for k in ("identity", "sha256", "manifestSha256"))
            and row["bytes"] > 0
            and row["buildSeconds"] > 0,
            f"Wrong player profile or identity: {stem}",
        )
        require(identities.setdefault(project, row["identity"]) == row["identity"], f"Different inputs: {stem}")
    require(len({v["sha256"] for v in packages.values()}) == len(packages), "Reused player bytes")


def check_retail(base, host, packages, source):
    for label, project in (("motion", "motion_probe"), ("lamps", "starter3d")):
        run = read_object(base / (label + ".json"))
        tested = packages[project + "-" + host]
        require(
            run["ok"]
            and run["version"] == VERSION
            and run["project"] == project
            and run["platform"] == host
            and run["identity"] == tested["identity"]
            and run["archive"]["sha256"] == tested["sha256"]
            and run["archive"]["zipBytes"] == tested["bytes"]
            and run["boundary"]["resources"] > 0
            and len(run["openMs"]) == 2,
            f"Untested ordinary player: {project}-{host}",
        )
        if label == "motion":
            require(
                run["script"] == "save.json"
                and run["until"] == 42
                and run["scriptSha256"] == source["tests/fixtures/motion/tests/save.json"]["sha256"]
                and [(e["op"], e["key"], e["tick"]) for e in run["events"]] == [("tap", "SPACE", 0)]
                and run["persisted"]
                and run["saveKeys"] == ["progress"]
                and run["resumeKey"] == "SPACE"
                and run["expected"] == {"/progress/presses": 1}
                and run["resumed"] == {"/progress/presses": 2},
                f"Missing save, load or resumed input: {host}",
            )
        else:
            require(
                run["reopened"] and run["key"] == "2" and run["shortcuts"] == ["F3", "F5", "F6", "F7", "F8", "F9"],
                f"Missing 3D input: {host}",
            )
        if host == "windows":
            require(
                run["boundary"]["directDLLs"]
                and set(run["rejectedOptions"])
                == {
                    "--control-dir",
                    "--record",
                    "--feedback",
                    "--script",
                    "--report",
                    "--out",
                    "--engine",
                    "--project",
                    "--paused",
                    "--hidden",
                    "--headless",
                },
                "Missing native deployment boundary checks",
            )
        else:
            require(
                run["boundary"]["staticWeb"]
                and not any(run[k] for k in ("globals", "pageErrors", "downloads", "outside")),
                "Web player exposed development interfaces or made an external request",
            )
            if label == "motion":
                names = {"opening.png", "checkpoint.png", "reopened.png", "after-key.png"}
                require(run["firstKey"]["key"] == "Space", "Missing browser keyboard input")
            else:
                names = {"lamps.png", "lit.png", "unlit.png"}
                require(run["lampDelta"] > 25, "Missing visible lamp change")
            require(
                run["captures"].keys() == names and all(sha256(base / name) == run["captures"][name] for name in names),
                "Changed Web capture",
            )


def check_offline(root, offline, packages, source, source_sha, studio_sha, revision):
    require(
        offline["ok"]
        and offline["version"] == VERSION
        and offline["source"] == {"empty": True, "revision": revision, "sourceSha256": source_sha},
        "Untested source archive",
    )
    require(
        offline["pipNoIndex"]
        and offline["externalProxy"] == "http://127.0.0.1:1"
        and offline["discovery"]
        and offline["localImports"] == {"numpy": True, "PIL": True, "playwright": True}
        and len(set(offline["sdkCached"])) == 3
        and offline["devkit"]["ok"]
        and offline["devkit"]["action"] == "install",
        "Incomplete local dependency restore",
    )
    require(
        offline["players"].keys() == {f"{name}-{host}" for name in ROUTES for host in PLATFORMS},
        "Missing offline player",
    )
    for name, (folder, match, field, expected) in ROUTES.items():
        paired = offline["parity"][name]
        parity(paired, name, scripts(source, folder))
        state = offline["state"][name]
        image = offline["image"][name]
        require(
            state["ok"]
            and state["compared"] > 0
            and state["changed"] == state["tolerance"] == 0
            and image["ok"]
            and 0 <= image["meanRGB"] <= image["allowedMeanRGB"] == 3,
            f"Offline drift: {name}",
        )
        for host in PLATFORMS:
            key = name + "-" + host
            player = offline["players"][key]
            freed = player["released"]
            require(
                player["coreTests"] is (host == "windows")
                and player["cases"] == paired["pairs"]
                and player["assertions"] == paired["cases"][match]["assertions"] > 0
                and player["outcome"] == {field: expected}
                and type(player["outcome"][field]) is type(expected)
                and player["screenSHA256"] == sha256(root / (key + ".png"))
                and freed["sessionActive"] is False
                and all(
                    freed[k] == 0
                    for k in ("gpuObjects", "decodedBytes", "liveBytes", "liveFiles", "luaVMs", "luaBytes")
                ),
                f"Incomplete offline exercise: {key}",
            )
    require(offline["noStudio"]["rejected"], "CLI-only installation loaded Studio")
    for host in PLATFORMS:
        result = offline["noStudio"]["players"][host]
        require(
            result["profile"] == "release"
            and digest(result["sha256"])
            and result["cases"] > 0
            and result["identity"] == packages["motion_probe-" + host]["identity"],
            "Different CLI-only build",
        )
    require(
        offline["handoff"].keys() == {k for k, v in packages.items() if v["profile"] == "dev"},
        "Missing developer player",
    )
    for name, row in offline["handoff"].items():
        player = packages[name]
        selection = ("wind1", 62) if player["project"] == "motion_probe" else ("lamp2", 24)
        check = row["comparison"]
        require(
            row["sha256"] == player["sha256"]
            and digest(row["engineSha256"])
            and row["marks"] == 2
            and (row["selected"], row["frame"]) == selection
            and {row["target"], player["platform"]} == set(PLATFORMS)
            and check["ok"]
            and check["compared"] > 0
            and check["changed"] == check["tolerance"] == 0,
            f"Missing cross-host review: {name}",
        )
    studio = offline["studio"]
    require(
        studio["version"] == VERSION
        and studio["files"] > 0
        and studio["cliFrame"] == 7
        and studio["editAndUndo"]
        and studio["closed"]
        and studio["browser"]
        and studio["archive"] == studio["rebuilt"] == studio_sha
        and sha256(root / "studio.png") == studio["screenshot"],
        "Independent Studio restore failed",
    )


def packages(root, files, revision, source, source_sha, component):
    from scripts.review import page

    check_steps(checked(root, "verification.json", revision), files)
    check_quality(root / "quality", files, source, revision)
    check_renderer(root / "renderer")
    players = checked(root, "players.json", revision)["packages"]
    check_players(players)
    for host in PLATFORMS:
        check_retail(root / ("retail-" + host), host, players, source)
    prefix = "Ifscape-v" + VERSION
    studio_sha = component[prefix + "-Studio.zip"]
    offline = read_object(root / "offline/devkit.json")
    check_offline(root / "offline", offline, players, source, source_sha, studio_sha, revision)
    installed = checked(root, "installed.json", revision)
    require(
        installed["ok"]
        and installed["launch"]["exitCode"] == installed["initialProjects"] == 0
        and installed["checked"] > 0
        and installed["samples"] == sorted(BUNDLED_EXAMPLES)
        and len(installed["templates"]) == 7 + len(BUNDLED_EXAMPLES)
        and set(installed["templates"]) == {
            "2d", "3d", "basic2d", "basic3d", "lua", "platformer", "thirdperson", *BUNDLED_EXAMPLES
        }
        and installed["archives"] == {prefix + "-Source.zip": source_sha, prefix + "-Studio.zip": studio_sha},
        "Installed workbench mismatch",
    )
    require((root / "index.html").read_bytes() == page(root).encode("utf-8"), "Regenerate the offline report")
    images = 0
    for name in files:
        if name.endswith(".png"):
            require(min(png_size((root / name).read_bytes())) > 0, f"Invalid screenshot: {name}")
            images += 1
        else:
            require(name.endswith(".json") or name == "index.html", f"Unexpected report file: {name}")
    return players, offline["devkit"], images
