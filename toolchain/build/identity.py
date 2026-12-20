"""Content identity shared by development builds and reproducible feedback."""
from __future__ import annotations

import hashlib
import json
from secrets import token_hex
from pathlib import Path

from toolchain.build.content import ordered_map, sha256
from toolchain.projects.project import ROOT, VERSION, Project, Problem, read_object

CMAKE_FILES = ("CMakeLists.txt", "engine/CMakeLists.txt", "engine/Player.cmake")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(value) -> str:
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def hashes(root, folders, *, source=False):
    from toolchain.build.build import resources

    files = [(name, path) for folder in folders for name, path in resources(root / folder, folder, code=source)]

    def hash_input(path):
        # Git may check out a C/C++ translation unit with CRLF but export LF.
        # Normalize only source line endings. Mounted files use their exact bytes.
        if not source:
            return sha256(path)
        with open(path, "rb", buffering=0) as file:
            data = file.read()
        if b"\r" in data and path.suffix.lower() in {
            ".c",
            ".cpp",
            ".cxx",
            ".cc",
            ".hpp",
            ".h",
            ".inl",
            ".inc",
            ".cmake",
            ".hlsl",
            ".hlsli",
        }:
            data = data.replace(b"\r\n", b"\n")
        return digest(data)

    return dict(ordered_map(lambda item: (item[0], hash_input(item[1])), files))


def engine_inputs(root: Path) -> dict:
    """Shared by source builds, precompiled players and the extracted authoring kit."""
    engine = hashes(root, ("engine/src", "engine/include", "engine/web", "third_party"), source=True)
    for name in (*CMAKE_FILES, "toolchain/build/font_atlas.py"):
        engine[name] = sha256(root / name)
    return engine


def identify(project: Project, staged: dict[str, str] | None = None, *, inputs=None) -> dict:
    """No host paths, mtimes, Git state or build flavors are part of the logical identity."""
    from toolchain.workspace.locations import protect_generated
    protect_generated(*(project.path / name for name in ("assets", "scenes", "src")))
    engine = engine_inputs(ROOT)
    code = hashes(project.path, ("src",), source=True)
    if inputs is not None:
        inputs.update(engine)
        inputs.update({"project/" + k: v for k, v in code.items()})
    if staged is None:
        staged = hashes(project.path, ("assets", "scenes"))
        staged["game.json"] = sha256(project.path / "game.json")
    # Shader files may be changed by F5 while the same executable stays alive.
    # A staged receipt already contains their exact mounted bytes.
    if not any(name.startswith("engine/shaders/") for name in staged):
        staged = {**staged, **{"engine/" + k: v for k, v in hashes(ROOT / "engine", ("shaders",)).items()}}
    return {
        "engine": VERSION, "engineSha256": fingerprint(engine),
        "codeSha256": fingerprint(code),
        "scripts": {k: v for k, v in staged.items() if k.lower().endswith(".lua")},
        "resources": {k: v for k, v in staged.items() if not k.lower().endswith(".lua")},
    }


def player_hashes(project, directory, platform, *, bundle=None):
    binary = directory / "bin"
    names = [project.id + ".exe"] if platform == "windows" else ["game.js", "game.wasm", "game.data", "index.html"]
    return {k: bundle if k == "game.data" and bundle is not None else sha256(binary / k) for k in names}


def begin_compile(project, directory, inputs, platform=None):
    """Keep each Ninja tree dirty until its new input ledger is committed."""
    from toolchain.build.build import check_output
    pending = directory / ".ifscape-compiling"
    interrupted = check_output(pending)
    # Linking can fail after replacing objects, leaving the old player and
    # receipt intact. Restoring the old sources and mtimes hides those edits.
    if interrupted:
        key = None
        if 0 < interrupted.st_size <= 16 * 1024 * 1024 and platform in (None, "windows"):
            from toolchain.build.retry import resume

            key = resume(project, directory, inputs, pending, interrupted)
        # Consume the checkpoint before running any tool. If this next
        # attempt is interrupted too, the empty marker forces full recovery.
        pending.write_bytes(b"")
        return key if key is not None else token_hex(4)
    key = recovery_key(project, directory, inputs, platform)
    pending.touch(exist_ok=False)
    return key


def recovery_key(project, directory, inputs, platform=None):
    """Detect edits Ninja cannot see without touching any project files.

    The engine cache has its own ledger. A repaired build keeps its key on
    subsequent invocations, so flags do not oscillate and defeat incremental work.
    """
    from toolchain.build.build import check_output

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
            previous_build = read_object(receipt)
            if previous_build.get("luaPlayer"):
                # A project can switch C++ -> script -> C++ without touching
                # any of Ninja's old source timestamps. Never reuse the Lua host.
                raise ValueError("Replaced by a precompiled Lua player")
            expected = previous_build["program"]
            if not isinstance(expected, dict):
                raise ValueError("Invalid program inventory")
            if "program" in previous and previous["program"] != compiled_program(expected):
                raise ValueError("Executable no longer matches the compiler ledger")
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


def compiled_program(program):
    """Only compiler outputs. Keep an ordinary Web asset edit off the Ninja ledger."""
    return {name: digest for name, digest in program.items() if name not in ("game.data", "index.html")}


def record_inputs(directory, inputs, key, rebuilt=False, *, program=None):
    ledger = directory / ".ifscape-inputs.json"
    record = {"sources": inputs, "key": key}
    if program is not None:
        record["program"] = compiled_program(program)
    data = encode(record)
    if not ledger.is_file() or ledger.read_bytes() != data:
        ledger.write_bytes(data)
    elif rebuilt:
        # A touch may have recompiled an object from identical source.
        # A later edit preserving that timestamp still needs to be detected.
        ledger.touch()
    (directory / ".ifscape-compiling").unlink()


def record(
    project, directory, platform, versions, files, inputs, key, rebuilt, profile="test", bundle=None, lua_player=None
):
    from toolchain.build.build import check_output
    path = directory / ".ifscape-identity.json"
    check_output(path)
    receipt = {
        "profile": profile,
        "versions": versions,
        "program": player_hashes(project, directory, platform, bundle=bundle),
    }
    if lua_player:
        if any(receipt["program"].get(k) != v for k, v in lua_player["program"].items()):
            raise ValueError("Lua player changed while staging. Build again.")
        receipt["luaPlayer"] = lua_player
    if platform == "windows":
        receipt["files"] = {"data/" + k: v for k, _, v in files}
        receipt["data"] = fingerprint(receipt["files"])
    raw = encode(receipt)
    if not path.is_file() or path.read_bytes() != raw:
        path.write_bytes(raw)
    if lua_player:
        # These hashes came straight from staging, with all source inputs
        # checked again by build_player. Verify the exact receipt and output
        # bytes without opening all source images a second time. An existing
        # installation or a later export has no such in-memory inventory.
        if (
            path.read_bytes() != raw
            or receipt["program"] != player_hashes(project, directory, platform)
            or (platform == "windows" and receipt["files"] != hashes(directory / "bin", ("data",)))
        ):
            raise Problem("stale_build", "Player or staged data changed during the build. Build again.")
    else:
        record_inputs(directory, inputs, key, rebuilt, program=receipt["program"])


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def windows_files(project, versions, receipt, profile):
    """Derive the exact permitted file set independently of the staging ledger."""
    from toolchain.build import textures

    staged = receipt.get("files")
    if not isinstance(staged, dict):
        raise Problem("stale_build", "Missing resource inventory. Rebuild without --no-build.")
    expected = {"data/" + name: sha for part in ("resources", "scripts") for name, sha in versions[part].items()}
    expected.update({"data/engine/font.json": None, "data/engine/font.png": None})
    if profile == "dev":
        expected.update(
            {
                "data/engine/playtest.json": None,
                "data/engine/playtest/font.json": None,
                "data/engine/playtest/font.png": None,
            }
        )
    elif textures.setting(project.game) == "bc7":
        available = {name[5:] for name in staged if name.startswith("data/" + textures.FOLDER + "/")}
        derived = textures.plan(project, versions["resources"]).files(available)
        expected.update({"data/" + name: digest for name, digest in derived.items()})
    if (
        staged.keys() != expected.keys()
        or receipt.get("data") != fingerprint(staged)
        or any(staged[name] != value for name, value in expected.items() if value is not None)
    ):
        raise Problem("stale_build", "Resource inventory or texture recipe changed. Rebuild without --no-build.")
    return staged


def verify_build(project: Project, directory: Path, platform: str, expected: dict, *, profile=None) -> None:
    """Refuse stale C++ products, replaced Wasm, and data edited after staging."""
    try:
        receipt = read_object(directory / ".ifscape-identity.json")
        if (
            (profile is None or receipt["profile"] == profile)
            and receipt["versions"] == expected
            and receipt["program"] == player_hashes(project, directory, platform)
        ):
            if platform == "web" or windows_files(project, expected, receipt, receipt["profile"]) == hashes(
                directory / "bin", ("data",)
            ):
                return
    except (OSError, ValueError, KeyError, Problem):
        pass
    raise Problem("stale_build", "The current build does not match the project. Rebuild without --no-build.",
                  directory=str(directory), platform=platform)
