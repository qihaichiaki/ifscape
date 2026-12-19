"""Time isolated, repeatable edit/build/render cycles on Windows for both targets."""
from __future__ import annotations

import argparse
import ctypes as ct
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from apps.hub.package import copy_tree
from tests.performance.sources import archive_inputs, select_inputs
from tests.support.host import ROOT, require, released
from toolchain.paths import TOOLS
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.build.toolchain import SDK, environment

PHASES = ("clean", "unchanged", "game", "public", "json", "asset")


class JobMemory(ct.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit Windows
    _fields_ = [("basic", ct.c_uint64 * 8), ("io", ct.c_uint64 * 6),
                ("processLimit", ct.c_size_t), ("jobLimit", ct.c_size_t),
                ("peakProcess", ct.c_size_t), ("peakJob", ct.c_size_t)]


def measured(command, engine, env):
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ct.c_void_p
    job = ct.c_void_p(kernel.CreateJobObjectW(None, None))
    if not job:
        raise ct.WinError(ct.get_last_error())
    try:
        start = time.perf_counter()
        with subprocess.Popen(command, cwd=engine, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
            if not kernel.AssignProcessToJobObject(job, ct.c_void_p(int(p._handle))):
                error = ct.WinError(ct.get_last_error())
                p.terminate()
                raise error
            try:
                result = p.communicate(timeout=1800)[0]
            except subprocess.TimeoutExpired:
                kernel.TerminateJobObject(job, 1)
                raise
            stop = time.perf_counter()
            require(p.returncode == 0, result.decode("utf-8", "replace")[-4000:])
        info = JobMemory()
        if not kernel.QueryInformationJobObject(job, 9, ct.byref(info), ct.sizeof(info), None):
            raise ct.WinError(ct.get_last_error())
        require(info.peakJob > 0, "No job memory measurements")
        return round((stop-start)*1000, 2), info.peakJob, json.loads(result)
    finally:
        kernel.CloseHandle(job)


def digest(folder):
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(path.relative_to(folder).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def save_inputs(ref, root):
    source = root / "inputs"
    ref, paths = select_inputs(ROOT, ref)
    if ref is not None:
        zip_path = root / "engine.zip"
        archive_inputs(ROOT, ref, paths, zip_path)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(source)
    else:
        for name in paths:
            copy_tree(ROOT / name, source / name, skip={".local", ".tools", ".deps"})
    return source, {"ref": ref or "workspace", "treeSha256": digest(source)}


def generate(source, root, count):
    game = root / "sample"
    shutil.copytree(source / "templates/2d", game)
    # Each additional translation unit has independent code and a shared project header.
    # The entry point consumes a changed value, so a skipped link cannot pass.
    extra = count - 1
    if extra:
        (game / "src/local.h").write_text("#pragma once\ninline constexpr int base = 0;\n", encoding="utf-8")
        for i in range(extra):
            text = f'#include "local.h"\nint part_{i}() {{ return base + {i}; }}\n'
            (game / f"src/unit_{i:04d}.cpp").write_text(text, encoding="utf-8")
        for i in range(count * 4):
            payload = hashlib.sha256(f"asset{i}".encode()).digest() * 32
            path = game / f"assets/set_{i//100}/file_{i:04d}.bin"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(payload)
    cpp = game / "src/game.cpp"
    original = cpp.read_text(encoding="utf-8")
    extra_value = "::part_0()" if extra else "0"
    marker = 'ctx.state["score"] = 0;'
    require(original.count(marker) == 1, "2d template has changed")
    preamble = "int part_0();\n" if extra else ""
    probes = (
        f"{marker}\n"
        f'        ctx.state["gameProbe"] = 0 + {extra_value};\n'
        '        ctx.state["headerProbe"] = ::ifscape_iteration::headerProbe;'
    )
    cpp.write_text(preamble + original.replace(marker, probes), encoding="utf-8")
    public = source / "engine/include/ifscape/ifscape.hpp"
    with public.open("a", encoding="utf-8") as stream:
        stream.write("\nnamespace ifscape_iteration { inline constexpr int headerProbe = 0; }\n")
    return game, cpp, public


def outputs(folder):
    path = folder / ".ninja_log"
    require(path.is_file(), f"Missing build log: {path}")
    result = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("# ninja log "):
            continue
        fields = line.split("\t")
        require(
            len(fields) == 5 and all(fields) and fields[2].isdigit(),
            f"Incomplete build record: {path}:{number}",
        )
        result[fields[3]] = fields[2]
    require(any(name.endswith((".obj", ".o")) for name in result), f"No object records in {path}")
    return result


def build_outputs(build, daily):
    log = outputs(build)
    if daily:
        # Both layouts place .engine beside the game's workspace under the actual build root.
        shared = outputs(build.parents[1] / ".engine" / build.name)
        log.update({"sdk/" + name: stamp for name, stamp in shared.items()})
    return log


def cycle(engine, target, count, args, trial):
    from PIL import Image
    root = engine.parent
    game, cpp, public = generate(engine, root, count)
    build = root / "b"
    report, frame = root / "frame.json", root / "frame.png"
    env = dict(os.environ, IFSCAPE_HOME=str(engine), IFSCAPE_EMSDK=os.environ.get("IFSCAPE_EMSDK", str(SDK)),
               PYTHONPATH=str(TOOLS / "python"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               TMPDIR=str(root), TEMP=str(root), TMP=str(root))
    cli = [sys.executable, "-B", "ifscape.py"]
    common = [game, "-p", target, "--json"]
    if not args.daily:
        common.extend(["--build-dir", build])
    script = root / "move.json"
    write_json(script, {"seed": 7, "steps": [{"op": "key", "key": "RIGHT", "down": True},
                                            {"op": "advance", "frames": 10}]})
    expected = [0, 0, 360]
    last_pixels = None
    previous = {}
    job = {"inputSha256": digest(game), "sources": count, "assetFiles": 2 + (count*4 if count > 1 else 0),
           "projectBytes": sum(p.stat().st_size for p in game.rglob("*") if p.is_file()), "cases": {}}
    for phase in PHASES:
        if phase == "game":
            expected[0] = 1
            if count > 1:
                unit = game / "src/unit_0000.cpp"
                unit.write_bytes(unit.read_bytes().replace(b"base + 0", b"base + 1"))
            else:
                cpp.write_bytes(cpp.read_bytes().replace(b'gameProbe"] = 0', b'gameProbe"] = 1'))
        elif phase == "public":
            expected[1] = 1
            public.write_bytes(public.read_bytes().replace(b"int headerProbe = 0", b"int headerProbe = 1"))
        elif phase == "json":
            expected[2] = 420
            obj = read_object(game / "game.json")
            obj["config"]["speed"] = expected[2]
            write_json(game / "game.json", obj)
        elif phase == "asset":
            Image.new("RGB", (32, 32), (32, 94, 86)).save(game / "assets/night.png")
        start = time.perf_counter()
        ms, peak, result = measured([*cli, "build", *common, "--jobs", str(args.jobs)], engine, env)
        show_ms, show_peak, _ = measured([*cli, "screenshot", *common, "--no-build", "--script", script,
                                          "--report", report, "--out", frame], engine, env)
        total = round((time.perf_counter()-start)*1000, 2)
        data = read_object(report)
        released(data["released"])
        state = data["final"]
        require(job.setdefault("playerVersion", state["version"]) == state["version"], "Player changed version")
        actual = [state["state"]["gameProbe"], state["state"]["headerProbe"], state["config"]["speed"]]
        require(state["frame"] == 10 and expected == actual, [expected, actual])
        require(abs(state["entities"]["pilot"]["position"][0] - 280 - expected[2]/6) < .01, state)
        with Image.open(frame) as img:
            pixels = hashlib.sha256(img.convert("RGB").tobytes()).hexdigest()
        if last_pixels:
            require((last_pixels != pixels) == (phase in ("asset", "json")), f"Unexpected picture for {phase}")
        last_pixels = pixels
        log = build_outputs(Path(result["buildDir"]), args.daily)
        changes = [name for name, stamp in log.items() if previous.get(name) != stamp]
        previous = log
        job["cases"][phase] = {
            "buildMs": ms, "peakCommitBytes": peak, "untilRenderedMs": total, "renderCommandMs": show_ms,
            "renderPeakCommitBytes": show_peak, "rgbSha256": pixels, "observed": actual,
            "objects": sum(k.endswith((".o", ".obj")) for k in changes),
            "playerLinked": any(k.endswith(("starter2d.exe", "game.js")) for k in changes),
            "buildDetails": result.get("work", {}), "browser": data.get("browser", {}).get("version"),
        }
        print(f"{target:7} {count:4d} #{trial} {phase:9} {ms:9.2f} ms / {total:9.2f} ms / {peak/2**20:7.1f} MiB",
              flush=True)
    return job


def describe():
    info = {"os": platform.platform(), "python": sys.version.split()[0], "cpu": platform.processor(),
            "logicalCpus": os.cpu_count(), "architecture": platform.machine()}
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        info["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    kib = ct.c_ulonglong()
    if ct.windll.kernel32.GetPhysicallyInstalledSystemMemory(ct.byref(kib)):
        info["installedBytes"] = kib.value * 1024
    win, _ = environment("windows")
    web, _ = environment("web")
    for tool, command, env in [
        ("cl", ["cl"], win), ("cmake", ["cmake", "--version"], win), ("ninja", ["ninja", "--version"], win),
        ("emcc", [sys.executable, str(Path(web["EMSDK"]) / "upstream/emscripten/emcc.py"), "--version"], web)
    ]:
        command[0] = shutil.which(command[0], path=env["PATH"]) or command[0]
        result = subprocess.run(command, env=env, capture_output=True)
        info[tool] = (result.stderr if tool == "cl" else result.stdout).decode(
            "mbcs" if tool == "cl" else "utf-8", "replace").splitlines()[0]
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", help="Git version to measure. Default: isolated snapshot of the current workspace")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform", nargs="+", choices=["windows", "web"], default=["windows", "web"])
    parser.add_argument("--sizes", type=int, nargs="+", default=[1])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--daily", action="store_true", help="Use ordinary shared builds inside the temporary checkout")
    args = parser.parse_args()
    require(sys.platform == "win32" and ct.sizeof(ct.c_void_p) == 8, "Requires a 64-bit Windows host")
    require(min(args.sizes + [args.runs, args.jobs]) > 0, "Counts must be positive")
    require(not args.out.exists(), "Choose a new --out")
    summary = {"startedUtc": datetime.now(timezone.utc).isoformat(), "machine": describe(), "jobs": args.jobs,
               "runs": args.runs, "mode": "daily" if args.daily else "isolated",
               "memory": "Windows job peak committed bytes, entire CLI process tree",
               "cache": "new source and build per trial; installed SDK, OS file cache warm; Release",
               "untilRendered": "from completed edit to verified screenshot command exit in a new player",
               "results": {}}
    with tempfile.TemporaryDirectory(prefix="it-", dir=scratch_dir()) as temp:
        path = Path(temp)
        source, summary["engine"] = save_inputs(args.ref, path)
        for size in args.sizes:
            for target in args.platform:
                result = summary["results"][f"{target}-{size}"] = {"samples": []}
                for trial in range(1, args.runs+1):
                    with tempfile.TemporaryDirectory(prefix="t", dir=path) as trial_dir:
                        engine = Path(trial_dir) / "e"
                        shutil.copytree(source, engine)
                        result["samples"].append(cycle(engine, target, size, args, trial))
                    write_json(args.out, summary)
                result["medians"] = {phase: {key: median(s["cases"][phase][key] for s in result["samples"])
                                             for key in ("buildMs", "peakCommitBytes", "untilRenderedMs", "objects")}
                                     for phase in PHASES}
                write_json(args.out, summary)
    summary.update(finishedUtc=datetime.now(timezone.utc).isoformat(), ok=True)
    write_json(args.out, summary)


if __name__ == "__main__":
    main()
