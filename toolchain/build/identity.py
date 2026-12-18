"""Content identity shared by development builds and reproducible feedback."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from pathlib import Path

from toolchain.projects.project import ROOT, VERSION, Project, Problem, read_object

CMAKE_FILES = ("CMakeLists.txt", "engine/CMakeLists.txt", "engine/Player.cmake")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(value) -> str:
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def hashes(root, folders, *, source=False):
    from toolchain.build.build import resources, sha256
    files = [(name, path) for folder in folders for name, path in resources(root / folder, folder, code=source)]

    def hash_input(path):
        # Git may check out a C/C++ translation unit with CRLF but export LF.
        # Normalize only source line endings. Mounted files use their exact bytes.
        if not source:
            return sha256(path)
        with open(path, "rb", buffering=0) as file:
            data = file.read()
        if b"\r" in data and path.suffix.lower() in {".c", ".cpp", ".cxx", ".cc", ".hpp", ".h", ".inl", ".inc", ".cmake"}:
            data = data.replace(b"\r\n", b"\n")
        return digest(data)

    def batch(entries):
        return {name: hash_input(path) for name, path in entries}

    if len(files) < 32:
        return batch(files)
    # A future per file costs more than hashing small headers on a warm disk.
    with ThreadPoolExecutor(max_workers=4) as readers:
        result = {}
        for group in readers.map(batch, (files[i::4] for i in range(4))):
            result.update(group)
        return result


def identify(project: Project, staged: dict[str, str] | None = None, *, inputs=None) -> dict:
    """No host paths, mtimes, Git state or build flavors are part of the logical identity."""
    from toolchain.build.build import sha256
    from toolchain.workspace.locations import protect_generated
    protect_generated(*(project.path / name for name in ("assets", "scenes", "src")))
    engine = hashes(ROOT, ("engine/src", "engine/include", "engine/web", "third_party"), source=True)
    for name in (*CMAKE_FILES, "toolchain/build/font_atlas.py"):
        engine[name] = sha256(ROOT / name)
    code = hashes(project.path, ("src",), source=True)
    if inputs is not None:
        inputs.update(engine)
        inputs.update({"project/" + k: v for k, v in code.items()})
    if staged is None:
        staged = hashes(project.path, ("assets", "scenes"))
        staged["game.json"] = sha256(project.path / "game.json")
    # Shader files may be changed by F5 while the same executable stays alive.
    staged = {**staged, **{"engine/" + k: v for k, v in hashes(ROOT / "engine", ("shaders",)).items()}}
    return {
        "engine": VERSION, "engineSha256": fingerprint(engine),
        "codeSha256": fingerprint(code),
        "scripts": {k: v for k, v in staged.items() if k.lower().endswith(".lua")},
        "resources": {k: v for k, v in staged.items() if not k.lower().endswith(".lua")},
    }


def player_hashes(project, directory, platform):
    from toolchain.build.build import sha256
    binary = directory / "bin"
    names = [project.id + ".exe"] if platform == "windows" else ["game.js", "game.wasm", "game.data", "index.html"]
    return {k: sha256(binary / k) for k in names}


def begin_compile(project, directory, inputs, platform=None):
    """Keep each Ninja tree dirty until its new input ledger is committed."""
    from toolchain.build.build import check_output
    pending = directory / ".ifscape-compiling"
    interrupted = check_output(pending) is not None
    key = recovery_key(project, directory, inputs, platform)
    # Linking can fail after replacing objects, leaving the old player and
    # receipt intact. Restoring the old sources and mtimes hides those edits.
    if interrupted:
        return token_hex(4)
    pending.touch(exist_ok=False)
    return key


def recovery_key(project, directory, inputs, platform=None):
    """Detect edits Ninja cannot see without touching any project files.

    The engine cache has its own ledger. A repaired build keeps its key on
    subsequent invocations, so flags do not oscillate and defeat incremental work.
    """
    from toolchain.build.build import check_output, sha256
    ledger = directory / ".ifscape-inputs.json"
    receipt = directory / ".ifscape-identity.json"
    check_output(ledger)
    check_output(receipt)
    if not (directory / "build.ninja").is_file():
        return ""
    old_key = ""
    try:
        previous = read_object(ledger)
        old_key = previous["key"]
        if not isinstance(old_key, str) or (old_key and (len(old_key) != 8 or
                                               any(c not in "0123456789abcdef" for c in old_key))):
            old_key = ""
            raise ValueError("Unexpected recovery key")
        if platform:
            expected = read_object(receipt)["program"]
            for name in ([project.id + ".exe"] if platform == "windows" else ["game.js", "game.wasm"]):
                if sha256(directory / "bin" / name) != expected[name]:
                    raise ValueError("Executable replaced")
        boundary = ledger.stat().st_mtime_ns
        prior = previous["sources"]
        if not isinstance(prior, dict):
            raise ValueError("Unexpected source ledger")
        for name, digest in inputs.items():
            if prior.get(name) == digest:
                continue
            source = project.path / name[8:] if name.startswith("project/") else ROOT / name
            if source.stat().st_mtime_ns <= boundary:
                raise ValueError("Input changed with an old timestamp")
        return old_key
    except (OSError, ValueError, TypeError, KeyError, Problem):
        # A changed compile definition invalidates every object in this tree.
        # CMake and Ninja replace only their own generated outputs.
        return token_hex(4)


def record_inputs(directory, inputs, key, rebuilt=False):
    ledger = directory / ".ifscape-inputs.json"
    data = encode({"sources": inputs, "key": key})
    if not ledger.is_file() or ledger.read_bytes() != data:
        ledger.write_bytes(data)
    elif rebuilt:
        # A touch may have recompiled an object from identical source.
        # A later edit preserving that timestamp still needs to be detected.
        ledger.touch()
    (directory / ".ifscape-compiling").unlink()


def record(project, directory, platform, versions, files, inputs, key, rebuilt, profile="test"):
    from toolchain.build.build import check_output
    path = directory / ".ifscape-identity.json"
    check_output(path)
    receipt = {"profile": profile, "versions": versions, "program": player_hashes(project, directory, platform)}
    if platform == "windows":
        receipt["files"] = {"data/" + k: v for k, _, v in files}
        receipt["data"] = fingerprint(receipt["files"])
    if not path.is_file() or path.read_bytes() != encode(receipt):
        path.write_bytes(encode(receipt))
    record_inputs(directory, inputs, key, rebuilt)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def verify_build(project: Project, directory: Path, platform: str, expected: dict) -> None:
    """Refuse stale C++ products, replaced Wasm, and data edited after staging."""
    try:
        receipt = read_object(directory / ".ifscape-identity.json")
        if (receipt["versions"] == expected and receipt["program"] == player_hashes(project, directory, platform)
                and (platform == "web" or receipt["data"] == fingerprint(hashes(directory / "bin", ("data",))))):
            return
    except (OSError, ValueError, KeyError, Problem):
        pass
    raise Problem("stale_build", "The current build does not match the project. Rebuild without --no-build.",
                  directory=str(directory), platform=platform)
