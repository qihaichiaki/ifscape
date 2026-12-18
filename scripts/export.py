"""Export a clean Git source tree and a separate, byte-preserving local review."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain.build.identity import CMAKE_FILES
from toolchain.build.package import inventory, is_link, sha256
from toolchain.workspace.installation import STUDIO_SOURCE_LAUNCHER, packaged_studio_launcher
from toolchain.workspace.locations import location
from toolchain.projects.project import ROOT, VERSION, Problem, read_object, scratch_dir, write_json
from scripts.evidence import (EXTERNAL, PLAYERS, check_links, check_media, check_text_locations, packages,
                            personal, report_files, require)

PREFIX = "Ifscape-v" + VERSION
SOURCE = PREFIX + "-Source"
REVIEW = PREFIX + "-Review"
STUDIO = PREFIX + "-Studio"
# These are repository roots only. In particular, toolchain/build is source.
EXCLUDE = {".git", ".local", ".tools", ".deps", ".cache", ".vs", "build", "out", "dist",
           "games", "reports", "reviews", "acceptance.md", "feedback", "userdata",
           ".ifscape.local.json", ".ifscape.local.json.lock", ".ifscape-engine.json", ".ifscape-sessions"}


def git(*args):
    return subprocess.check_output(["git", *map(str, args)], cwd=ROOT).decode("utf-8").strip()


def check_revision(built, revision):
    if built == revision:
        return
    git("merge-base", "--is-ancestor", built, revision)
    for path in git("diff", "--name-only", "-z", built, revision).split("\0"):
        if path:
            require(path.endswith(".md") and ("/" not in path or path.startswith("docs/")),
                    f"Source changed since tested revision {built}: {path}")


def archive_info(path: Path, digest=None):
    """Read each member to EOF for CRC and SHA-256, rejecting non-portable archive paths."""
    require(path.is_file() and not is_link(path), f"Missing or linked archive: {path}")
    actual = sha256(path)
    require(digest is None or digest == actual, f"Archive differs from tested bytes: {path.name}")
    files, seen = {}, set()
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            name = entry.filename.removesuffix("/")
            require(not stat.S_ISLNK(entry.external_attr >> 16) and "\\" not in name and ":" not in name
                    and all(p not in ("", ".", "..") and not p.endswith((" ", ".")) for p in name.split("/"))
                    and not personal(name) and name.casefold() not in seen,
                    f"Invalid, personal or duplicate entry in {path.name}: {name}")
            seen.add(name.casefold())
            if not entry.is_dir():
                h = hashlib.sha256()
                with z.open(entry) as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        h.update(chunk)
                files[name] = {"bytes": entry.file_size, "sha256": h.hexdigest()}
    require(files, f"Empty archive: {path}")
    return {"sha256": actual, "bytes": path.stat().st_size, "files": files}


def check_source(info):
    paths = {name.removeprefix(PREFIX + "/") for name in info["files"]}
    require({"ifscape.py", "AGENTS.md", *CMAKE_FILES, "engine/include/ifscape/ifscape.hpp",
             STUDIO_SOURCE_LAUNCHER, "scripts/Play-Web.cmd",
             "scripts/devkit.py", "docs/development/devkit.md", "docs/development/release.md"} <= paths,
            "Incomplete source export")
    for name in info["files"]:
        require(name.startswith(PREFIX + "/") and name.split("/")[1].casefold() not in EXCLUDE
                and not personal(name), f"Unexpected source entry: {name}")


def source_archive(work, revision):
    tracked = git("ls-tree", "-r", "--name-only", "-z", revision).split("\0")
    paths = {name for name in tracked if name and name.split("/")[0].casefold() not in EXCLUDE and not personal(name)}
    roots = sorted({p.split("/")[0] for p in paths})
    require(not any(personal(p) and p.split("/")[0] in roots for p in tracked),
            "Tracked feedback inside a source directory. Keep personal data outside Git.")
    path = work / (SOURCE + ".zip")
    timestamp = git("show", "-s", "--format=%cI", revision)
    git("--literal-pathspecs", "-c", "core.autocrlf=false", "archive", "--format=zip", "--mtime=" + timestamp,
        "--prefix=" + PREFIX + "/", "--output=" + str(path), revision, "--", *roots)
    info = archive_info(path)
    check_source(info)
    require(info["files"].keys() == {PREFIX + "/" + name for name in paths}, "Source inventory differs from Git")
    write_json(work / (SOURCE + ".manifest.json"), {**info, "version": VERSION, "revision": revision})
    return info


def studio_component(folder, source_info, revision, *, create):
    """Validate a standalone Studio against the exact text in the companion Git export."""
    path = folder / (STUDIO + ".zip")
    manifest = folder / (STUDIO + ".manifest.json")
    if create:
        from apps.studio.build import assemble
        assemble(path)
    info = archive_info(path)
    expected = {k.removeprefix(PREFIX + "/") for k in source_info["files"]
                if k.startswith(PREFIX + "/apps/studio/")}
    if PREFIX + "/" + STUDIO_SOURCE_LAUNCHER in source_info["files"]:
        expected.add("Studio.cmd")
    require({"apps/studio/frontend/app.js", "apps/studio/service.py", "apps/studio/frontend.lock.json",
             "apps/studio/build.py", "apps/studio/tests/offline.py", "Studio.cmd"} <= expected
            and info["files"].keys() == expected | {"Studio.json"}, "Incomplete Studio component")
    with zipfile.ZipFile(folder / (SOURCE + ".zip")) as source, zipfile.ZipFile(path) as app:
        lock = json.loads(app.read("apps/studio/frontend.lock.json"))
        receipt = json.loads(app.read("Studio.json"))
        require(receipt == {"version": VERSION, "component": "Studio",
                            "files": {k: info["files"][k]["sha256"] for k in expected}},
                "Invalid Studio receipt")
        frontend = "apps/studio/frontend/"
        require(lock["schema"] == 1 and lock["version"] == VERSION and lock["runtime"] == {}
                and set(lock["entries"]) == {k.removeprefix(frontend) for k in expected if k.startswith(frontend)},
                "Unexpected Studio dependencies or frontend files")
        requirements = source.read(PREFIX + "/scripts/requirements.txt").decode().splitlines()
        require(lock["tests"] and all(f"{k}=={v}" in requirements for k, v in lock["tests"].items()),
                "Unpinned Studio test dependencies")
        for name in expected:
            if name == "Studio.cmd":
                data = packaged_studio_launcher(source.read(PREFIX + "/" + STUDIO_SOURCE_LAUNCHER))
            else:
                data = source.read(PREFIX + "/" + name).replace(b"\r\n", b"\n")
            require(app.read(name) == data, "Studio differs from Source: " + name)
    expected = {**info, "version": VERSION, "revision": revision, "dependencies": lock,
                "sourceSha256": source_info["sha256"]}
    if create:
        write_json(manifest, expected)
    require(manifest.is_file() and not is_link(manifest) and read_object(manifest) == expected,
            "Incorrect Studio manifest or source pairing")
    return {path.name: info["sha256"], manifest.name: sha256(manifest)}


def player_checksums(dest, hashes, reports, *, studio=False):
    checksums, players = {}, {}
    ordinary = read_object(reports / ("players.json" if studio else "legacy.json"))["packages"]
    for stem, digest in hashes.items():
        manifest, path = dest / (stem + ".manifest.json"), dest / (stem + ".zip")
        require(manifest.is_file() and not is_link(manifest), f"Missing or linked manifest: {manifest}")
        data = read_object(manifest)
        info = archive_info(path, digest)
        require(all(data[k] == v for k, v in info.items()), f"Manifest differs from archive: {stem}")
        if studio and stem in ordinary:
            tested = ordinary[stem]
            profile = "dev" if "-dev-" in stem else "release"
            expected = data["project"] + ("-dev-" if profile == "dev" else "-") + data["platform"]
            require(data["version"] == VERSION and expected == stem and tested["profile"] == data["profile"] == profile
                    and data["identity"] == tested["identity"] and data["sha256"] == tested["sha256"],
                    "Unexpected player identity or profile: " + stem)
        if stem in PLAYERS | EXTERNAL:
            require(stem == f"{data['project']}-{data['platform']}", f"Player identity mismatch: {stem}")
        if stem.startswith(("skyway-", "tidal-")):
            game, host = data["project"], data["platform"]
            require(stem in {f"{game}-{host}", f"{game}-dev-{host}"}, f"Example identity mismatch: {stem}")
            if not studio and stem == f"{game}-{host}":
                trial = read_object(reports / "alpha/examples/examples.json")["games"][game][host]
                required = {game + ".exe"} if host == "windows" else {"game.js", "game.wasm"}
                require(trial["code"].keys() == required and all(
                    info["files"][k]["sha256"] == h for k, h in trial["code"].items()),
                    f"Reload test used different program bytes: {stem}")
        if stem in (PREFIX + "-Windows", PREFIX + "-Web"):
            require(data["project"] == "ifscape" and stem == PREFIX + "-" + data["platform"].capitalize(),
                    f"Showcase identity mismatch: {stem}")
        if (dest / stem).exists():
            require(inventory(dest / stem) == info["files"], f"Local player changed: {stem}")
        manifest_digest = sha256(manifest)
        if stem in ordinary:
            require(manifest_digest == ordinary[stem]["manifestSha256"], f"Manifest changed since testing: {stem}")
        checksums.update({path.name: digest, manifest.name: manifest_digest})
        players[stem] = info["files"]
    for host in ("windows", "web"):
        bundle = players[f"{PREFIX}-{host.capitalize()}"]
        for game in ("tide", "vale"):
            included = {name[len(game)+1:]: record for name, record in bundle.items() if name.startswith(game + "/")}
            require(included == players[game + "-" + host], f"Showcase changed {game}-{host}")
    launcher = players[PREFIX + "-Windows"]["Ifscape.exe"]
    built = read_object(reports / "build.json")["launcher"]
    require(all(built[k] == v for k, v in launcher.items()), "Launcher changed")
    return checksums


def check_kit(path, tested):
    # Read the locked SDK + wheel hashes from the exported toolchain, never from the cache itself.
    from scripts.devkit import inputs
    from toolchain.build.toolchain import SDK_VERSION
    info = archive_info(path, tested["sha256"])
    locked = inputs()
    require(info["sha256"] == tested["sha256"] and info["bytes"] == tested["bytes"]
            and tested["verified"] == len(locked)
            and all(info["files"][k]["sha256"] == v for k, v in locked.items()), "Offline cache mismatch")
    return {"sha256": info["sha256"], "bytes": info["bytes"], "emscripten": SDK_VERSION,
            "python": "cp314-win_amd64", "inputs": locked}


def review_archive(work, reports, record):
    path = work / (REVIEW + ".zip")
    files = record["files"]
    with zipfile.ZipFile(path, "x") as z:
        for name in sorted((*files, "EVIDENCE.json")):
            item = zipfile.ZipInfo(REVIEW + "/" + name)
            item.create_system, item.external_attr = 3, 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            if name == "EVIDENCE.json":
                z.writestr(item, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
            else:
                with (reports / name).open("rb") as stream, z.open(item, "w") as output:
                    shutil.copyfileobj(stream, output, 1 << 20)
    info = archive_info(path)
    actual = {k.removeprefix(REVIEW + "/"): v for k, v in info["files"].items() if k != REVIEW + "/EVIDENCE.json"}
    require(actual == files == report_files(reports), "Local files changed while packaging review")
    write_json(work / (REVIEW + ".manifest.json"), {**info, "version": VERSION, "revision": record["revision"],
                                                   "devkit": record["devkit"]})


def sums(items):
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(items.items())).encode("ascii")


def install(work, dest):
    """Preflight the entire output set before creating any new file. Never replace existing bytes."""
    staged = {p.name: sha256(p) for p in work.iterdir()}
    pending = []
    for name, digest in staged.items():
        target = dest / name
        if target.is_symlink() or target.exists():
            require(target.is_file() and not is_link(target) and sha256(target) == digest,
                    f"A different file already exists: {target}")
        else:
            pending.append(target)
    for target in pending:
        with target.open("xb") as output, (work / target.name).open("rb") as source:
            shutil.copyfileobj(source, output, 1 << 20)
        require(sha256(target) == staged[target.name], f"Copy failed: {target}")


def export(args, work, dest, *, studio=True):
    revision = git("rev-parse", "--verify", "--end-of-options", args.ref + "^{commit}")
    require(revision == git("rev-parse", "HEAD") and not git("status", "--porcelain", "--untracked-files=normal"),
            "Check out the clean committed source to export. Local reports stay outside Git.")
    source = source_archive(work, revision)
    if studio:
        component = studio_component(work, source, revision, create=True)
    if not args.source_only:
        reports = (args.reports or location("reports") / ("v" + VERSION)).resolve()
        require(not reports.is_relative_to(dest) and not dest.is_relative_to(reports), "Overlapping reports and ZIPs")
        files = report_files(reports)
        built, players, offline = packages(reports, source["sha256"], args.extra)
        check_revision(built, revision)
        images = check_media(reports, files)
        check_links(reports, files, compare_page=True)
        if studio:
            from scripts.studio_evidence import verify_batch
            players = verify_batch(reports, players, built, component[STUDIO + ".zip"])
        tested = player_checksums(dest, players, reports, studio=studio)
        path = args.kit.resolve()
        kit = check_kit(path, offline)
        kit["file"] = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        record = {"version": VERSION, "revision": revision, "testedRevision": built, "devkit": kit,
                  "sourceSha256": source["sha256"], "packages": tested, "images": images, "files": files}
        if studio:
            record["studio"] = component
        review_archive(work, reports, record)
        hashes = {**tested, **{p.name: sha256(p) for p in work.iterdir()}}
        (work / "SHA256SUMS.txt").write_bytes(sums(hashes))
        print(f"Verified {len(players)} player ZIPs, {len(files)} report files and {images} original PNGs.")
    dest.mkdir(parents=True, exist_ok=True)
    install(work, dest)
    print("Exported", revision, "to", dest)


def verify(args, work, dest, *, studio=True):
    """Recheck a relocated delivery from ZIPs and the shared cache. No checkout or build is needed."""
    hashes = {}
    for name in (SOURCE, REVIEW):
        manifest, path = dest / (name + ".manifest.json"), dest / (name + ".zip")
        require(manifest.is_file() and not is_link(manifest), f"Missing or linked manifest: {manifest}")
        info = read_object(manifest)
        actual = archive_info(path, info["sha256"])
        require(info["version"] == VERSION and all(info[k] == v for k, v in actual.items()),
                f"Manifest differs from archive: {name}")
        hashes.update({manifest.name: sha256(manifest), path.name: actual["sha256"]})
        if name == SOURCE:
            check_source(actual)
            source = actual
            revision = info["revision"]
            with zipfile.ZipFile(path) as archive:
                require(archive.comment == revision.encode("ascii"), "Source commit mismatch")
        else:
            require(info["revision"] == revision and all(k.startswith(REVIEW + "/") for k in actual["files"]),
                    "Wrong review folder or revision")
            with zipfile.ZipFile(path) as archive:
                archive.extractall(work)
    reports = work / REVIEW
    record = read_object(reports / "EVIDENCE.json")
    files = inventory(reports)
    del files["EVIDENCE.json"]
    check_text_locations(reports, files)
    require(record["version"] == VERSION and record["revision"] == revision and record["files"] == files
            and record["sourceSha256"] == hashes[SOURCE + ".zip"], "Mismatch in extracted EVIDENCE.json")
    if args.reports:
        require(report_files(args.reports) == files, "Local reports and extracted review differ")
    built, players, offline = packages(reports, record["sourceSha256"], args.extra)
    require(built == record["testedRevision"] and check_media(reports, files) == record["images"],
            "Test revision or media count changed")
    check_links(reports, files)
    if studio:
        from scripts.studio_evidence import verify_batch
        component = studio_component(dest, source, revision, create=False)
        require(record["studio"] == component, "Studio changed after the offline test")
        hashes.update(component)
        players = verify_batch(reports, players, built, component[STUDIO + ".zip"])
    tested = player_checksums(dest, players, reports, studio=studio)
    require(record["packages"] == tested and sums({**tested, **hashes}) == (dest / "SHA256SUMS.txt").read_bytes(),
            "Package list or SHA256SUMS.txt changed")
    kit = check_kit(args.kit.resolve(), offline)
    require(record["devkit"] == info["devkit"] and all(record["devkit"][k] == v for k, v in kit.items()),
            "Different offline cache")
    print("Verified", revision, "from", dest, "with", len(files), "offline files.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="checked out source revision")
    parser.add_argument("--dest", type=Path, default=location("dist") / ("v" + VERSION))
    parser.add_argument("--reports", type=Path, help="local development reports, default .local/reports/v<version>")
    parser.add_argument("--extra", action="append", help="expected development archive stem, repeatable")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source-only", action="store_true", help="first export the ZIP used by tests/e2e/offline.py")
    mode.add_argument("--verify-only", action="store_true", help="verify archives without Git or writes to --dest")
    kit = parser.add_mutually_exclusive_group()
    kit.add_argument("--kit", type=Path, help="reuse a checked offline cache without copying it")
    kit.add_argument("--devkit", action="store_true", help="use a versioned cache in --dest")
    args = parser.parse_args()
    if args.devkit:
        args.kit = args.dest / (PREFIX + "-DevKit-win64-py314.zip")
    if not args.source_only and not args.kit:
        parser.error("specify --kit <existing DevKit.zip> or --devkit")
    with tempfile.TemporaryDirectory(prefix="export-", dir=scratch_dir()) as temp:
        (verify if args.verify_only else export)(args, Path(temp), args.dest.resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, Problem, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Export failed: {error}") from error
