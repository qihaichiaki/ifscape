"""Upgrade disposable copies of the original v0.3.0 games, Studio and player data.

Recorded inputs run only on matching test hosts. Actual released games receive
ordinary keyboard events and use a disposable, continuous save location.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require, serve
from tests.support import isolated_desktop
from tests.compatibility.legacy_inputs import IGNORED, recording, replay_matrix
from tests.support.package_support import PLATFORMS, VERSION, extract, now
from tests.integration.path_players import capture
from tests.e2e.retail import Browser, Desktop, play, tap, tide_route
from apps.studio.tests import browser
from toolchain.paths import TOOLS
from toolchain.build.identity import fingerprint, identify
from toolchain.build.package import inventory, sha256
from toolchain.projects.project import Project, parse_object, read_object, scratch_dir, write_json
from scripts.evidence import IDENTITIES_030, STUDIO_REVISION_030, STUDIO_SUMS_030, TRACES_030
from scripts.export import archive_info
from scripts.studio_evidence import check_upgrade
from toolchain.build.toolchain import SDK
from tests.compatibility.upgrade_build import cmake_home

PREVIOUS = "0.3.0"
PREFIX = "Ifscape-v" + PREVIOUS


def cli(engine, *args, error=None):
    command = [sys.executable, "-B", "ifscape.py", *map(str, args), "--json"]
    result = subprocess.run(command, cwd=engine, capture_output=True, timeout=1200)
    reply = parse_object(result.stdout, args[0])
    require(result.returncode == (1 if error else 0) and reply.get("error", {}).get("code") == error,
            (args[0], reply.get("error"), result.stderr[-1000:]))
    return reply


def originals(previous, temp):
    table = previous/"SHA256SUMS.txt"
    require(sha256(table) == STUDIO_SUMS_030, "Not the original v0.3.0 checksum table")
    sums = {row[66:]: row[:64] for row in table.read_text(encoding="ascii").splitlines()}
    engine = temp/PREFIX
    for kind in ("Source", "Studio", "Review"):
        stem = PREFIX+"-"+kind
        archive, manifest = previous/(stem+".zip"), previous/(stem+".manifest.json")
        require(sha256(manifest) == sums[manifest.name], "Changed v0.3.0 manifest: " + stem)
        meta = read_object(manifest)
        require(meta["version"] == PREVIOUS and meta["revision"] == STUDIO_REVISION_030
                and meta["sha256"] == sums[archive.name] == sha256(archive), "Wrong original: " + stem)
        if kind == "Review":
            # Read only the original trace inputs and test-host inventory.
            with zipfile.ZipFile(archive) as source:
                players = parse_object(source.read(stem+"/players.json"), "players.json")
            require(players["ok"] and players["version"] == PREVIOUS
                    and players["revision"] == STUDIO_REVISION_030, "Mixed old player inventory")
            return engine, sums, players
        if kind == "Studio":
            require(meta["sourceSha256"] == sums[PREFIX+"-Source.zip"], "Unmatched Studio component")
        info = archive_info(archive, meta["sha256"])
        require(info["files"] == meta["files"], "Changed files in " + stem)
        with zipfile.ZipFile(archive) as source:
            source.extractall(temp if kind == "Source" else engine)


def extract_player(folder, stem, output, version, profile, identity, sums=None):
    manifest = folder/(stem+".manifest.json")
    meta = read_object(manifest)
    if sums:
        require(sha256(manifest) == sums[manifest.name] and meta["sha256"] == sums[stem+".zip"],
                "Changed historical package: " + stem)
    require(meta["version"] == version and meta["profile"] == profile and meta["identity"] == identity
            and stem == meta["project"] + ("-dev-" if profile == "dev" else "-") + meta["platform"],
            "Unexpected player: " + stem)
    extract(folder, stem, output)
    return {k: meta[k] for k in ("sha256", "profile", "identity")}


def recordings(args, temp, old, players, report):
    inputs = {}
    for stem, (digest, _) in TRACES_030.items():
        game, platform = stem.rsplit("-", 1)
        project = Project.load(str(old/"games"/game))
        inputs[stem] = project, *recording(args.previous, stem, project, PREVIOUS, archived_digest=digest)
        # Ordinary 0.3.0 packages have no automation API. Build from the archived
        # Source content and report binary differences instead of claiming byte parity.
        print("Rebuilding v0.3.0 test host", stem, flush=True)
        cli(old, "package", project.path, "-p", platform, "--test-host", "--jobs", args.jobs,
            "--build-dir", temp/"build"/stem, "--dest", temp/"hosts")
        legacy = extract_player(temp/"hosts", stem, temp/"previous"/stem, PREVIOUS, "test", IDENTITIES_030[game])
        current = extract_player(args.hosts, stem, temp/"current"/stem, VERSION, "test", fingerprint(identify(project)))
        programs = players["hostPrograms"][stem]
        rebuilt = {k: sha256(temp/"previous"/stem/k) for k in programs}
        report["previousPackages"][stem] = {**legacy, "archivedPrograms": programs, "programs": rebuilt,
                                             "samePrograms": programs == rebuilt}
        report["packages"][stem] = current
    replay_matrix(report, temp, inputs, ordinary=0)


@contextmanager
def desktop(project, directory, temp):
    player = Desktop(project, directory, temp, {})
    player.saves = temp/"home/userdata/saves"/project.id
    try:
        player.start()
        yield player
        player.close()
    finally:
        if hasattr(player, "proc") and player.proc.poll() is None:
            player.proc.terminate()
            player.proc.wait(timeout=10)


def save_progress(player, previous=None):
    if previous is None:
        require(not player.read(), "Expected a fresh temporary save")
        tap(player, "M")
        events = play(player, tide_route())
        player.wait(.3)
        saved = player.read()
        require(saved.get("muted") is True and saved.get("best", 0) > 0, "Original tide journey did not finish")
        return {"saved": saved, "events": len(events)}
    require(player.read() == previous["saved"], "A save changed during upgrade")
    tap(player, "M")
    after = player.read()
    require(after == {**previous["saved"], "muted": False}, "Candidate did not load the old save")
    return {**previous, "afterToggle": after}


def saves(temp, old):
    project = Project.load(str(old/"games/tide"))
    result = {}
    record = None
    for label, engine in (("previous", old), ("current", ROOT)):
        game = temp/"games"/label/"tide-windows"
        cli(engine, "paths", "associate", game/"tide.exe")
        with desktop(project, game, temp) as player:
            record = save_progress(player, record)
    result["windows"] = {**record, "sharedAssociation": True}
    print("Windows release save retained", flush=True)
    with serve(temp/"games") as site, browser.browser() as web:
        page, errors = web.new_page(), []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        record = None
        for label in ("previous", "current"):
            url = site+label+"/tide-web/"
            page.goto(url)
            page.wait_for_selector("#loader[hidden]", state="attached", timeout=30000)
            player = Browser(project, page, url, {})
            player.wait(.35)
            record = save_progress(player, record)
            player.close()
        page.close()
        require(not errors, errors)
        result["web"] = {**record, "sameOrigin": True, "browser": web.version}
    print("Web release save retained", flush=True)
    return result


def rebuild(engine, project, build, platform, jobs, *, dev=False):
    args = [project, "-p", platform, "--build-dir", build, *(["--dev"] if dev else [])]
    marker = build/"retained.txt"
    if engine == ROOT:
        cli(engine, "build", *args, "--no-build", error="stale_build")
    cli(engine, "build", *args, "--jobs", jobs)
    receipt = read_object(build/".ifscape-identity.json")
    stamp = fingerprint(receipt["versions"])
    expected = fingerprint(identify(Project.load(str(project)))) if engine == ROOT else IDENTITIES_030["skyway"]
    require(stamp == expected and cmake_home(build) == engine
            and receipt["profile"] == ("dev" if dev else "test"), "Wrong Skyway build after upgrade")
    if engine != ROOT:
        marker.write_bytes(b"retain")
    require(marker.read_bytes() == b"retain", "Build directory was replaced")
    return stamp


def studio(engine, project, home, build, stamp, feedback, before=None):
    # Both Studio generations are separate CLI processes. Only the test client's
    # command root changes, so the old process uses its own session registry.
    with patch.object(browser, "ROOT", engine), browser.browser() as web, \
            browser.server(project, home, build_dir=build, use_build=True) as session:
        page, errors = browser.page_for(web, session)
        state = session.state(True)
        require(state["stamp"] == stamp, "Studio started a different version")
        packet = session.op("feedback.get", {"ref": feedback})
        require(packet["record"]["id"] == feedback, "Missing original feedback")
        if before is None:
            layout = {**state["layout"], "left": 287}
            session.op("layout", layout)
            require(not packet.get("blocked") and "shortcuts" not in state, "Unexpected old Studio behavior")
        else:
            layout = state["layout"]
            require(layout == before and state["shortcuts"] == {"v": 1, "bindings": {}, "revision": 0}
                    and packet["blocked"]["code"] == "version_mismatch", "Layout, shortcuts or version check failed")
            page.locator('[data-action="settings"]').click()
            page.locator('#modal [data-action="shortcuts"]').click()
            require(page.locator('[data-bind="fly"]').inner_text() == "V", "Wrong default flight key")
        page.close()
        require(not errors, errors)
    require(not (home/"userdata/studio/shortcuts.json").exists(), "First visit created personal bindings")
    return layout


def upgrade(args, old, temp):
    home, project = temp/"home", old/"games/skyway"
    original = layout = None
    result = {}
    keys = [*PLATFORMS, "web-dev"]
    for label, engine in (("previous", old), ("current", ROOT)):
        print("Skyway Studio and feedback", label, flush=True)
        stamps = {}
        for key in keys:
            stamps[key] = rebuild(engine, project, temp/"build"/("skyway-"+key), key.split("-")[0],
                                  args.jobs, dev=key=="web-dev")
        require(len(set(stamps.values())) == 1, "Different Skyway content between hosts")
        player = temp/"games"/label/"skyway-dev-windows/skyway.exe"
        cli(engine, "paths", "associate", player)
        path = capture(player, home/"userdata/feedback", "模拟升级 "+label)
        digest, identifier = sha256(path), read_object(path)["id"]
        require(cli(ROOT, "feedback", "show", identifier)["engine"] == (PREVIOUS if label == "previous" else VERSION),
                "Candidate could not read the stored feedback")
        replays = {}
        for host in PLATFORMS:
            opts = ["--project", project, "-p", host, "--no-build", "--build-dir", temp/"build"/("skyway-"+host)]
            reply = cli(engine, "feedback", "replay", identifier, *opts)
            require(reply["originalVerified"] and reply["verifiedId"] == identifier and reply["ticks"] == 62,
                    "Matching feedback did not replay")
            replays[host] = reply["comparison"]
            if original:
                cli(ROOT, "feedback", "replay", original, *opts, error="version_mismatch")
        if not original:
            original, first_file = identifier, path
        layout = studio(engine, project, home, temp/"build/skyway-web-dev", stamps["web"], original, layout)
        result[label] = {"stamp": stamps["web"], "feedbackSha256": digest, "replays": replays,
                         "layout": fingerprint(layout)}
    require(identifier != original and sha256(first_file) == result["previous"]["feedbackSha256"]
            and cli(ROOT, "feedback", "list")["count"] == 2, "Original feedback changed or was overwritten")
    return {**result, "layoutLeft": layout["left"], "absentBindings": True, "firstFlightKey": "V",
            "blocked": "version_mismatch", "preserved": True, "sameBuildDirectories": keys, "staleRejected": True}


def players(args, temp, old, sums):
    releases = {}
    for stem in ("tide-windows", "tide-web", "skyway-dev-windows"):
        game = stem.split("-")[0]
        project = Project.load(str(old/"games"/game))
        profile = "dev" if "-dev-" in stem else "release"
        previous = extract_player(args.previous, stem, temp/"games/previous"/stem, PREVIOUS, profile,
                                  IDENTITIES_030[game], sums)
        current = extract_player(args.dist, stem, temp/"games/current"/stem, VERSION, profile,
                                 fingerprint(identify(project)))
        releases[stem] = {"previous": previous, "current": current}
    return releases


def exercise(args, temp):
    old, sums, hosts = originals(args.previous, temp)
    original = inventory(old/"games")
    report = {"version": VERSION, "previous": PREVIOUS, "originalRevision": STUDIO_REVISION_030, "checksums": sums,
              "startedUtc": now(), "ignored": list(IGNORED), "packages": {}, "previousPackages": {}, "traces": {}}
    home = temp/"home"
    home.mkdir()
    sdk = os.environ.get("IFSCAPE_EMSDK", str(SDK))
    deps = os.pathsep.join(filter(None, [str(TOOLS / "python"), os.environ.get("PYTHONPATH")]))
    with patch.dict(os.environ, IFSCAPE_HOME=str(home), PYTHONPATH=deps, PYTHONUTF8="1", IFSCAPE_EMSDK=sdk,
                    PYTHONDONTWRITEBYTECODE="1", TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)):
        report["players"] = players(args, temp, old, sums)
        report["saves"] = saves(temp, old)
        recordings(args, temp, old, hosts, report)
        report["upgrade"] = upgrade(args, old, temp)
    require(inventory(old/"games") == original, "Rebuild changed a game source")
    report.update(ok=True, finishedUtc=now(), unchangedProjects=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, default=ROOT/"dist/v0.3.0")
    for key in ("hosts", "dist", "reports"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if sys.platform != "win32" or args.jobs <= 0:
        parser.error("Run on a Windows desktop with positive --jobs")
    args.reports = args.reports.resolve()
    sources = (args.previous.resolve(), args.hosts.resolve(), args.dist.resolve())
    require(len(set(sources)) == 3 and all(p.is_dir() and not args.reports.is_relative_to(p)
            and not p.is_relative_to(args.reports) for p in sources), "Separate input and report locations required")
    output = args.reports/"upgrade.json"
    require(not output.exists(), "Choose a new v0.3.0 upgrade report directory")
    api = isolated_desktop.Windows()
    if api.name(api.current(api.thread())) == api.input_name():
        return isolated_desktop.run(api, sys.argv, 0)
    with tempfile.TemporaryDirectory(prefix="upgrade030-", dir=scratch_dir()) as folder:
        report = exercise(args, Path(folder))
    tested = {s: read_object(args.hosts/(s+".manifest.json")) for s in TRACES_030}
    games = {s: read_object(args.dist/(s+".manifest.json")) for s in report["players"]}
    check_upgrade(report, {s: row["sha256"] for s, row in tested.items()}, {**tested, **games})
    write_json(output, report)
    print("v0.3.0 upgrade passed:", report["counts"])


if __name__ == "__main__":
    raise SystemExit(main())
