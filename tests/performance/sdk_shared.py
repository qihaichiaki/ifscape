"""Exercise two Source copies with one Web SDK against a bundled control.

Run from the engine repository with the prerequisites for desktop packaging
and Web tests installed. The requested work directory must not exist. This
test never removes an installation or changes system environment variables.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from toolchain.paths import TOOLS
from toolchain.workspace import workspace
from toolchain.build.package import sha256
from toolchain.projects.project import Problem
from apps.hub.package import copy_tree
from scripts.evidence import require
from toolchain.build.toolchain import SDK, SDK_VERSION


def log(message):
    print(message, file=sys.stderr, flush=True)


def prepare(work, revision):
    """Provision only new copies. Never use old installs, junctions or a shared build."""
    work = workspace.guard(work)
    require(not work.is_relative_to(ROOT), "Choose a new directory outside this checkout.")
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"],
        cwd=ROOT, text=True).strip()
    require(re.fullmatch("[a-f0-9]{40}", revision), "Choose a local source commit.")
    config = workspace.guard(SDK / ".emscripten").read_text(encoding="utf-8")
    require("EM_CONFIG" in config and not re.search(r"[A-Za-z]:[\\/]", config),
            "A relocatable local SDK is required.")
    work.mkdir()
    archive = work / "source.zip"
    subprocess.run(["git", "archive", "--format=zip", "--output", str(archive), revision,
                    "--", ".gitattributes", "ifscape.py", "CMakeLists.txt", "engine",
                    "apps", "scripts", "toolchain", "third_party", "templates", "licenses", "tests/fixtures/probe.html"],
                   cwd=ROOT, check=True)
    log(f"Copying the relocatable SDK {SDK_VERSION} without the Emscripten cache")
    shared = work / "sdk"
    skip = {"python": {"Scripts", "site-packages"}, "upstream": {"cache"}}
    for name in ("LICENSE", ".emscripten", "upstream", "node", "python"):
        copy_tree(SDK / name, shared / name, skip.get(name, ()))
    for name in ("A", "B", "C"):
        prepare_source(work / name)
    return {"revision": revision, "sourceZipSha256": sha256(archive), "emsdk": SDK_VERSION}


def layout(base):
    if base.name == "C":
        bundled = base / ".local/tools" / SDK.name
        return bundled, bundled / "upstream/emscripten/cache"
    return base.parent / "sdk", base / "cache"


def prepare_source(base):
    log(f"Preparing Source {base.name} and private sysroot")
    with zipfile.ZipFile(base.parent / "source.zip") as z:
        z.extractall(base)
    for part in ("PIL", "greenlet", "playwright", "pyee", "typing_extensions.py"):
        copy_tree(TOOLS / "python" / part, base / ".local/tools/python" / part)
    sdk, cache = layout(base)
    if base.name == "C":
        copy_tree(base.parent / "sdk", sdk)
    original = workspace.guard(SDK / "upstream/emscripten/cache")
    for part in ("sysroot", "sysroot_install.stamp"):
        copy_tree(original / part, cache / part)
    (base / "tmp").mkdir()


def disable_bytecode(work):
    # The Windows SDK launchers pass -E, ignoring PYTHONDONTWRITEBYTECODE.
    # Change only the newly copied shared SDK, never Source or the bundled control.
    changed = {}
    for path in (work / "sdk/upstream/emscripten").glob("*.bat"):
        workspace.guard(path)
        require(path.stat().st_nlink == 1, "Refusing to edit a hard link")
        original = path.read_bytes()
        replacement = original.replace(b'"%EM_PY%" -E "', b'"%EM_PY%" -E -B "')
        if replacement != original:
            path.write_bytes(replacement)
            changed[path.name] = len(replacement) - len(original)
    require({"emcc.bat", "em++.bat", "emar.bat", "emranlib.bat"} <= changed.keys(),
            "Check the SDK version and its Python launcher arguments.")
    return {"changed": sorted(changed), "extraBytes": sum(changed.values())}


def snapshot(root, *, freeze=False, sizes_only=False):
    """Include names and content, plus metadata to catch identical rewrites."""
    manifest, metadata = {}, {}
    pending = [workspace.guard(root)]
    while pending:
        folder = pending.pop()
        metadata[folder.relative_to(root).as_posix()] = folder.stat().st_mtime_ns
        with os.scandir(folder) as entries:
            for entry in entries:
                path = Path(entry.path)
                # On Windows DirEntry.stat omits link counts and executable
                # mode bits for .bat/.exe. Use the same probe before and after.
                info = path.lstat()
                require(not workspace.redirected(info), f"Unexpected redirection: {entry.path}")
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                    continue
                require(stat.S_ISREG(info.st_mode), f"Unexpected file: {path}")
                if freeze:
                    require(info.st_nlink == 1, f"Refusing to mark a hard link read-only: {path}")
                    path.chmod(stat.S_IREAD)
                    info = path.lstat()
                name = path.relative_to(root).as_posix()
                manifest[name] = [info.st_size, None if sizes_only else sha256(path)]
                metadata[name] = [info.st_mtime_ns, info.st_mode]

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    size = {"files": len(manifest), "bytes": sum(length for length, _ in manifest.values())}
    if not sizes_only:
        size.update(treeSha256=digest(manifest), metadataSha256=digest(metadata))
    return size


def cli(base, jobs, *args):
    log(f"{base.name}: {' '.join(map(str, args))}")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("EM_", "EMSDK", "EMCC_", "IFSCAPE_", "PYTHON", "CMAKE_"))}
    temp = str(base / "tmp")
    sdk, cache = layout(base)
    if base.name != "C":
        env.update(IFSCAPE_EMSDK=str(sdk), EM_CACHE=str(cache), EM_PORTS=str(cache / "ports"))
    env.update(IFSCAPE_HOME=str(base),
               PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONNOUSERSITE="1",
               EMCC_CORES=str(jobs), BINARYEN_CORES=str(jobs), CMAKE_BUILD_PARALLEL_LEVEL=str(jobs),
               TEMP=temp, TMP=temp, TMPDIR=temp)
    result = subprocess.run([sys.executable, "ifscape.py", *map(str, args), "--json"], env=env, cwd=base,
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    require(result.returncode == 0, (result.stdout + result.stderr)[-5000:])
    value = json.loads(result.stdout)
    require(value.get("ok"), result.stdout[-5000:])
    return value


def build(base, jobs, phase):
    start = time.monotonic()
    out = base / "out"
    result = cli(base, jobs, "build", base / "game", "-p", "web", "--build-dir", out, "--jobs", jobs)
    work = result["work"]
    cache = (out / "CMakeCache.txt").read_text(encoding="utf-8").replace("\\", "/").casefold()
    sdk, em_cache = layout(base)
    require((sdk / "upstream/emscripten").as_posix().casefold() in cache,
            f"{base.name} selected the wrong toolchain")
    require((em_cache / "sanity.txt").is_file(), f"{base.name} did not use a private cache")
    row = {"install": base.name, "project": result["project"], "phase": phase,
           "ms": round(1000 * (time.monotonic() - start)), "compiled": work["targets"]["compiled"],
           "links": work["targets"]["links"], "dataPacked": work["resources"]["dataPacked"],
           "hashes": {f: sha256(out / "bin" / f) for f in ("game.wasm", "game.data", "game.js")}}
    log(f"{base.name}: {phase} {row['compiled']} objects, {row['ms']} ms")
    return row


def inspect(base, jobs, phase, expected_marker=None):
    script = "initial.json" if base.name == "A" else "lights.json"
    report = base / (phase + ".json")
    cli(base, jobs, "inspect", base / "game", "-p", "web", "--build-dir", base / "out",
        "--no-build", "--script", script, "--report", report)
    data = json.loads(report.read_bytes())
    state = data["final"]["state"]
    require(data["ok"] and state.get("sdkProbe") == expected_marker,
            f"Unexpected gameplay state: {state}")
    return {"install": base.name, "phase": phase, "browser": data["browser"]["version"],
            "script": script, "frame": data["final"]["frame"], "state": state}


def edit(file, old, new):
    text = file.read_text(encoding="utf-8")
    require(text.count(old) == 1, f"Unexpected test fixture in {file}")
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def measure(base):
    sdk, cache = layout(base)
    # For the bundled control cache is already part of the private SDK.
    private = sdk if base.name == "C" else cache
    return {"privateSdk": snapshot(private, sizes_only=True), "cache": snapshot(cache),
            "build": snapshot(base / "out", sizes_only=True)}


def exercise(work, jobs, report):
    a, b, c = (work / name for name in "ABC")
    caches = {base: layout(base)[1] for base in (a, b, c)}
    initial = {p.name: snapshot(cache) for p, cache in caches.items()}
    report["cacheBefore"] = initial
    require(len({s["treeSha256"] for s in initial.values()}) == 1, "Mismatched sysroot copies")
    for base in (a, b, c):
        cli(base, jobs, "new", base / "game", "--template", "basic2d" if base == a else "3d",
            "--id", "sdk_a" if base == a else "sdk_b")

    def compile_game(base, phase):
        result = build(base, jobs, phase)
        report["builds"].append(result)
        return result

    cold = {}
    for base in (a, b, c):
        row = compile_game(base, "cold")
        require(row["compiled"] and row["links"], f"Missing cold build in {base}")
        cold[base] = row["hashes"]
        report["replays"].append(inspect(base, jobs, "cold"))
        if base == a:
            require(snapshot(caches[b]) == initial["B"], "A changed B's private cache")
            cache_a = snapshot(caches[a])
        if base == b:
            require(snapshot(caches[a]) == cache_a, "B changed A's private cache")
            require(snapshot(caches[c]) == initial["C"], "Shared builds changed the bundled cache")
            cache_b = snapshot(caches[b])
    require(snapshot(caches[b]) == cache_b, "Control changed B's private cache")
    report["independentCaches"] = True
    for base in (a, b, c):
        row = compile_game(base, "unchanged")
        require(not row["compiled"] and not row["links"] and not row["dataPacked"] and row["hashes"] == cold[base],
                f"Unexpected rebuild of unchanged project in {base}")

    edit(a / "game/assets/scripts/main.lua", 'phase = "ready"', 'phase = "ready", sdkProbe = 1')
    row = compile_game(a, "lua")
    require(not row["compiled"] and not row["links"] and row["dataPacked"]
            and cold[a]["game.data"] != row["hashes"]["game.data"]
            and cold[a]["game.wasm"] == row["hashes"]["game.wasm"], "Expected data-only Lua update")
    report["replays"].append(inspect(a, jobs, "lua", 1))
    report["sizes"] = {"A": measure(a)}

    # This test created an entirely new work directory. Reject redirects
    # anywhere under A before renaming that one disposable copy in place.
    parked = work / "retired-A"
    snapshot(a, sizes_only=True)
    require(a.resolve(strict=True) == work / "A" and not workspace.guard(parked).exists(),
            "Retirement path changed")
    a.rename(parked)
    require(not a.exists() and parked.is_dir(), "A is still accessible at its old path")
    report["retiredA"] = True
    for base in (b, c):
        edit(base / "game/src/game.cpp", '{"solved", false}', '{"solved", false}, {"sdkProbe", 2}')
        row = compile_game(base, "cpp")
        require(row["compiled"] == 1 and row["links"] and not row["dataPacked"]
                and cold[base]["game.wasm"] != row["hashes"]["game.wasm"], "Expected one C++ recompile")
        report["replays"].append(inspect(base, jobs, "cpp", 2))
        report["sizes"][base.name] = measure(base)
    report["simulation"] = {phase: cli(b, jobs, "compare", b / (phase + ".json"), c / (phase + ".json"),
                                       "--simulation") for phase in ("cold", "cpp")}
    sizes = report["sizes"]
    report["privateSdkDeltaBytes"] = sizes["C"]["privateSdk"]["bytes"] - sizes["B"]["privateSdk"]["bytes"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="new, short scratch path outside the repository")
    parser.add_argument("--revision", default="HEAD", help="local source commit")
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--stock-launchers", action="store_true", help="reproduce writes with unmodified SDK scripts")
    parser.add_argument("--report", type=Path, help="new JSON file outside the scratch directory")
    args = parser.parse_args()
    start = time.monotonic()
    report = {"ok": False, "jobs": args.jobs, "builds": [], "replays": []}
    target = None
    try:
        require(os.name == "nt", "This experiment targets the Windows Web SDK.")
        work = workspace.guard(args.work)
        if args.report is not None:
            path = workspace.guard(args.report)
            require(not path.is_relative_to(work) and path.parent.is_dir() and not path.exists(),
                    "Choose a new report file in an existing directory outside the disposable work area.")
            target = path
        report.update(prepare(work, args.revision))
        report["launchers"] = {} if args.stock_launchers else disable_bytecode(work)
        log("Freezing and fingerprinting the shared SDK")
        report["sharedBefore"] = snapshot(work / "sdk", freeze=True)
        try:
            exercise(work, args.jobs, report)
        finally:
            log("Checking shared SDK contents and timestamps")
            report["sharedAfter"] = snapshot(work / "sdk")
            report["sharedUnchanged"] = report["sharedAfter"] == report["sharedBefore"]
        require(report["sharedUnchanged"], "Shared SDK was modified")
        report["ok"] = True
    except (OSError, ValueError, Problem, KeyError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        report["error"] = str(exc)
    report["elapsedMs"] = round(1000 * (time.monotonic() - start))
    if target:
        with target.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2, ensure_ascii=False)
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
