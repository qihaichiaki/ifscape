"""Exercise build receipts and recovery with disposable native and Web players.

Run from the engine checkout with --work DIR --reports DIR [--jobs N]. Each
run owns a new subdirectory of --work. The caller retains it for diagnosis.
"""
from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli as source_cli
from tests.support.host import ROOT, released, require
from tests.support.package_support import PLATFORMS, now
from toolchain.inspection import feedback
from toolchain.build import identity
from toolchain.inspection.compare import pixels
from toolchain.build.package import sha256
from toolchain.projects.project import Project, VERSION, read_object, write_json


def marker(project, platform, versions, frame, png, target):
    """Use the ordinary player's real state and image for a synthetic feedback fixture."""
    game = project.game
    size = [game["width"], game["height"]]
    ticks = frame["frame"]
    steps = [{"op": "advance", "frames": ticks}]
    require(ticks == 3 and frame["generation"] == 1 and frame["state"]["score"] == 0, frame["state"])
    require(frame["version"] == VERSION and frame["performance"]["viewport"] == size, "Wrong player or viewport")
    anchor = {k: frame[k] for k in ("frame", "generation", "scene", "seed", "camera2d", "camera3d")}
    anchor.update(ticks=ticks, design=size, viewport=size, fit=[0, 0, *size])
    write_json(target, {
        "schema": feedback.SCHEMA, "id": "fb-" + os.urandom(12).hex(), "project": project.id,
        "platform": platform, "createdUtc": now(), "versions": versions, "note": "构建身份自动测试",
        "snapshot": {k: v for k, v in frame.items() if k not in feedback.OMIT},
        "anchor": anchor, "selection": None, "marks": [], "recent": steps, "requiresHistory": False,
        "recording": {"scene": game["scene"], "seed": game["seed"], "recordedWith": VERSION,
                      "recordedTicks": ticks, "steps": steps},
        "history": [{"generation": 1, "ticks": 0, "stamp": identity.fingerprint(versions)}],
        "screenshot": feedback.PNG + base64.b64encode(png.read_bytes()).decode("ascii"),
    })


def exercise(root, platform, jobs, result):
    root.mkdir()
    game = root / "game"
    shutil.copytree(ROOT / "templates/2d", game)
    project = Project.load(str(game))
    source = game / "src/game.cpp"
    normal, dev = root / "ordinary", root / "dev"
    binary = project.id + ".exe" if platform == "windows" else "game.wasm"
    program = normal / "bin" / binary
    receipt = normal / ".ifscape-identity.json"
    ledger = normal / ".ifscape-inputs.json"
    store = root / "feedback-store"
    env = dict(os.environ, TEMP=str(root), TMP=str(root), TMPDIR=str(root),
               PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    builds = result["builds"] = {}
    refused = result["refused"] = {}

    def cli(*args, directory=normal, reject=None):
        reply = source_cli(
            *args, "--project", game, "-p", platform, "--build-dir", directory, env=env, expected=1 if reject else 0
        )
        if reject:
            label, code = reject
            require(reply["error"]["code"] == code, (label, args, reply))
            if args[0] == "feedback":
                require(reply["error"]["reproduced"] is False, reply)
            refused[label] = code
        return reply

    def build(label, versions, directory=normal, clean=False):
        development = directory == dev
        extra = (["--clean"] if clean else []) + (["--dev"] if development else [])
        reply = cli("build", "--jobs", jobs, *extra, directory=directory)
        work = reply["work"]
        target = work["targets"]
        require(reply["dev"] is development and Path(reply["bin"]) == directory / "bin", reply)
        require("engine" not in work, "Expected a self-contained build")
        record = read_object(directory / ".ifscape-identity.json")
        require(record["versions"] == versions == identity.identify(project), "Source and receipt differ")
        require(record["program"] == identity.player_hashes(project, directory, platform), "Wrong program receipt")
        require(not (directory / ".ifscape-incomplete").exists(), "Unfinished build")
        data = directory / ("bin" if platform == "windows" else "staging") / "data"
        manifest = data / "engine/playtest.json"
        if development:
            require(read_object(manifest) == versions, "Development manifest does not match its source")
        else:
            require(not manifest.exists(), "Development manifest in ordinary player")
            identity.verify_build(project, directory, platform, versions)
        inputs = read_object(directory / ".ifscape-inputs.json")
        require(inputs["sources"]["project/src/game.cpp"] == sha256(source), "Source ledger is stale")
        for name in ("CMakeLists.txt", "engine/CMakeLists.txt", "engine/Player.cmake"):
            require(inputs["sources"].get(name) == sha256(ROOT / name), f"Stale CMake input: {name}")
        builds[label] = {
            "codeSha256": versions["codeSha256"], "programSha256": record["program"][binary],
            "receiptSha256": sha256(directory / ".ifscape-identity.json"), "key": inputs["key"],
            "compiled": target["compiled"], "links": target["links"], "copied": work["resources"]["copied"],
            "dataPacked": work["resources"]["dataPacked"], "ms": target["ms"],
        }
        if clean:
            require(target["compiled"] and target["links"], builds[label])
        print(platform, label, builds[label]["compiled"], "objects", target["links"], flush=True)
        return work

    def signature():
        return {p.name: (sha256(p), p.stat().st_mtime_ns) for p in (program, receipt)}

    def idle(label, versions):
        before = signature()
        work = build(label, versions)
        targets, assets = work["targets"], work["resources"]
        require(not any(targets[k] for k in ("compiled", "links", "libraries")) and
                not any(assets[k] for k in ("copied", "removed", "dataPacked")) and before == signature(),
                (label, work))

    def replay(path, *, revision=False, directory=normal, reject=None):
        reply = cli("feedback", "replay", path, "--store", store, "--no-build",
                    *(["--revision"] if revision else []), directory=directory, reject=reject)
        if not reject:
            require(reply["reproduced"] and reply["originalVerified"] == (not revision) and
                    reply["comparison"]["ok"] and reply["ticks"] == reply["frame"] == 3, reply)

    baseline = identity.identify(project)
    build("clean", baseline, clean=True)
    idle("unchanged", baseline)
    png, report, original = root / "initial.png", root / "initial.json", root / "initial.iffeedback.json"
    cli("screenshot", "--frames", 3, "--out", png, "--report", report, "--no-build")
    first = read_object(report)
    released(first["released"])
    marker(project, platform, baseline, first["final"], png, original)
    replay(original)
    original_digest = sha256(original)

    data = source.read_bytes()
    before, after = b'ctx.state["score"] = 0;', b'ctx.state["score"] = 2;'
    require(data.count(before) == 1 and len(before) == len(after), "The 2D template changed")
    if platform == "windows":
        # A completed compiler diagnostic is distinct from the interrupted
        # link below. It must not replace the good ledger or bless a player,
        # and a normal one-line repair must not trigger an engine rebuild.
        key = read_object(ledger)["key"]
        prior, good = signature(), sha256(ledger)
        try:
            source.write_bytes(data + b"\nstatic int ifscape_syntax_probe = ;\n")
            failure = cli("build", "--jobs", jobs, reject=("syntaxFailure", "build_failed"))
        finally:
            source.write_bytes(data)
        require(failure["error"].get("compilerRetry") and "C2059" in failure["error"]["log"], failure)
        require(sha256(ledger) == good and signature() == prior, "Failed compile replaced successful artifacts")
        replay(original, reject=("syntaxIncomplete", "incomplete_build"))
        work = build("syntaxRetry", baseline)
        require(work["targets"]["compiled"] == 1 and read_object(ledger)["key"] == key, work)
        idle("afterSyntaxRetry", baseline)

        # Compile B but deny the linker write access to A. Restoring A including
        # its mtime must not let Ninja relink B and sign it with A's identity.
        obj = next(normal.rglob("game.cpp.obj"))
        prior, stamp, mode = signature(), source.stat(), program.stat().st_mode
        initial = sha256(obj)
        try:
            source.write_bytes(data.replace(before, after))
            program.chmod(stat.S_IREAD)
            failure = cli("build", "--jobs", jobs, reject=("linkFailure", "build_failed"))
        finally:
            program.chmod(mode)
            source.write_bytes(data)
            os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        partial = sha256(obj)
        require("LNK" in failure["error"]["log"] and initial != partial and signature() == prior, failure)
        replay(original, reject=("interrupted", "incomplete_build"))
        work = build("resume", baseline)
        require(work["targets"]["compiled"] and sha256(obj) != partial, "Reused the interrupted object")
        replay(original)
        result["interrupt"] = {"originalObject": initial, "partialObject": partial, "restoredObject": sha256(obj)}
        idle("afterResume", baseline)

    # A content-identical rebuild moves the object timestamp. The next edit
    # deliberately keeps the touched timestamp, which is newer than the old ledger.
    previous_boundary = ledger.stat().st_mtime_ns
    source.touch()
    touched = source.stat()
    require(touched.st_mtime_ns > previous_boundary, "Touch did not advance the source timestamp")
    work = build("touch", baseline)
    require(work["targets"]["compiled"] > 0, "The timestamp-only edit did not exercise a recompile")
    result["timestampsNs"] = {"oldLedger": previous_boundary, "touched": touched.st_mtime_ns,
                              "newLedger": ledger.stat().st_mtime_ns}
    source.write_bytes(data.replace(before, after))
    os.utime(source, ns=(touched.st_atime_ns, touched.st_mtime_ns))
    require(source.stat().st_mtime_ns == touched.st_mtime_ns and source.stat().st_size == touched.st_size,
            "The hidden edit must preserve both size and mtime")
    modified = identity.identify(project)
    require([k for k in baseline if baseline[k] != modified[k]] == ["codeSha256"], "Expected only a C++ edit")
    previous = signature()
    propose = ("feedback", "propose", original, "--store", store, "--note", "自动测试初始分数变为 2")
    replay(original, reject=("oldSource", "version_mismatch"))
    cli(*propose, "--no-build", reject=("unbuiltEdit", "stale_build"))
    require(signature() == previous and not list(store.glob("*.iffeedback.json")), "Rejection modified outputs")
    work = build("preservedMtime", modified)
    require(work["targets"]["compiled"] and work["targets"]["links"] and sha256(program) != previous[binary][0],
            "New source was signed without replacing the old player")
    require(source.stat().st_mtime_ns == touched.st_mtime_ns, "Build changed the source timestamp")
    idle("afterEdit", modified)

    proposal = cli(*propose, "--no-build")
    require(proposal["versionChanged"] and proposal["originalVerified"] is False, proposal)
    path = Path(proposal["file"])
    revision = read_object(path)["revision"]
    require(revision["versions"] == modified and revision["snapshot"]["state"]["score"] == 2,
            "A new receipt was issued for old gameplay")
    changed = root / "changed.png"
    changed.write_bytes(base64.b64decode(revision["screenshot"].removeprefix(feedback.PNG), validate=True))
    delta = pixels(png, changed, 0)
    require(delta["changedPixels"] > 0, "No visible change in the score bar")
    result["observed"] = {"score": [first["final"]["state"]["score"], revision["snapshot"]["state"]["score"]],
                          "changedPixels": delta["changedPixels"], "meanRGB": delta["meanRGB"],
                          "beforePng": sha256(png), "afterPng": sha256(changed)}
    replay(path, revision=True)

    # Keep both the size and timestamp of the broken program. A missing file
    # would only test the ordinary build-directory existence checks.
    valid = signature()
    previous = program.stat()
    require(previous.st_nlink == 1 and program.resolve().parent == normal / "bin", "Unexpected player link")
    with program.open("r+b") as stream:
        byte = stream.read(1)
        stream.seek(0)
        stream.write(bytes([byte[0] ^ 0xff]))
    os.utime(program, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    damaged = signature()
    require(damaged[binary][0] != valid[binary][0] and damaged[binary][1] == valid[binary][1] and
            previous.st_size == program.stat().st_size, "Damage fixture did not preserve metadata")
    result["damagedSha256"] = damaged[binary][0]
    replay(path, revision=True, reject=("damagedProgram", "stale_build"))
    require(signature() == damaged, "--no-build repaired or signed a corrupt program")
    work = build("repair", modified)
    require(work["targets"]["links"] and sha256(program) != damaged[binary][0], "Damaged player survived")
    replay(path, revision=True)
    idle("afterRepair", modified)

    # Use real development products too. A forged directory marker would not
    # detect accidentally packaging the development manifest with normal data.
    build("development", modified, directory=dev, clean=True)
    require(sha256(dev / "bin" / binary) != sha256(program), "Both variants use the same executable")
    previous = signature()
    cli("build", "--dev", "--no-build", reject=("ordinaryAsDev", "wrong_build"))
    cli("build", "--dev", "--jobs", jobs, reject=("devOverOrdinary", "build_failed"))
    cli("build", "--no-build", directory=dev, reject=("devAsOrdinary", "wrong_build"))
    replay(path, revision=True, directory=dev, reject=("devForFeedback", "wrong_build"))
    require(signature() == previous, "Wrong-flavor requests changed ordinary outputs")

    # Exercise both feedback suffixes and the reserved directory independently.
    staged = normal / ("bin" if platform == "windows" else "staging") / "data"
    archive = normal / "bin/game.data"
    packed = sha256(archive) if platform == "web" else None
    for label, member in (("feedbackJson", "assets/BAD.IFFEEDBACK.JSON"),
                          ("feedbackFile", "scenes/bad.iffeedback"), ("feedbackDirectory", "assets/Feedback")):
        blocked = game / member
        sample = blocked / "note.json" if label == "feedbackDirectory" else blocked
        if sample != blocked:
            blocked.mkdir()
        with sample.open("xb") as stream:
            stream.write(b"invalid personal feedback fixture")
        failure = cli("build", "--jobs", jobs, reject=(label, "build_failed"))
        require("feedback" in failure["error"]["message"].lower(), failure)
        require(not (staged / member).exists() and signature() == previous, "Feedback leaked into staged data")
        if packed:
            require(sha256(archive) == packed, "Web data changed after the rejected edit")
        blocked.rename(root / label)
    cli("build", "--no-build", reject=("failedBuild", "incomplete_build"))
    idle("afterExclusion", modified)
    replay(path, revision=True)
    require(sha256(original) == original_digest, "The original feedback was modified")
    result["ok"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--platform", nargs="+", choices=PLATFORMS, default=PLATFORMS)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    args.work.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="id-", dir=args.work.resolve()))
    output = args.reports / "build-identity.json"
    results = {"version": VERSION, "startedUtc": now(), "platforms": {}, "ok": False}
    print("Build identity work directory", root, flush=True)
    try:
        for platform in dict.fromkeys(args.platform):
            entry = results["platforms"][platform] = {"ok": False}
            exercise(root / platform, platform, args.jobs, entry)
            write_json(output, results)
        results["ok"] = True
    except Exception as exc:
        results["error"] = str(exc)[-4000:]
        raise
    finally:
        results["finishedUtc"] = now()
        write_json(output, results)


if __name__ == "__main__":
    main()
