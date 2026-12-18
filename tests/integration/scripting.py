"""Exercise Lua hooks in the running Windows and Web players. No changes to the original games."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.regression.data_reload import mean_rgb, patch, simulation
from tests.support.package_support import PLATFORMS, VERSION, now
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.inspection.compare import differences

ENTRY = "assets/scripts/main.lua"
RULES = "assets/scripts/rules.lua"
TEMPLATE = ROOT / "templates/lua"
KEYS = [{"op": "key", "key": key, "down": True} for key in ("RIGHT", "SPACE")]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def step(n):
    return {"op": "step", "frames": n}


def send(player, *actions):
    result = player.send(*actions)
    require(result["ok"], result["errors"])
    return result["final"]


def snapshot(player, out, name):
    png = host.capture(player, name)
    (out / (name + ".png")).write_bytes(png)
    return png


def check_vm(state, count=None):
    live = state["resources"]["lua"]
    require(live["count"] == 1 and 0 < live["bytes"] < 17 * 2**20, live)
    if count is not None:
        require(len(state["script"]["files"]) == count, "Unexpected script dependencies")
    return live["bytes"]


def reload(player, changes):
    begin = time.perf_counter()
    reply = patch(player, changes)
    elapsed = (time.perf_counter() - begin) * 1000
    require(reply["ok"] and reply["reload"]["accepted"] and reply["reload"]["reusedGraphics"], reply["errors"])
    state = reply["final"]
    require(state["frame"] == 0 and state["paused"] and state["seed"] == 7, "Unexpected restart")
    return state, {"engineMs": reply["reload"]["elapsedMs"], "roundTripMs": elapsed, "luaBytes": check_vm(state)}


def benchmark(player, runs, frames):
    # Keep the same active branch, entity accesses, three gate tests and zero movement.
    result = player.send({"op": "reset"}, *KEYS, step(48))
    require(result["ok"] and result["final"]["state"]["score"] == 2, "Incorrect reference branch")
    at_gate = result["final"]
    samples = []
    for _ in range(runs):
        reply = player.send({"op": "reset"}, {"op": "set", "path": "/config/stride", "value": 0}, *KEYS,
                            {"op": "pause", "value": False},
                            {"op": "benchmark", "frames": frames, "warmup": 120, "render": False},
                            {"op": "pause", "value": True})
        require(reply["ok"], reply["errors"])
        samples.append(reply["benchmark"])
        final = reply["final"]
        require(final["frame"] == frames + 120 and final["state"]["phase"] == "running"
                and final["entities"]["pulse"]["position"][0] == 128, "Benchmark drift")
    return {"medianMeanUs": 1000 * median(s["meanMs"] for s in samples), "samples": samples}, {
        k: {key: state[key] for key in ("frame", "state", "entities", "input", "seed")}
        for k, state in (("gate", at_gate), ("warm", final))}


def groups(samples):
    return {"samples": samples, "median": {k: median(s[k] for s in samples) for k in samples[0]}}


def many_modules(player, n, runs):
    # Populate the initial version, then edit only one leaf for every timed reload.
    parts = {f"assets/scripts/unit{i}.lua": b"return 0\n" for i in range(n)}
    code = "\n".join(f"sum = sum + require('unit{i}')" for i in range(n))
    entry = ("local sum = 0\n" + code + "\nreturn {start=function(ctx) ctx.state.sum=sum end,"
             " update=function() end}\n").encode()
    if isinstance(player, host.Web):
        player.page.evaluate("""files => {
            for (const f of files) Module.FS.writeFile('/data/'+f,'return 0\\n');
        }""", list(parts))
    else:
        for name, data in parts.items():
            (player.exe.parent / "data" / name).write_bytes(data)
    state, setup = reload(player, {ENTRY: entry})
    check_vm(state, n + 1)
    require(state["state"]["sum"] == 0, "Initial sum")
    changed = f"assets/scripts/unit{n-1}.lua"
    samples = []
    for i in range(1, runs+1):
        src = f"return {i}\n".encode()
        state, timing = reload(player, {changed: src})
        check_vm(state, n + 1)
        require(state["state"]["sum"] == i and state["script"]["files"][changed] == digest(src), "Stale leaf")
        samples.append(timing)
    return {"setup": setup, **groups(samples)}


def exercise(player, out, runs, cycles):
    out.mkdir(exist_ok=True, parents=True)
    initial = send(player, {"op": "pause", "value": True})
    require(initial["version"] == VERSION and initial["frame"] == 0, "Wrong player")
    original = {file: (TEMPLATE/file).read_bytes() for file in (ENTRY, RULES)}
    require(initial["script"]["files"] == {k: digest(v) for k, v in original.items()}, initial.get("script"))
    check_vm(initial, 2)
    at47 = send(player, *KEYS, step(47))
    require(at47["state"]["score"] == 0 and at47["frame"] == 47, "Reached gate too soon")
    frame47 = snapshot(player, out, "approach")
    # Invalid candidates must leave the prior VM, scene, input, graphic resources and saves usable.
    failure = {}
    errors = {
        "syntax": (RULES, b"local ok = true\nreturn )"),
        "initialization": (ENTRY, b"return {update=function() end, start=function(ctx)\n"
                                   b" ctx.save('trial', 1); ctx.state.score=77; error('bad start') end}"),
        "cycle": (RULES, b"return require('rules')"),
        "missing": (RULES, b"return require('no_such_module')"),
        "access": (RULES, b"return require('../outside')"),
        "quota": (ENTRY, b"return {update=function() end, start=function() while true do end end}"),
        "memory": (ENTRY, b"return {update=function() end, start=function() local x = string.rep('x', 24000000) end}"),
        "stateCycle": (ENTRY, b"return {update=function() end, start=function(c) c.state.self=c.state end}"),
        "draw": (ENTRY, b"return {update=function() end, draw=function(c) c.set('pulse',{visible=false}) end}"),
    }
    for label, (name, source) in errors.items():
        reply = patch(player, {name: source})
        require(not reply["ok"] and not reply["reload"]["accepted"] and reply["errors"], label)
        reason = "\n".join(reply["errors"])
        if label in ("syntax", "initialization"):
            require(re.search(re.escape(name)+r":2:", reason), reason)
        retained = reply["final"]
        require(simulation(at47) == simulation(retained) and at47["generation"] == retained["generation"], label)
        check_vm(retained, 2)
        require(mean_rgb(frame47, host.capture(player, "retained_" + label)) == 0, label + " changed the frame")
        failure[label] = [host.report_error(player, error) for error in reply["errors"]]
    at48 = send(player, step(1))
    require(at48["frame"] == 48 and at48["state"]["score"] == 2, "Previous rules did not continue")
    before = snapshot(player, out, "before")
    changed = original[RULES].replace(b"then return 2", b"then return 3")
    require(original[RULES] != changed, "Template branch not found")
    trial = original[ENTRY].replace(b"local function start(ctx)",
                                    b"local function start(ctx)\n    assert(ctx.load('trial',0)==0)")
    reload(player, {ENTRY: trial, RULES: changed})
    edited, setup = reload(player, {ENTRY: original[ENTRY]})
    require(edited["script"]["files"][RULES] == digest(changed), "Edited script not loaded")
    revised47 = send(player, *KEYS, step(47))
    left, right = simulation(at47), simulation(revised47)
    left.pop("script")
    right.pop("script")
    require(left == right, differences(left, right, 0, 5))
    require(mean_rgb(frame47, host.capture(player, "unchanged47")) == 0, "Changed pixels before the branch")
    revised48 = send(player, step(1))
    require(revised48["frame"] == 48 and revised48["state"]["score"] == 3, "New behavior not observed")
    after = snapshot(player, out, "after")
    delta = mean_rgb(before, after)
    require(delta > .001, "Branch was not visible")
    # The uncharged path is unaffected. Config read on each step and config copied in start differ.
    uncharged = send(player, {"op": "reset"}, KEYS[0], step(48))
    require(uncharged["state"]["score"] == 1, "Uncharged branch changed")
    immediate = send(player, {"op": "reset"}, {"op": "set", "path": "/config/stride", "value": 12},
                     {"op": "set", "path": "/config/target", "value": 7}, KEYS[0], step(1))
    require(immediate["entities"]["pulse"]["position"][0] == 140 and immediate["state"]["target"] == 5,
            "Unexpected config semantics")
    # Measure real edit-to-frame time with one live player, without a compiler or a process restart.
    samples = []
    for i in range(runs):
        begin = time.perf_counter()
        switch = i % 2 == 1
        state, sample = reload(player, {RULES: changed if switch else original[RULES]})
        check_vm(state, 2)
        frame = send(player, *KEYS, step(48))
        image = host.capture(player, f"sample{i}")
        sample["editToPngMs"] = (time.perf_counter()-begin)*1000
        require(frame["state"]["score"] == (3 if switch else 2) and
                mean_rgb(after if switch else before, image) == 0, "Hot behavior drift")
        samples.append(sample)
    stress = []
    for i in range(cycles):
        state, sample = reload(player, {RULES: changed if i%2 else original[RULES]})
        stress.append(check_vm(state, 2))
    require(max(stress)-min(stress) < 32768, "VM memory drift")
    dependencies = {}
    for n in (10, 100, 1000):
        dependencies[str(n)] = many_modules(player, n, runs)
        print(n, "script modules", dependencies[str(n)]["median"], flush=True)
    broken = b"return {update=function() error('late fault') end}"
    reload(player, {ENTRY: broken})
    result = player.send(step(1))
    state = result["final"]
    require(not result["ok"] and "late fault" in state["script"]["fault"] and state["paused"],
            "An update fault must stop simulation and leave the player controllable")
    again = player.send(step(1))
    require(not again["ok"] and again["final"]["frame"] == state["frame"], "Faulting VM ticked again")
    failure["update"] = [host.report_error(player, error) for error in result["errors"]]
    if isinstance(player, host.Web):
        # A failed presentation after a successful transaction must not roll
        # back just the virtual files and leave a different VM in memory.
        draw = (b"local n=0; return {update=function() end, draw=function() n=n+1 "
                b"if n==2 then error('second draw') end end}")
        result = patch(player, {ENTRY: draw})
        require(not result["ok"] and result["reload"]["accepted"] and
                "second draw" in result["final"]["script"]["fault"], "Lost transaction after draw error")
        mounted = player.page.evaluate("path => Module.FS.readFile(path,{encoding:'utf8'})", "/data/"+ENTRY)
        require(mounted.encode() == draw and result["final"]["script"]["files"][ENTRY] == digest(draw),
                "Committed script does not match mounted file")
        failure["postCommitDraw"] = [host.report_error(player, error) for error in result["errors"]]
    restored, _ = reload(player, original)
    check_vm(restored, 2)
    # Prior error diagnostics are intentionally retained after successful repair.
    require("late fault" in "\n".join(restored["errors"]), "Lost error details after recovery")
    require(simulation(initial) == simulation(dict(restored, errors=initial["errors"])),
            "Restoring original scripts failed")
    return ({"failures": failure, "elapsed": groups(samples), "dependencies": dependencies,
             "stress": {"cycles": cycles, "minBytes": min(stress), "maxBytes": max(stress)},
             "frames": {"lastEqual": 47, "firstDifferent": 48, "oldPoints": 2, "newPoints": 3, "normalPoints": 1,
                        "meanRgb": delta}, "branchDigest": digest(changed), "source": initial["script"],
             "png": {k+".png": digest(v) for k, v in {"approach":frame47, "before":before, "after":after}.items()}},
            {k: simulation(v) for k, v in (("before", at48), ("after", revised48), ("approach", at47),
                                          ("uncharged", uncharged), ("immediate", immediate))})


def compile_pair(work, jobs, platform):
    def command(*args):
        p = subprocess.run([sys.executable, "-B", str(ROOT / "ifscape.py"), *map(str, args), "--json"],
                           cwd=ROOT, timeout=1200, capture_output=True, encoding="utf-8")
        require(p.returncode == 0, (p.stdout[-3200:], p.stderr[-800:]))
        return json.loads(p.stdout)

    src = work / "projects" / platform
    cpp = src.with_name(platform+"-cpp")
    def inventory(folder):
        return {p.relative_to(folder): digest(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}
    # Retry interrupted builds without silently overwriting an edited project.
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="pulse-reference-") as tmp:
        fresh = Path(tmp) / "pulse"
        command("new", fresh, "--id", "pulse", "--template", "lua", "--title", "节拍接力")
        for project in (src, cpp):
            if project == cpp:
                game = read_object(fresh / "game.json")
                game.pop("script")
                write_json(fresh / "game.json", game)
                (fresh / "src").mkdir()
                shutil.copyfile(ROOT / "tests/fixtures/pulse_reference.cpp", fresh / "src/game.cpp")
            if project.exists():
                require(inventory(fresh) == inventory(project), f"Test fixture has changed: {project}")
            else:
                shutil.copytree(fresh, project)
    for name, project in (("lua", src), ("cpp", cpp)):
        command("validate", project)
        args = [project, "-p", platform, "--build-dir", work / name / platform]
        command("build", *args, "--jobs", jobs)
        command("test", *args, "--no-build", "--report", work / f"{platform}-{name}.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True, help="New dedicated directory for projects and builds")
    parser.add_argument("--no-build", action="store_true", help="Reuse the pulse pair from a previous run")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--cycles", type=int, default=50)
    parser.add_argument("--frames", type=int, default=3000)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    require(min(args.runs, args.cycles, args.frames, args.jobs)>0, "Expected positive parameters")
    work = args.work.resolve()
    report = {"version": VERSION, "startedUtc": now(), "runs": args.runs, "platforms": {}}
    comparable = {}
    for platform in PLATFORMS:
        if not args.no_build:
            compile_pair(work, args.jobs, platform)
        with tempfile.TemporaryDirectory(prefix="scripts-", dir=scratch_dir()) as tmp:
            platform_result = {}
            controls = {}
            for name in ("cpp", "lua"):
                binary = Path(tmp) / name
                shutil.copytree(work / name / platform / "bin", binary)
                def inventory():
                    return {p.name: (digest(p.read_bytes()), p.stat().st_mtime_ns) for p in binary.iterdir()
                            if p.suffix in (".exe", ".js", ".wasm")}
                code = inventory()
                require(bool(code), "Missing program files")
                with (host.native(binary/"pulse.exe") if platform == "windows" else host.browser(binary)) as player:
                    if name == "lua":
                        platform_result, comparable[platform] = exercise(
                            player, args.reports / platform, args.runs, args.cycles)
                        platform_result["reference"] = reference
                    send(player, {"op": "pause", "value": True})
                    measurement, controls[name] = benchmark(player, args.runs, args.frames)
                require(code == inventory(), "Reload changed the executable")
                measurement["codeSha256"] = {k: v[0] for k, v in code.items()}
                measurement["released"] = player.released
                if name == "cpp":
                    reference = measurement
                else:
                    require(player.released["luaBytes"] == player.released["luaVMs"] == 0, "Lua VM leaked")
                    platform_result["script"] = measurement
                    platform_result["extraUs"] = measurement["medianMeanUs"]-reference["medianMeanUs"]
            require(controls["cpp"] == controls["lua"], "Reference step differs")
            report["platforms"][platform] = platform_result
            write_json(args.reports / "alpha.json", report)
    report["parity"] = differences(comparable["windows"], comparable["web"], 0, 8)
    require(report["parity"]["ok"], report["parity"])
    report.update(ok=True, finishedUtc=now())
    write_json(args.reports / "alpha.json", report)
    print("All script reload, rollback, simulation and lifecycle checks passed.")


if __name__ == "__main__":
    main()
