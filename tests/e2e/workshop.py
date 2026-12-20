"""Exercise a disposable Windows kit after unpacking, including actual WPF exports.

Run through tests/support/isolated_desktop.py on a trusted, fresh kit. The test
retains its demonstration project, builds and installer-local data for review.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
from pathlib import Path
import json
import os
import subprocess
import sys
from types import SimpleNamespace
import wave
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import isolated_desktop
from tests.support.host import require
from toolchain.build.package import sha256
from toolchain.projects.project import read_object, write_json
from toolchain.workspace.locations import linked


def check_resources(archive, platform, project, shaders):
    """Compare real mounted resources with the disposable copy the creator edited."""
    expected = {"game.json": sha256(project / "game.json"), **shaders}
    for folder in ("assets", "scenes"):
        for path in (project / folder).rglob("*"):
            require(not linked(path) and path.resolve().is_relative_to(project), "Unexpected linked starter resource")
            if path.is_file():
                expected[path.relative_to(project).as_posix()] = sha256(path)

    def mounted(name):
        return name == "game.json" or name.startswith(("engine/shaders/", "assets/", "scenes/"))

    actual = {}
    if platform == "windows":
        for entry in archive.namelist():
            if entry.startswith("data/") and mounted(entry[5:]):
                actual[entry[5:]] = hashlib.sha256(archive.read(entry)).hexdigest()
    else:
        with archive.open("game.data") as stream:
            require(stream.read(8) == b"IFSRES1\n", "Unexpected Web archive")
            entries = json.loads(stream.read(int.from_bytes(stream.read(4), "little")))
            for name, size, digest in entries:
                data = stream.read(size)
                if mounted(name):
                    actual[name] = hashlib.sha256(data).hexdigest()
                    require(actual[name] == digest, f"Wrong resource digest for {name}")
    changed = sorted(name for name in expected.keys() | actual.keys() if expected.get(name) != actual.get(name))
    require(not changed, f"{platform} mounted resources differ from the workbench: {changed[:10]}")
    return len(actual)


def check_zip(path, platform, profile, project, shaders):
    manifest = read_object(path.with_suffix(".manifest.json"))
    require(manifest["sha256"] == sha256(path), "Player ZIP hash mismatch")
    require((manifest["platform"], manifest["profile"]) == (platform, profile), "Wrong player flavor")
    with zipfile.ZipFile(path) as archive:
        require(
            archive.testzip() is None and set(archive.namelist()) == manifest["files"].keys(), "Incorrect ZIP inventory"
        )
        require(any("LICENSES/" in name for name in archive.namelist()), "Missing runtime notices")
        require(("PLAYTEST.md" in archive.namelist()) == (profile == "dev"), "Wrong developer controls")
        count = check_resources(archive, platform, project, shaders)
    result = {k: manifest[k] for k in ("project", "platform", "profile", "bytes", "sha256", "identity")}
    return {**result, "verifiedResources": count}


def reuse_prefab(cli, project):
    """Extract a real mesh, add a linked instance and check the edit in the installed player."""
    path = project / read_object(project / "game.json")["scene"]
    scene = read_object(path)
    source = next(row for row in scene["entities"] if "mesh" in row and row["id"] != "ground")
    name = "assets/reusable/方块.prefab.json"
    args = ("asset", "prefab", project, "--entity", source["id"], "--out", name)
    original = sha256(path)
    extracted = cli(*args)
    require(extracted["declaration"] == {"source": name}, "Prefab extraction lost its relative asset path")
    digest = sha256(project / name)
    require(cli(*args, fail=True)["error"]["code"] == "exists", "Overwrote an existing prefab")
    require(sha256(path) == original and sha256(project / name) == digest, "Extraction modified the source or asset")
    scene.setdefault("prefabs", {})["tile"] = extracted["declaration"]
    scene["entities"].append({"id": "linked", "prefab": "tile", "position": [2, 0.9, 0]})
    write_json(path, scene)
    item = cli("asset", "prefab", project, "--entity", "linked")
    require(item["effective"]["mesh"] == source["mesh"], "Installed CLI did not resolve linked scene content")


def native_device(report, requested):
    device = report.get("device") or {}
    path = device.get("path")
    expected = {"gl43": ("opengl", "OpenGL"), "d3d12": ("d3d12", "Direct3D 12")}
    require(
        path in expected
        and expected[path] == (report.get("host"), device.get("backend"))
        and device.get("requested") == requested
        and requested in ("auto", path),
        f"Inconsistent Windows renderer for {requested}: {report.get('host')} / {device}",
    )
    return device


def review_course(cli, project, out):
    """Collect an offline visual and audio review without a compiler ledger."""
    folder = out / "运动研读"
    result = cli(
        "study",
        project,
        "-p",
        "windows",
        "--no-build",
        "--script",
        "course.json",
        "--at",
        "0,82,150",
        "--select",
        "/state/speed",
        "--entity",
        "actor",
        "--wav",
        "--out",
        folder,
    )
    report = read_object(folder / "index.json")
    automatic = native_device(report, "auto")
    require(automatic == native_device(result, "auto"), "The study reply and its index disagree about the device")
    require(result["ticks"] == [0, 82, 150], "Missing study moments")
    # Only force the working path. An OpenGL machine may lack D3D12 and the
    # converse is also possible. This must reuse the same prebuilt test host.
    path = automatic["path"]
    pointer = "/resources/gpu/device/path"
    manual = cli("inspect", project, "-p", "windows", "--render", "--no-build", "--renderer", path, "--select", pointer)
    require(manual["selected"][pointer] == path, "The player did not use the requested renderer")
    explicit = native_device(manual, path)
    require(read_object(project / "game.json")["script"] in report["sourceFiles"], "Missing Lua source")
    require((folder / "index.html").is_file() and (folder / "sheet.png").is_file(), "Missing visual review")
    images = []
    for moment in report["moments"]:
        require("actor" in moment["entities"], "Missing player observation")
        digest = sha256(folder / moment["image"])
        require(digest == moment["sha256"], "Study frame differs from its receipt")
        images.append(digest)
    require(len(set(images)) == 3, "Missing motion between study frames")
    with wave.open(str(folder / "mix.wav"), "rb") as audio:
        frames = audio.getnframes()
        require(frames == report["audioMix"]["frames"] and any(audio.readframes(frames)), "Missing game audio")
    return {
        "ticks": result["ticks"],
        "images": images,
        "audioFrames": frames,
        "device": automatic,
        "explicit": explicit,
    }


def observe_player(cli, project, out):
    """Use only the public CLI to inspect one explicitly controlled, hidden window."""
    game = ("live", project, "--dev")
    fields = ("--select", "/session/ticks")

    def session(action, *args, **payload):
        request = json.dumps({"op": "session", "action": action, **payload})
        return cli(*game, *args, "--op", request)

    start = session("status", "--start", "--hidden", "--paused", *fields)
    try:
        require(start["selected"]["/session/ticks"] == 0, "Live player advanced before the first command")
        require(cli("hub", "live", "--project", project)["running"] == 1, "Missing live player registration")
        steps = [
            {"op": "key", "key": "W", "down": True},
            {"op": "advance", "frames": 28},
            {"op": "key", "key": "W", "down": False},
            {"op": "advance", "frames": 6},
        ]
        seek = session("seek", *fields, recording={"steps": steps})
        require(seek["selected"]["/session/ticks"] == 34, "Incorrect player time")
        hashes = {}
        for mode in ("scene", "game"):
            snapshot = session("observe", query={}, gameOnly=mode == "game")
            require(snapshot["session"]["ticks"] == 34, "Capturing an image changed the simulation")
            prefix, _, payload = snapshot["image"].partition(",")
            require(prefix == "data:image/png;base64", "Expected a native PNG")
            image = base64.b64decode(payload, validate=True)
            require(image.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid captured PNG")
            (out / f"live-{mode}.png").write_bytes(image)
            hashes[mode] = hashlib.sha256(image).hexdigest()
        require(hashes["game"] != hashes["scene"], "Missing game interface")
    finally:
        stopped = session("status", "--close", *fields)
        require(not any(stopped["released"].values()), "Live player leaked resources")
    require(cli("hub", "live", "--project", project)["running"] == 0, "Live registration remained active")
    return {"ticks": 34, "images": hashes}


def studio_targets(kit, work, env, *, web, compact):
    """Drive the WPF entry points and the actual installed editor across the private desktop."""
    from apps.studio.tests.browser import browser, page_for, shot

    title = "工作台 运动 " + work.name[:20]
    out = work / "images"
    library = kit.parent / "Projects"
    expected = ["windows", "web"] if web else ["windows"]
    verified = {}
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-STA",
        "-File",
        Path(__file__).with_name("desktop_hub.ps1"),
        kit,
        out,
        "targets",
        library,
    ]
    child = dict(env, IFSCAPE_TEST_TITLE=title, IFSCAPE_TEST_WEB=str(int(web)), IFSCAPE_TEST_COMPACT=str(int(compact)))
    print("Opening Studio from the installed Hub", flush=True)
    # Playwright belongs to this external QA harness. The Windows-only kit
    # never loads Playwright or requires a bundled automation browser.
    with (
        browser() as chromium,
        subprocess.Popen(
            command,
            cwd=work,
            env=child,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        ) as worker,
    ):
        done = False
        for line in worker.stdout:
            event, _, data = line.strip().partition(" ")
            if event == "OPEN":
                target = expected[len(verified)]
                require(data.startswith("http://127.0.0.1:"), "Unexpected Studio URL")
                page, errors = page_for(chromium, SimpleNamespace(url=data))
                try:
                    require((page.locator("iframe").count() == 0) == (target == "windows"), "Wrong Studio host")
                    page.keyboard.press("F5")
                    page.wait_for_selector("#studio.playing")
                    page.wait_for_function(
                        r"() => Number(document.querySelector('#currentTicks')?.textContent.match(/(\d+)\s*帧/)?.[1]) > 2"
                    )
                    page.keyboard.press("F8")
                    page.wait_for_selector("#note")
                    verified[target] = page.locator("#currentTicks").inner_text()
                    shot(page, out / f"studio-{target}.png")
                    require(not errors, errors)
                    print(f"Studio {target} F5 and F8 passed", flush=True)
                except Exception:
                    page.screenshot(path=out / f"failure-{target}.png")
                    raise
                finally:
                    page.close()
            elif event == "WEB_NEXT":
                worker.stdin.write("continue\n")
                worker.stdin.flush()
            elif event == "FAILED":
                raise AssertionError(data)
            elif event == "DONE":
                done = True
        require(worker.wait(timeout=20) == 0 and done, "WPF Studio driver failed")
    require(list(verified) == expected, "A Studio target was skipped")
    require(read_object(library / title / "game.json")["title"] == title, "Lost the new Windows Studio project")
    require((library / title / "assets/gait.motion.json").is_file(), "Opened the wrong third-person starter")
    return verified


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

    receipt = read_object(kit / "package.json")
    shaders = {
        name.removeprefix("Engine/"): digest
        for name, digest in read_object(kit / "Engine/Authoring.json")["files"].items()
        if name.startswith("Engine/engine/shaders/")
    }
    require(shaders, "Missing engine shaders")
    players = receipt.get("luaPlayers", [])
    native = "windows" in players
    bundled_web = "web" in players
    compact = receipt.get("sdkMode") == "lua"
    # Hide compiler discovery in the child processes only. Keep the browser
    # address explicitly when it happens to live under Program Files (x86).
    from toolchain.sessions.web import browser_path

    browser = browser_path()
    win = Path(os.environ["SystemRoot"])
    basic = [win / "System32", win, win / "System32/WindowsPowerShell/v1.0"]
    bare = dict(env)
    bare["ProgramFiles(x86)"] = shadow
    bare["PATH"] = os.pathsep.join(map(str, basic))
    if browser:
        bare["IFSCAPE_BROWSER"] = browser
    for name in ("VCINSTALLDIR", "VCTOOLSINSTALLDIR", "VSINSTALLDIR", "INCLUDE", "LIB", "LIBPATH", "VSCMD_VER"):
        bare.pop(name, None)
    original = dict(env)
    if native:
        env.clear()
        env.update(bare)
    registration = cli("hub", "settings")
    require(registration["luaPlayers"] == players, "Player selection changed")
    check = cli("guide", "--check")
    require(check["mode"] == "workshop" and check["counts"]["lua"], "Offline guide missing from workbench")
    reference = cli("guide", "--detail", "lua:footing3D")
    require(
        reference["bundledLua"] == native and "c.footing3D(" in reference["item"]["example"]["code"],
        "Offline guide has no usable Lua example",
    )
    benchmark = cli("guide", "--target", "web", "--detail", "cli:benchmark")
    require(
        benchmark["bundledLua"] == bundled_web
        and "--profile" in benchmark["item"]["unsupportedOptions"]
        and benchmark["item"]["example"]["code"].startswith(".\\Ifscape.Cli.exe benchmark"),
        "Offline guide selected the wrong target or launcher",
    )
    require(Path(registration["library"]) == library and not library.exists(), "Wrong portable library")
    if compact:
        require(not (kit / "Engine/.local/tools/emsdk-4.0.16").exists(), "Unexpected compiler SDK")
    if native:
        status = cli("hub", "doctor", "--require", "windows")
        require(not status["targets"]["windows-cpp"]["ready"], "MSVC still available")
        require(not status["targets"]["web-cpp"]["ready"], "Web compiler tools still available")
        if compact and not bundled_web:
            require(not status["targets"]["web-test"]["ready"], "Unexpected Web automation dependencies")
    web = dict(bare)
    if not compact and not bundled_web:
        tools = cli("hub", "settings", shell=original)["tools"]
        require(tools.get("webMode") == "standalone" and Path(tools["web"]).is_relative_to(kit), "Expected bundled SDK")
        web["PATH"] = os.pathsep.join(map(str, [Path(tools["cmake"]).parent, Path(tools["ninja"]).parent, *basic]))
    if not compact or bundled_web:
        status = cli("hub", "doctor", "--require", "studio-web", shell=web)
        require(not status["targets"]["windows-cpp"]["ready"], "The isolated environment still detects native tools")
    require(
        cli("hub", "doctor", "--require", "windows-cpp", shell=web, fail=True)["error"]["code"] == "missing_tools",
        "Native compiler diagnostic should fail with a useful error",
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

    def regenerate(script, output):
        subprocess.run(
            [kit / "Runtime/python.exe", "-E", "-s", "-B", "-X", "utf8", script, output],
            cwd=cwd,
            env=env,
            timeout=120,
            check=True,
        )

    generated = work / "fresh.glb"
    regenerate(folder / "art/minnow.py", generated)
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
        env=dict(
            env,
            IFSCAPE_TEST_GAME=game["id"],
            IFSCAPE_TEST_PLAYER_COPY=str(folder),
            IFSCAPE_TEST_NATIVE="1" if native else "0",
        ),
        capture_output=True,
        timeout=1900,
        encoding="utf-8",
        errors="replace",
    )
    require(result.returncode == 0 and "DONE" in result.stdout, (result.stdout + result.stderr)[-2400:])
    require("PLAYER_SETTINGS_OK" in result.stdout, "Player settings were not saved and restored")
    require(not native or "NATIVE OK" in result.stdout, "Native play action not exercised")
    files = [Path(line[4:]) for line in result.stdout.splitlines() if line.startswith("ZIP ")]
    require(len(set(files)) == 2 and all(p.is_relative_to(work) for p in files), "Lost an export")
    packages = [check_zip(path, "windows", "release", folder, shaders) for path in files]
    require(packages[0]["identity"] == packages[1]["identity"], "Same game exported with different inputs")
    require(packages[0]["sha256"] == packages[1]["sha256"], "Repeat export produced a different archive")
    require(
        files[0].with_suffix(".manifest.json").read_bytes() == files[1].with_suffix(".manifest.json").read_bytes(),
        "ZIP-only delivery changed the manifest",
    )
    direct = cli("package", folder, "-p", "windows", "--no-build", "--zip-only", "--dest", work / "cli")
    require(direct["zipOnly"] and direct["directory"] is None, "Unexpected loose player")
    require(direct["work"]["copyMs"] == 0 and direct["sha256"] == packages[0]["sha256"], "Different CLI delivery")
    packages.append(check_zip(Path(direct["archive"]), "windows", "release", folder, shaders))
    from tests.e2e.desktop_hub import launch_window
    from tests.support.player_metadata import check_metadata

    release = work / "玩家 副本"
    release.mkdir()
    with zipfile.ZipFile(files[0]) as archive:
        require(
            all((release / name).resolve().is_relative_to(release) for name in archive.namelist()), "Unsafe release"
        )
        archive.extractall(release)
    player = dict(bare)
    player.pop("IFSCAPE_HOME", None)
    check_metadata(release / (game["id"] + ".exe"), folder, kit / "Engine")
    launch = launch_window(release / (game["id"] + ".exe"), game["title"], env=player, cwd=cwd)
    tests = {}

    def test_game(project, target):
        built = cli("build", project, "-p", target, "-j", 3)
        detail = built["work"]
        require(detail["luaPlayer"]["profile"] == "test" and detail["targets"]["compiled"] == 0, "Compiled code")
        replay = cli("test", project, "--no-build", "-p", target, "--render")
        require(replay["passed"] and replay["failed"] == 0, "Failed replay")
        tests[f"{project.name}/{target}"] = replay["passed"]

    def export(target, dev, shell, project=folder):
        command = ["hub", "export", project, "-p", target, "--dest", work / target]
        if dev:
            command.append("--dev")
        expected = cli(*command, "--preview", shell=shell)["expected"]
        delivery = cli(*command, "--expect", expected, "-j", 3, shell=shell)
        path = Path(delivery["archive"])
        package = check_zip(path, target, "dev" if dev else "release", project, shaders)
        if project != folder:
            with zipfile.ZipFile(path) as archive:
                require(archive.read("NOTICE.txt") == (project / "NOTICE.txt").read_bytes(), "Lost motion credits")
                controls = (project / "PLAY.md").read_text(encoding="utf-8").strip()
                require(controls in archive.read("README.md").decode("utf-8"), "Lost player controls")
        packages.append(package)

    previews = {}
    observed = {}
    review = {}
    if native:
        test_game(folder, "windows")
        export("windows", True, env)
        plain = cli("new", work / "默认 三维", "--id", "from_cli")
        require(plain["template"] == "basic3d", "Default CLI project should be playable without a compiler")
        test_game(Path(plain["path"]), "windows")
        basic = cli("hub", "create", "默认 起点")
        require(basic["template"] == "basic3d", "Default Hub scene should use Lua")
        reuse_prefab(cli, Path(basic["path"]))
        test_game(Path(basic["path"]), "windows")
        cpp = cli("hub", "create", "编译工具 检查", "--template", "3d")
        error = cli("build", cpp["path"], "-p", "windows", fail=True)["error"]
        require(error["code"] == "missing_build_tools" and "windows-cpp" in error["remedy"], "No C++ remedy")
        for template in ("platformer", "thirdperson", "locomotion"):
            copy = cli("hub", "create", "原生 试玩 " + template, "--template", template)
            project = Path(copy["path"])
            test_game(project, "windows")
            if bundled_web:
                test_game(project, "web")
            if template == "locomotion":
                require((project / "assets/actor.graph.json").is_file(), "Missing player animation graph")
                review = review_course(cli, project, out)
                observed = observe_player(cli, project, out)
                regenerate(project / "art/step.py", work / "step.wav")
                regenerate(project / "art/surface.py", work / "materials")
                require(sha256(work / "step.wav") == sha256(project / "assets/sound/step.wav"), "Step audio changed")
                for name in ("panel.png", "panel_normal.png", "facade.png"):
                    require(sha256(work / "materials" / name) == sha256(project / "assets/materials" / name), name)
                export("windows", False, env, project)
                if bundled_web:
                    export("web", False, web, project)
        previews = studio_targets(kit, work, env, web=bundled_web, compact=compact)
    if not compact or bundled_web:
        opened = cli("studio", "open", folder, "--target", "web", "--no-open", "--serve-seconds", 2, "-j", 3, shell=web)
        require(not opened["opened"] and Path(opened["path"]) == folder, "Studio opened the wrong copy")
        export("web", True, web)
        if bundled_web:
            test_game(folder, "web")
            export("web", False, web)
    owners = {item["project"] for item in packages}
    require(len(owners) == (2 if native else 1), "Lost starter export")
    for owner in owners:
        require(
            len({item["identity"] for item in packages if item["project"] == owner}) == 1, "Mismatched game identity"
        )
    verified = cli("hub", "verify")
    return {
        "revision": verified["revision"],
        "checked": verified["checked"],
        "packages": packages,
        "asset": sha256(generated),
        "shaders": len(shaders),
        "webWithoutVisualStudioDiscovery": not compact or bundled_web,
        "withoutCompilers": players,
        "nativeWindow": native,
        "releaseLaunch": launch,
        "studio": previews,
        "live": observed,
        "study": review,
        "replays": tests,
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
