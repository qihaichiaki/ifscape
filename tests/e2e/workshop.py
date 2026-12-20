"""Exercise a disposable Windows kit after unpacking, including actual WPF exports.

Run through tests/support/isolated_desktop.py on a trusted, fresh kit. The test
retains its demonstration project, builds and installer-local data for review.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import json
import os
import subprocess
import sys
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import isolated_desktop
from tests.support.host import require
from toolchain.build.package import sha256
from toolchain.projects.project import read_object, write_json
from toolchain.workspace.locations import linked


def check_zip(path, platform, profile):
    manifest = read_object(path.with_suffix(".manifest.json"))
    require(manifest["sha256"] == sha256(path), "Player ZIP hash mismatch")
    require((manifest["platform"], manifest["profile"]) == (platform, profile), "Wrong player flavor")
    with zipfile.ZipFile(path) as archive:
        require(
            archive.testzip() is None and set(archive.namelist()) == manifest["files"].keys(), "Incorrect ZIP inventory"
        )
        require(any("LICENSES/" in name for name in archive.namelist()), "Missing runtime notices")
        require(("PLAYTEST.md" in archive.namelist()) == (profile == "dev"), "Wrong developer controls")
    return {k: manifest[k] for k in ("project", "platform", "profile", "bytes", "sha256", "identity")}


def exercise(kit, work, desktop):
    library = kit.parent / "Projects"
    require(not library.exists() and not linked(library), "Use an unpacked kit without an existing project library.")
    for name in (".ifscape.local.json", "userdata/hub/workspace.json"):
        require(not (kit / name).exists() and not linked(kit / name), "Use an unconfigured disposable kit.")
    work.mkdir(parents=True, exist_ok=False)
    out = work / "images"
    out.mkdir()
    scratch = work / "scratch"
    scratch.mkdir()
    cwd = work / "terminal"
    cwd.mkdir()
    shadow = str(cwd / "not-installed")
    env = dict(
        os.environ,
        IFSCAPE_HOME=shadow,
        IFSCAPE_EMSDK=shadow,
        EM_CONFIG=shadow,
        PYTHONHOME=shadow,
        PYTHONPATH=shadow,
        IFSCAPE_TEST_DESKTOP=desktop,
        TMP=str(scratch),
        TEMP=str(scratch),
        TMPDIR=str(scratch),
        PIP_NO_INDEX="1",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        NO_PROXY="localhost,127.0.0.1,::1",
    )
    env.pop("IFSCAPE_HUB_CONFIG", None)

    def cli(*args, shell=env, fail=False):
        print("Checking", *args[:2], flush=True)
        process = subprocess.run(
            [kit / "Ifscape.Cli.exe", "--json", *map(str, args)], cwd=cwd, env=shell, capture_output=True, timeout=900
        )
        require(process.stdout, process.stderr.decode("utf-8", errors="replace")[-1000:])
        data = json.loads(process.stdout)
        require((process.returncode != 0) == fail and data["ok"] != fail, str(data.get("error", "wrong status")))
        return data

    registration = cli("hub", "settings")
    tools = registration["tools"]
    require(tools.get("webMode") == "standalone" and Path(tools["web"]).is_relative_to(kit), "Expected bundled SDK")
    require(Path(registration["library"]) == library and not library.exists(), "Wrong portable library")
    # Supply CMake and Ninja directly, hide Visual Studio discovery and the
    # compiler toolset. This is an isolated process change, never a system edit.
    web = dict(env)
    web["ProgramFiles(x86)"] = shadow
    win = Path(os.environ["SystemRoot"])
    web["PATH"] = os.pathsep.join(
        map(str, (Path(tools["cmake"]).parent, Path(tools["ninja"]).parent, win / "System32", win))
    )
    for name in ("VCINSTALLDIR", "VCTOOLSINSTALLDIR", "VSINSTALLDIR", "INCLUDE", "LIB", "LIBPATH", "VSCMD_VER"):
        web.pop(name, None)
    status = cli("hub", "doctor", "--require", "studio", shell=web)
    require(not status["targets"]["windows"]["ready"], "The isolated environment still detects native tools")
    require(
        cli("hub", "doctor", "--require", "windows", shell=web, fail=True)["error"]["code"] == "missing_tools",
        "Native diagnostic should fail with a useful error",
    )
    game = cli("hub", "create", "云下 小飞鱼", "--template", "minnow")
    folder = Path(game["path"])
    require(folder.parent == library, "Project created in the wrong library")
    reopened = cli("hub", "remember", folder / "game.json")
    require(reopened["copy"] == game["copy"], "Reopened a different copy")
    require(Path(reopened["cover"]) == Path(game["cover"]) == folder / "cover.png", "Wrong copy's cover")
    cli("validate", folder)
    # Exercise transfer on a synthetic file only. Never read a real player's files.
    source = work / "old"
    save = Path(game["id"]) / "save-demo.json"
    write_json(source / save, {"score": 4})
    migration = ("paths", "migrate", "saves", "--from", source)
    require(cli(*migration)["copied"] == 0, "Migration preview wrote data")
    require(cli(*migration, "--copy")["copied"] == 1, "Migration failed")
    require(cli(*migration, "--verify")["count"] == 1, "Save verification failed")
    require(sha256(source / save) == sha256(kit / "userdata/saves" / save), "Different save bytes")
    generated = work / "fresh.glb"
    subprocess.run(
        [kit / "Runtime/python.exe", "-E", "-s", "-B", "-X", "utf8", folder / "art/minnow.py", generated],
        cwd=cwd,
        env=env,
        timeout=120,
        check=True,
    )
    require(
        sha256(generated) == sha256(folder / "assets/minnow.glb"), "Bundled authoring tools rebuilt a different GLB"
    )
    print("Testing Windows exports from Hub", flush=True)
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-STA",
            "-File",
            Path(__file__).with_name("desktop_hub.ps1"),
            kit,
            out,
            "export",
            work,
        ],
        cwd=cwd,
        env=dict(env, IFSCAPE_TEST_GAME=game["id"]),
        capture_output=True,
        timeout=1900,
        encoding="utf-8",
        errors="replace",
    )
    require(result.returncode == 0 and "DONE" in result.stdout, (result.stdout + result.stderr)[-2400:])
    files = [Path(line[4:]) for line in result.stdout.splitlines() if line.startswith("ZIP ")]
    require(len(set(files)) == 2 and all(p.is_relative_to(work) for p in files), "Lost an export")
    packages = [check_zip(path, "windows", "release") for path in files]
    require(packages[0]["identity"] == packages[1]["identity"], "Same game exported with different inputs")
    opened = cli("studio", "open", folder, "--no-open", "--serve-seconds", 2, "-j", 3, shell=web)
    require(not opened["opened"] and Path(opened["path"]) == folder, "Studio opened the wrong copy")
    target = ("hub", "export", folder, "--dev", "-p", "web", "--dest", work / "web")
    expected = cli(*target, "--preview", shell=web)["expected"]
    delivery = cli(*target, "--expect", expected, "-j", 3, shell=web)
    packages.append(check_zip(Path(delivery["archive"]), "web", "dev"))
    verified = cli("hub", "verify")
    return {
        "revision": verified["revision"],
        "checked": verified["checked"],
        "packages": packages,
        "asset": sha256(generated),
        "webWithoutVisualStudioDiscovery": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path, help="fresh disposable standalone installation")
    parser.add_argument("--work", type=Path, required=True, help="new local results folder outside the installation")
    args = parser.parse_args()
    api = isolated_desktop.Windows()
    desktop = api.name(api.current(api.thread()))
    require(desktop.startswith("IfscapeQA-"), "Run via tests/support/isolated_desktop.py")
    isolated_desktop.probe(api, desktop)
    kit, work = args.install.absolute(), args.work.absolute()
    require(kit.resolve() == kit and work.resolve() == work and not work.is_relative_to(kit), "Use unlinked paths")
    report = exercise(kit, work, desktop)
    write_json(work / "workshop.json", {**report, "ok": True})
    print("Verified", report["checked"], "installed files and", len(report["packages"]), "player exports")


if __name__ == "__main__":
    main()
