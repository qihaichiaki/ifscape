"""Single-use Windows compiler checkpoints. Never treat an interrupted build as complete."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import time

from toolchain.build import identity
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, ROOT, read_object

MAX_OUTPUT = 2 * 1024 * 1024
FORMAT = "ifscape.windows-retry/1"
DXC_FAILED = 0x80004005
DXIL = re.compile(r"engine/dxil/([A-Za-z_]\w*)\.dxil\.hpp", re.ASCII)


def run_ninja(command, env, log):
    """Keep --json logs on disk and normal progress live. Only Ninja can supply failure output."""
    if log is not sys.stderr:
        start = log.tell()
        try:
            subprocess.run(command, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
        except subprocess.CalledProcessError as error:
            end = log.tell()
            if 0 < end - start <= MAX_OUTPUT:
                log.seek(start)
                error.output = log.read(end - start)
            raise
        return
    trace = bytearray()
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        try:
            while block := child.stdout.read1(65536):
                if len(trace) <= MAX_OUTPUT:
                    trace.extend(block)
                sys.stderr.buffer.write(block)
                sys.stderr.buffer.flush()
            status = child.wait()
        except BaseException:
            child.kill()
            raise
    if status:
        raise subprocess.CalledProcessError(status, command, output=bytes(trace))


def _object(name):
    """Accept one ordinary MSVC object, never a PCH, response file or link edge."""
    return (
        isinstance(name, str)
        and re.fullmatch(r"[\w. +\-\/()（）\[\]【】]+?\.(?:c|cc|cpp|cxx)\.obj", name, re.I)
        and all(p and not p.startswith(".") and p.strip() == p for p in name.split("/"))
        and "CMakeFiles" in name.split("/")
        and not name.split("/")[-1].startswith("cmake_pch.")
    )


def _shader(directory, dxc, outputs, command, diagnostics):
    """Match the exact CMake shader output and its compiler, never an arbitrary custom command."""
    name, _, alias = re.sub(r"^\[code=2147500037\]\s+", "", outputs).replace("\\", "/").partition(" ")
    match = DXIL.fullmatch(name)
    if not match or not dxc:
        return None
    entry = match[1]
    header = (directory / name).as_posix()
    # CMake emits both the relative path and the absolute alias as outputs.
    if alias and alias != header:
        return None
    shader_dir = re.escape((ROOT / "engine/src/rendering/dx12/shaders").as_posix())
    command = command.replace("\\", "/").replace('"', "").rsplit(" && ", 1)[-1]
    if (
        not command.startswith(Path(dxc).as_posix() + " ")
        or not re.search(
            rf" -T (?:vs|ps|cs)_6_6 -E {entry} -Vn dxil_{entry} -Fh {re.escape(header)} {shader_dir}/[\w.-]+\.hlsl$",
            command,
        )
        or not re.search(rf"(?m)^{shader_dir}/[\w.-]+\.hlsli?:\d+:\d+: error: ", diagnostics.replace("\\", "/"))
    ):
        return None
    return name


def failures(error, directory, *, dxc=None):
    """Unknown diagnostics retain the existing full recovery path."""
    if (
        error.returncode not in (1, 2, DXC_FAILED)
        or not isinstance(error.cmd, list)
        or not error.cmd
        or Path(error.cmd[0]).name.lower() not in ("ninja.exe", "ninja")
        or error.cmd[1:3] != ["-C", str(directory)]
        or not isinstance(error.output, bytes)
        or not error.output
        or len(error.output) > MAX_OUTPUT
    ):
        return []
    text = error.output.decode("utf-8", "replace").replace("\r", "")
    if not text.rstrip().endswith("ninja: build stopped: subcommand failed.") or re.search(
        r"(?m)^ninja: error:|\bLNK\d{4}\b|fatal error C\d+", text
    ):
        return []
    parts = re.split(r"(?m)^FAILED:\s*", text)
    failed = []
    for part in parts[1:]:
        outputs, _, detail = part.partition("\n")
        command, _, diagnostics = detail.partition("\n")
        shader = _shader(directory, dxc, outputs.strip(), command, diagnostics)
        if shader:
            failed.append(shader)
            continue
        name = re.sub(r"^\[code=2\]\s+", "", outputs.strip()).replace("\\", "/")
        if (
            not _object(name)
            or not re.match(r'(?i)^(?:"[^"]*[\\/]cl\.exe"|(?:\S+[\\/])?cl\.exe)\s', command)
            or not re.search(r"(?i)\s[-/]c\s", command)
            or re.search(r"(?i)\s[-/]Yc", command)
            or "/Fo" + name + " " not in command.replace("\\", "/").replace('"', "") + " "
            or not re.search(r": error C[2-9]\d{3}:", diagnostics)
        ):
            return []
        failed.append(name)
    shaders = sum(bool(DXIL.fullmatch(name)) for name in failed)
    if shaders not in (0, len(failed)) or error.returncode not in (1, DXC_FAILED if shaders else 2):
        return []
    return failed


def _proof(project, directory, failed, *, before=None):
    """Bind the checkpoint to one exact Ninja tree, executable and failed objects."""
    from toolchain.build.build import check_output
    from toolchain.workspace.workspace import policy

    paths = [".ifscape-config", "build.ninja", ".ninja_log", ".ninja_deps", ".ifscape-inputs.json"]
    if project:
        paths.extend([".ifscape-identity.json", "bin/" + project.id + ".exe"])
    rules = policy()
    signatures = {}
    for name in [*paths, *failed]:
        path = rules.guard(directory / name)
        info = check_output(path)
        if not info:
            if name in (".ifscape-config", "build.ninja"):
                raise ValueError("Unconfigured Ninja tree")
            signatures[name] = None
            continue
        if before is not None and name in failed and info.st_mtime_ns >= before:
            # A compiler that replaced its object before failing might make
            # Ninja skip a partial output. Never reuse such an invocation.
            raise ValueError("Compiler wrote an unsuccessful output")
        signatures[name] = sha256(path)
    origin = [str(ROOT), str(directory), str(project.path) if project else None, signatures]
    return identity.fingerprint(origin)


def remember(error, directory, project, inputs, key, *, dxc=None):
    """Re-hash only compiler inputs, only after a recognized compiler error."""
    from toolchain.build.build import check_output

    try:
        failed = failures(error, directory, dxc=dxc)
        if not failed:
            return False
        marker = directory / ".ifscape-compiling"
        started = check_output(marker)
        if not started or started.st_size:
            return False
        proof = _proof(project, directory, failed, before=started.st_mtime_ns)
        observed = identity.engine_inputs(ROOT)
        if project:
            code = identity.hashes(project.path, ("src",), source=True)
            observed.update({"project/" + k: v for k, v in code.items()})
        current = check_output(marker)
        if observed != inputs or not current or not os.path.samestat(started, current):
            return False
        record = dict(format=FORMAT, sources=inputs, key=key, proof=proof, objects=failed, finishedNs=time.time_ns())
        marker.write_bytes(identity.encode(dict(record, checksum=identity.fingerprint(record))))
        return True
    except (OSError, ValueError, TypeError, Problem):
        # Do not replace the original compiler diagnostic with a cache error.
        return False


def resume(project, directory, inputs, marker, info):
    """Require newer timestamps for every repair, including a return to the last good text."""
    try:
        doc = read_object(marker)
        checksum = doc.pop("checksum")
        key, previous, failed = doc["key"], doc["sources"], doc["objects"]
        if (
            doc["format"] != FORMAT
            or identity.fingerprint(doc) != checksum
            or not isinstance(key, str)
            or (key and not re.fullmatch("[0-9a-f]{8}", key))
            or not isinstance(previous, dict)
            or previous.keys() != inputs.keys()
            or not isinstance(failed, list)
            or not failed
            or not all(_object(name) or DXIL.fullmatch(name) for name in failed)
            or doc["proof"] != _proof(project, directory, failed)
        ):
            return None
        # A restored marker timestamp cannot make an old editor write look new.
        boundary = max(doc["finishedNs"], info.st_mtime_ns)
        for name, digest in inputs.items():
            if previous[name] == digest:
                continue
            path = project.path / name[8:] if name.startswith("project/") else ROOT / name
            if path.stat().st_mtime_ns <= boundary:
                return None
        return key
    except (KeyError, TypeError, OSError, ValueError, Problem):
        return None
