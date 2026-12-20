"""Exercise the daily shared SDK, resource changes in place and independent clean players."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.cli import cli as source_cli
from tests.support.host import require, released
from tests.performance.iteration import save_inputs
from tests.support.package_support import PLATFORMS, now
from toolchain.paths import TOOLS
from toolchain.inspection.compare import OBSERVATIONS, differences, pixels
from toolchain.build.package import sha256
from toolchain.projects.project import Project, read_object, scratch_dir, write_json
from toolchain.build.toolchain import SDK


def run(args, scratch, engine, platform):
    env = dict(os.environ, IFSCAPE_HOME=str(engine), IFSCAPE_EMSDK=os.environ.get("IFSCAPE_EMSDK", str(SDK)),
               PYTHONPATH=str(TOOLS / "python"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    root = scratch / platform
    project = root / "星点"
    sibling = root / "other"
    for target in [project, sibling]:
        shutil.copytree(engine / "templates/2d", target)
    desc = read_object(sibling / "game.json")
    desc["id"] = "sibling"
    write_json(sibling / "game.json", desc)
    build = engine / ".local/build" / Project.load(str(project)).workspace / platform
    staged = build / ("staging" if platform == "web" else "bin") / "data"
    binary = build / "bin"
    code = ["game.js", "game.wasm"] if platform == "web" else ["starter2d.exe"]
    script = root / "flight.json"
    write_json(script, {"seed": 7, "steps": [
        {"op": "key", "key": "D", "down": True}, {"op": "advance", "frames": 50},
        {"op": "assert", "path": "/state/score", "eq": 1}]})

    def cli(cmd, *flags, game=project):
        started = time.perf_counter()
        result = source_cli(cmd, game, "-p", platform, *flags, engine=engine, env=env, timeout=1200)
        result["wallMs"] = round((time.perf_counter()-started)*1000, 2)
        return result

    def compile_game(*flags, **kwargs):
        result = cli("build", "--jobs", args.jobs, *flags, **kwargs)
        return dict(wallMs=result["wallMs"], **result["work"])

    def frame(label, *flags):
        output = root / (label + ".json")
        picture = root / (label + ".png")
        cli("screenshot", *flags, "--no-build", "--script", script, "--report", output, "--out", picture)
        state = read_object(output)
        released(state["released"])
        return {k: v for k, v in state["final"].items() if k not in OBSERVATIONS}, picture

    def validate_files():
        expected = {entry.relative_to(project).as_posix() for entry in (project / "assets").rglob("*") if entry.is_file()}
        actual = {entry.relative_to(staged).as_posix() for entry in (staged / "assets").rglob("*") if entry.is_file()}
        require(expected == actual, [expected, actual])
        for asset in expected:
            require(sha256(project / asset) == sha256(staged / asset), asset)
        return actual

    def code_status():
        return {p: [sha256(binary / p), (binary / p).stat().st_mtime_ns] for p in code}

    def check_no_link(work):
        for key in ("engine", "targets"):
            require(work[key]["compiled"] == 0 and not work[key]["links"] and not work[key]["libraries"], work)
        require(code_status() == player, "Player unexpectedly changed")

    first = compile_game()
    other = compile_game(game=sibling)
    require(first["engine"]["compiled"] > 0 and not other["engine"]["compiled"], [first, other])
    require(not other["engine"]["libraries"], other)
    cli("test", "--no-build", "--report", root / "other.json", game=sibling)
    summary = {"first": first, "secondGame": other, "changes": {}}
    if platform == "windows":
        from tests.support.player_metadata import check_metadata

        def verify_metadata(folder):
            game = Project.load(str(folder))
            executable = build.parent.parent / game.workspace / platform / "bin" / (game.id + ".exe")
            check_metadata(executable, folder, engine)

        require(not any(s.endswith("windows.cpp.obj") for s in other["targets"]["objects"]), other)
        scripted = root / "独立脚本"
        shutil.copytree(host.ROOT / "templates/basic2d", scripted)
        shell = compile_game(game=scripted)
        require(not shell["engine"]["compiled"], shell)
        require(not shell["targets"]["compiled"] and shell["playerResourceWritten"], shell)
        require(shell["targets"]["links"] == ["basic2d.exe"], shell)
        verify_metadata(scripted)
        cli("test", "--no-build", "--headless", "--report", root / "scripted.json", game=scripted)
        summary["scripted"] = shell
        # Metadata must follow the actual bytes even if an editor restores old mtimes.
        verify_metadata(sibling)
        descriptor = sibling / "game.json"
        previous = descriptor.stat()
        write_json(descriptor, dict(desc, title='“潮汐” 🎨 "90%" @id@'))
        os.utime(descriptor, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        for change in ("title", "icon"):
            if change == "icon":
                shutil.copyfile(host.ROOT / "examples/tidal/assets/icon.ico", sibling / "assets/icon.ico")
            result = compile_game(game=sibling)
            for part in ("engine", "targets"):
                require(not result[part]["compiled"] and not result[part]["configured"], result)
            require(result["playerResourceWritten"] and result["targets"]["links"] == ["sibling.exe"], result)
            verify_metadata(sibling)
            summary[change] = result
        same = compile_game(game=sibling)
        require(not same["playerResourceWritten"] and not same["targets"]["links"], same)
        # A precompiled API header must never get ahead of an earlier game
        # directive. Exercise both directions without deleting the build.
        source = sibling / "src/game.cpp"
        original_source = source.read_bytes()
        require(any("cmake_pch" in s for s in other["targets"]["objects"]), "No API PCH on a fresh project")
        source.write_bytes(b"#ifdef GLM_VERSION\n#error Unexpected forced header\n#endif\n" + original_source)
        skipped = compile_game(game=sibling)
        require(skipped["targets"]["compiled"] == 1 and skipped["targets"]["links"], skipped)
        source.write_bytes(original_source)
        restored = compile_game(game=sibling)
        require(restored["targets"]["compiled"] >= 1 and restored["targets"]["links"], restored)
        cli("test", "--no-build", "--report", root / "restored.json", game=sibling)
        summary["gamePch"] = {"customPrelude": skipped, "restored": restored}
        # Introduce C only after the C++ game is configured, then change a
        # header shared by C and C++. A C++ PCH cannot enter the C unit.
        native = source.with_name("score.c")
        local = source.with_name("score.h")
        local.write_bytes(b"#define BASE 2\n")
        native.write_bytes(
            b'#ifdef __cplusplus\n#error expected C\n#endif\n#include "score.h"\nint bonus(void) {return BASE;}\n'
        )
        source.write_bytes(
            original_source.replace(
                b"namespace ifscape {", b'#include "score.h"\nextern "C" int bonus(void);\nnamespace ifscape {'
            ).replace(b'ctx.state["score"] = 0;', b'ctx.state["score"] = bonus() + BASE;')
        )
        for value in (2, 3):
            local.write_bytes(f"#define BASE {value}\n".encode())
            mixed = compile_game(game=sibling)
            require(mixed["targets"]["compiled"] == 2 and not mixed["engine"]["compiled"], mixed)
            case = root / "mixed.json"
            write_json(
                case,
                {"steps": [{"op": "advance", "frames": 1}, {"op": "assert", "path": "/state/score", "eq": value * 2}]},
            )
            cli("test", "--no-build", "--headless", "--script", case, game=sibling)
            summary["insertC" if value == 2 else "sharedCHeader"] = mixed
        source.write_bytes(original_source)
        native.unlink()
        local.unlink()
        summary["removeC"] = compile_game(game=sibling)
    # New source, removed source and a shared header are dependencies even on a warm build.
    extra = sibling / "src/new.cpp"
    extra.write_bytes(b"int extra() { return 1; }\n")
    added = compile_game(game=sibling)
    require(added["targets"]["compiled"] == 1 and added["targets"]["links"], added)
    extra.unlink()
    removed = compile_game(game=sibling)
    require(removed["targets"]["links"], removed)
    header = engine / "engine/include/ifscape/ifscape.hpp"
    with header.open("ab") as f:
        f.write(b"\n// build cache test\n")
    public = compile_game()
    require(public["engine"]["compiled"] and public["targets"]["compiled"] and public["targets"]["links"], public)
    other_header = compile_game(game=sibling)
    require(not other_header["engine"]["compiled"] and other_header["targets"]["links"], other_header)
    summary.update(addedSource=added, removedSource=removed, header=public, siblingHeader=other_header)
    player = code_status()
    idle = compile_game()
    check_no_link(idle)
    require(not idle["resources"]["copied"] and not idle["resources"]["glyphRescans"], idle)
    summary["idle"] = idle
    if args.code_only:
        return summary
    _, original = frame("initial")
    previous = "assets/pilot.png"
    page = host.browser(binary) if platform == "web" else nullcontext()
    with page as client:
        if client:
            require(client.send({"op": "inspect"})["ok"], "Could not start browser")
        for label, current in [("rename", "assets/comet.png"), ("move", "assets/Flight/comet.png"),
                               ("parentCase", "assets/FLIGHT/comet.png"), ("fileCase", "assets/FLIGHT/COMET.png"),
                               ("delete", None)]:
            old = project / previous
            game_file = project / "game.json"
            scene_file = project / "scenes/main.json"
            if current:
                new = project / current
                if label == "parentCase":
                    old.parent.rename(project / "moving").rename(new.parent)
                else:
                    new.parent.mkdir(exist_ok=True)
                    old.rename(project / "moving.png").rename(new)
                for file in (game_file, scene_file):
                    body = file.read_bytes()
                    require(previous.encode() in body, file)
                    file.write_bytes(body.replace(previous.encode(), current.encode()))
            else:
                old.unlink()
                game = read_object(game_file)
                game["preload"].remove(previous)
                write_json(game_file, game)
                scene = read_object(scene_file)
                next(e for e in scene["entities"] if e["id"] == "pilot")["sprite"] = {"size": [56, 56]}
                write_json(scene_file, scene)
            work = compile_game()
            check_no_link(work)
            staged_names = validate_files()
            require(previous not in staged_names and (not current or current in staged_names), staged_names)
            require(not work["resources"]["fontBaked"], work)
            if client:
                result = client.page.evaluate("ifscape.refresh()")
                require(result["ok"] and result["final"]["frame"] == 0, result["errors"])
                for filename, wanted in [(previous, False), (current, True)]:
                    if filename:
                        found = client.page.evaluate("path=>Module.FS.analyzePath('/data/'+path).exists", filename)
                        require(found == wanted, (filename, found))
            state, picture = frame(label)
            fresh = ["--build-dir", root / "clean"]
            clean = compile_game("--clean", *fresh)
            require("engine" not in clean and clean["targets"]["compiled"] > 1, clean)
            reference, image = frame(label + "_clean", *fresh)
            comparison = differences(reference, state, 0, 5)
            color = pixels(image, picture, 0)
            require(comparison["ok"] and color["ok"], (comparison, color))
            require((sha256(original) == sha256(picture)) == bool(current), label)
            summary["changes"][label] = {"work": work, "cleanMs": clean["wallMs"], "simulation": comparison,
                                          "pixels": color, "clean": sha256(image), "incremental": sha256(picture)}
            previous = current
            print(platform, label, "clean and incremental match", flush=True)
        if client:
            # A valid new archive containing an invalid candidate must not replace the page's previous files.
            description = project / "scenes/main.json"
            original = description.read_bytes()
            description.write_text('{"entities":[{"id":"pilot"},{"id":"pilot"}]}', encoding="utf-8")
            check_no_link(compile_game())
            before = client.page.evaluate("ifscape.inspect().generation")
            result = client.page.evaluate("ifscape.refresh()")
            require(not result["ok"] and result["final"]["generation"] == before, result.get("errors"))
            restored = client.page.evaluate("Module.FS.readFile('/data/scenes/main.json',{encoding:'utf8'})")
            require(restored == original.decode(), "Browser file rollback failed")
            description.write_bytes(original)
            check_no_link(compile_game())
            require(client.page.evaluate("ifscape.refresh().then(r=>r.ok)"), "Retry after rollback")
            summary["rejectedReload"] = result["errors"]
    if platform == "web":
        sidecar = binary / "game.data"
        expected = sha256(sidecar)
        sidecar.write_bytes(b"broken")
        repair = compile_game()
        check_no_link(repair)
        require(repair["resources"]["dataPacked"] and sha256(sidecar) == expected, "Damaged archive survived")
        summary["dataRepair"] = repair
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--platform", nargs="+", choices=PLATFORMS, default=PLATFORMS)
    parser.add_argument(
        "--code-only", action="store_true", help="Check code edits and shared headers, skip clean asset comparisons"
    )
    args = parser.parse_args()
    output = args.reports / "build-cache.json"
    results = {"startedUtc": now(), "codeOnly": args.code_only, "platforms": {}}
    with tempfile.TemporaryDirectory(prefix="cache-", dir=scratch_dir()) as tmp:
        root = Path(tmp)
        engine, results["engine"] = save_inputs(None, root)
        for platform in args.platform:
            results["platforms"][platform] = run(args, root, engine, platform)
            write_json(output, results)
    results.update(ok=True, finishedUtc=now())
    write_json(output, results)


if __name__ == "__main__":
    main()
