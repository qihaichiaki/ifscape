"""Check a Git source export and the offline cache in a genuinely empty project root."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require, released
from tests.support.package_support import VERSION, now
from toolchain.projects.project import read_object, write_json, scratch_dir
from toolchain.build.package import sha256
from toolchain.workspace.installation import STUDIO_SOURCE_LAUNCHER


def prepare(where, archive):
    revision = None
    if not archive:
        archive = where / "source.zip"
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        subprocess.run(["git", "archive", "--format=zip", "--output", str(archive), revision],
                       cwd=ROOT, check=True)
    dest = where / "src"
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None, "Corrupt source archive")
        for member in z.namelist():
            require((dest / member).resolve().is_relative_to(dest), "Invalid source member")
        # Exercise the CLI from a tree where the optional editor never existed.
        prefix = ("Ifscape-v" + VERSION + "/") if "ifscape.py" not in z.namelist() else ""
        keep = [m for m in z.namelist() if not m.removeprefix(prefix).startswith("apps/studio/")
                and m.removeprefix(prefix) != STUDIO_SOURCE_LAUNCHER
                and m.removeprefix(prefix).split("/")[0]
                not in ("Studio.cmd", "Studio.json", "reports", "reviews")]
        z.extractall(dest, keep)
    if not (dest / "ifscape.py").is_file():
        dest = dest / ("Ifscape-v" + VERSION)
    excluded = (".local", "build", ".git", ".tools", ".deps", "dist", "apps/studio", "Studio.cmd", STUDIO_SOURCE_LAUNCHER)
    require((dest / "ifscape.py").is_file() and not any((dest / d).exists() for d in excluded), "Expected clean source")
    return dest, {"revision": revision, "sourceSha256": sha256(archive), "empty": True}


def run(source, temp, kit, jobs, dist=None, studio=None):
    env = os.environ.copy()
    for key in ("EMSDK", "EM_CONFIG", "EM_CACHE", "IFSCAPE_EMSDK", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(key, None)
    # Deliberately use an unavailable proxy only in this child environment.
    # Do not alter system networking. Browser tests need loopback HTTP.
    blocked = "http://127.0.0.1:1"
    env.update(HTTP_PROXY=blocked, HTTPS_PROXY=blocked, ALL_PROXY=blocked, NO_PROXY="localhost,127.0.0.1",
               PIP_NO_INDEX="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1",
               TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp), IFSCAPE_HOME=str(source))

    def execute(*args):
        proc = subprocess.run([sys.executable, *map(str, args)], env=env, cwd=source, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=1200)
        require(proc.returncode == 0, proc.stderr[-3500:] + proc.stdout[-5000:])
        return proc.stdout

    def cli(*args):
        result = json.loads(execute("-S", "ifscape.py", "--json", *args))
        require(result["ok"], result)
        return result

    data = {"python": sys.version.split()[0], "pipNoIndex": True, "externalProxy": blocked, "players": {}}
    plan = json.loads(
        execute("-B", "-S", "-m", "tests", "--list", "--for", "toolchain/workspace/locations.py", "--json")
    )
    query = json.loads(execute("-B", "-S", "-m", "tests", "--find", "audio", "--json"))
    require(
        "cli.locations" in {item["id"] for item in plan["checks"]} and "locations" not in plan["suggested"],
        "Expected a CLI-only test plan",
    )
    require(
        any("cli.mix_audio" in hit["checks"] for hit in query["matches"]) and not (source / ".local").exists(),
        "Expected read-only test discovery without Studio or DevKit",
    )

    begin = time.perf_counter()
    log = execute("scripts/devkit.py", "install", kit)
    require("downloading:" not in log.lower(), "The installer attempted a download")
    data["devkit"] = json.loads(log.splitlines()[-1])
    data["sdkCached"] = [Path(line.split("'")[1]).name for line in log.splitlines()
                         if "already downloaded, skipping" in line and "'" in line]
    require(len(data["sdkCached"]) == 3, "Expected three SDK archives in the offline cache")
    data["restoreSeconds"] = round(time.perf_counter() - begin, 2)
    data["localImports"] = json.loads(execute("-S", "-c", """
import sys, json
from pathlib import Path
p = Path('.local/tools/python').resolve()
sys.path.insert(0,str(p))
import numpy, PIL, playwright
print(json.dumps({m.__name__:Path(m.__file__).is_relative_to(p) for m in (numpy,PIL,playwright)}))
"""))
    require(all(data["localImports"].values()), data)
    print("Restored and loaded the project-local dependencies", data["restoreSeconds"], "s", flush=True)
    for name, match in (("tide", "win.json"), ("vale", "feathers.json"),
                        ("skyway", "win.json"), ("tidal", "win.json")):
        for platform in ("windows", "web"):
            key = name + "-" + platform
            print("Compiling with restored tools:", key, flush=True)
            start = time.perf_counter()
            build = cli("build", name, "-p", platform, "-j", jobs, *(["--tests"] if platform == "windows" else []))
            seconds = time.perf_counter() - start
            report = temp / (key + ".json")
            screen = temp / (key + ".png")
            game = cli("screenshot", name, "-p", platform, "--no-build", "--script", match,
                       "--out", screen, "--report", report)
            info = read_object(report)
            released(info["released"])
            goal = "complete" if name == "skyway" else "won"
            require(info["final"]["state"]["phase"] == goal and game["assertionCount"] > 0, key)
            require(sha256(screen) == game["captures"][-1]["sha256"], key)
            data["players"][key] = {"seconds": round(seconds, 3), "coreTests": build["coreTestsRun"],
                                    "phase": info["final"]["state"]["phase"], "host": game["host"],
                                    "frame": game["frame"], "assertions": game["assertionCount"],
                                    "screenSHA256": sha256(screen), "released": info["released"]}
        for extension in (".json", ".png"):
            kind = "state" if extension == ".json" else "image"
            options = ("--tolerance", ".0001") if kind == "state" else ("--mean-rgb", "3")
            data.setdefault(kind, {})[name] = cli("compare", temp / (name + "-windows" + extension),
                                                 temp / (name + "-web" + extension), *options)
    data["noStudio"] = {"players": {}}
    unavailable = subprocess.run([sys.executable, "-S", "ifscape.py", "studio", "open", "--no-open",
                                  "--serve-seconds", "1", "--json"], cwd=source, env=env, capture_output=True,
                                 encoding="utf-8", timeout=20)
    require(unavailable.returncode == 1 and json.loads(unavailable.stdout)["error"]["code"]
            == "studio_not_installed", "Unexpected Studio fallback")
    for host in ("windows", "web"):
        run = cli("test", "skyway", "-p", host, "--no-build", "--report", temp/f"{host}-tests.json",
                  "--out", temp/("captures-" + host))
        require(run["cases"] and all(row["assertionCount"] > 0 for row in run["cases"]), "Empty replay test")
        print("Packaging without Studio:", host, flush=True)
        packet = cli("package", "skyway", "-p", host, "--dest", temp/"players", "-j", jobs)
        require(packet["profile"] == "release" and sha256(Path(packet["archive"])) == packet["sha256"],
                "Expected a standalone release player")
        data["noStudio"]["players"][host] = {"profile": packet["profile"], "sha256": packet["sha256"],
                                              "cases": len(run["cases"]), "identity": packet["identity"]}
    if dist is not None:
        print(execute("-S", "tests/e2e/offline_handoff.py", "--work", temp, "--dist", dist), flush=True)
        data["handoff"] = read_object(temp / "handoff.json")
    require(not (source/"apps/studio").exists(), "CLI work requires no Studio installation")
    if studio is not None:
        print("Installing the independent Studio component", flush=True)
        from scripts.export import archive_info
        info = archive_info(studio)
        require({"Studio.json", "Studio.cmd", "apps/studio/frontend.lock.json"} <= info["files"].keys()
                and all((k.startswith("apps/studio/") or k in {"Studio.json", "Studio.cmd"})
                        and not (source/k).exists() for k in info["files"]), "Unexpected Studio archive")
        with zipfile.ZipFile(studio) as bundle:
            bundle.extractall(source)
        rebuilt = json.loads(execute("-S", "apps/studio/build.py", "--out", temp/"rebuilt-Studio.zip"))
        require(rebuilt["sha256"] == info["sha256"], "Rebuilt component changed")
        cli("build", "skyway", "-p", "web", "--dev", "-j", jobs)
        data["studio"] = {**json.loads(execute("-S", "apps/studio/tests/offline.py")),
                          "archive": info["sha256"], "rebuilt": rebuilt["sha256"]}
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--source", type=Path, help="use this source ZIP instead of Git HEAD")
    parser.add_argument("--dist", type=Path, help="also replay feedback from all four shipping development ZIPs")
    parser.add_argument("--studio", type=Path, help="install and launch this separate Studio ZIP after the CLI checks")
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    result = {"version": VERSION, "startedUtc": now()}
    with tempfile.TemporaryDirectory(prefix="kit-", dir=scratch_dir()) as dest:
        tmp = Path(dest)
        source, result["source"] = prepare(tmp, args.source)
        result.update(run(source, tmp, args.kit.resolve(), args.jobs, args.dist.resolve() if args.dist else None,
                          args.studio.resolve() if args.studio else None))
    result.update(ok=True, finishedUtc=now())
    write_json(args.reports / "devkit.json", result)
    print("Fresh installation, builds and full game replays passed.")


if __name__ == "__main__":
    main()
