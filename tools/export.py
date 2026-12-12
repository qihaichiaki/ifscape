"""Export a committed Ifscape release, bundle its offline review and check every distributable ZIP."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from release import ROOT, VERSION
from cli.package import sha256
from cli.project import read_object, scratch_dir


def git(*args):
    return subprocess.check_output(["git", *map(str, args)], cwd=ROOT).decode("utf-8").strip()


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def check_archive(path, expected=None):
    digest = sha256(path)
    if expected:
        ensure(digest == expected, f"Archive differs from tested bytes: {path.name}")
    with zipfile.ZipFile(path) as archive:
        ensure(archive.testzip() is None, f"Corrupt ZIP: {path.name}")
        names = archive.namelist()
        ensure(len(set(names)) == len(names), f"Duplicate file: {path.name}")
    return digest, set(names)


def install(path, target):
    if target.is_symlink() or target.exists():
        ensure(target.is_file() and not target.is_symlink() and sha256(target) == sha256(path),
               f"A different file already exists: {target}")
        return
    with target.open("xb") as output, path.open("rb") as source:
        shutil.copyfileobj(source, output, 1 << 20)


def check_media():
    expected = {}
    renderer = read_object(ROOT / "reports/renderer/verification.json")
    for platform, data in renderer["platforms"].items():
        for name, digest in data["hashes"].items():
            expected[f"renderer/screenshots/{platform}/{name}.png"] = digest
    tutorial = read_object(ROOT / "reports/tutorial/summary.json")
    for item in tutorial["players"].values():
        for capture in item["captures"].values():
            expected["tutorial/" + capture["name"]] = capture["sha256"]
    for item in read_object(ROOT / "reports/templates/summary.json")["cases"]:
        ensure(item["samePngAfterExtraction"] and item["identicalStateFieldsAfterExtraction"] > 0, item["image"])
        expected["templates/" + item["image"]] = item["imageSha256"]
    folder = f"v{VERSION}"
    for name, record in read_object(ROOT / "reports" / folder / "games.json")["packages"].items():
        platform = name.rsplit("-", 1)[1]
        for frame, data in record["captures"].items():
            expected[f"{folder}/screenshots/{platform}/{frame}.png"] = data["sha256"]
    showcase = read_object(ROOT / "reports" / folder / "showcase.json")
    for platform in ("windows", "web"):
        snap = showcase[platform]["screenshot"]
        expected[folder + "/" + snap["file"]] = snap["sha256"]
    actual = {p.relative_to(ROOT / "reports").as_posix() for p in (ROOT / "reports").rglob("*.png")
              if p.relative_to(ROOT / "reports").parts[0] in (folder, "tutorial", "templates", "renderer")}
    ensure(actual == expected.keys(), f"Unexpected or missing media: {actual ^ expected.keys()}")
    for name, digest in expected.items():
        ensure(sha256(ROOT / "reports" / name) == digest, f"Screenshot changed: {name}")
    return len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="the checked out, committed revision")
    parser.add_argument("--dest", type=Path, default=ROOT / "dist")
    parser.add_argument("--devkit", action="store_true", help="also check and list the offline cache")
    args = parser.parse_args()
    revision = git("rev-parse", "--verify", args.ref + "^{commit}")
    timestamp = git("show", "-s", "--format=%cI", revision)
    ensure(revision == git("rev-parse", "HEAD") and not git("status", "--porcelain", "--untracked-files=normal"),
           "Commit the exact source and evidence set before exporting.")
    dest = args.dest.resolve()
    reports = ROOT / "reports" / ("v" + VERSION)
    prefix = "Ifscape-v" + VERSION
    packages = read_object(reports / "games.json")["packages"]
    bundles = read_object(reports / "bundles.json")["releases"]
    verified = {name + ".zip": item["sha256"] for name, item in packages.items()}
    verified.update({item["archive"]: item["sha256"] for item in bundles})
    if args.devkit:
        verified[prefix + "-DevKit-win64-py314.zip"] = read_object(reports / "devkit.json")["devkit"]["sha256"]
    for name, expected in verified.items():
        check_archive(dest / name, expected)
    print("Verified", len(verified), "existing ZIPs and", check_media(), "original PNGs.")
    with tempfile.TemporaryDirectory(prefix="source-", dir=scratch_dir()) as tmp:
        work = Path(tmp)
        for name, ref, root, required in (
            ("Source", revision, prefix, ("AGENTS.md", "README.md", "CMakeLists.txt", "ifscape.py",
                                         "engine/include/ifscape/ifscape.hpp", "docs/DEVKIT.md",
                                         "reports/v" + VERSION + "/index.html")),
            ("Review", revision + ":reports/v" + VERSION, prefix + "-Review",
             ("index.html", "games.json", "benchmark.json", "screenshots/web/tide_vista.png")),
        ):
            path = work / f"{prefix}-{name}.zip"
            git("archive", "--format=zip", "--mtime=" + timestamp, "--prefix=" + root + "/",
                "--output=" + str(path), ref)
            digest, members = check_archive(path)
            ensure(all(root + "/" + f in members for f in required), f"Missing {name} entries")
            ensure(not any(p.startswith(tuple(root + "/" + d + "/" for d in
                                               (".git", ".tools", ".deps", "build", "dist", "reports/local")))
                           for p in members), "Unexpected development outputs")
            install(path, dest / path.name)
            ensure(sha256(dest / path.name) == digest, path.name)
            verified[path.name] = digest
            print(path.name, path.stat().st_size, "bytes", len(members), "entries")
        sums = work / "SHA256SUMS.txt"
        sums.write_text("".join(f"{verified[k]}  {k}\n" for k in sorted(verified)), encoding="ascii", newline="\n")
        install(sums, dest / sums.name)
    print("Exported", revision, len(verified), "checksums to", dest)


if __name__ == "__main__":
    main()
