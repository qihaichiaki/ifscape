"""Build the offline geometry helper once in a checkout, or use its Workshop binary."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Problem
from toolchain.workspace.locations import location, protect_generated

PROGRAM = "Ifscape.Mesh.exe"


def _sources(root):
    library = root / "third_party/meshoptimizer"
    driver = root / "toolchain/assets/cluster_cook.cpp"
    return [
        driver,
        *sorted((library / "src").glob("*.cpp")),
        library / "src/meshoptimizer.h",
        library / "demo/clusterlod.h",
    ]


def compiler(root: Path = ROOT):
    from .toolchain import environment
    from .locks import build_lock

    if sys.platform != "win32":
        raise Problem("missing_tools", "Build cluster geometry on a Windows workstation.")
    files = _sources(root)
    digest = hashlib.sha256(b"ifscape.mesh/1/MT/O2")
    for file in files:
        digest.update(file.name.encode("utf8"))
        digest.update(file.read_bytes())
    digest.update((root / "engine/src/assets/cluster_layout.hpp").read_bytes())
    folder = location("build") / ".tools" / ("clusters-" + digest.hexdigest()[:24])
    protect_generated(folder)
    output = folder / PROGRAM
    if output.is_file():
        return output
    folder.mkdir(parents=True, exist_ok=True)
    with build_lock(folder, wait=True):
        if output.is_file():
            return output
        env, _ = environment("windows")
        cl = shutil.which("cl", path=env["PATH"])
        if not cl:
            raise Problem(
                "missing_tools", "Building the mesh helper requires Visual Studio C++ or the Windows Workshop."
            )
        with tempfile.TemporaryDirectory(dir=folder, prefix="build-") as tmp:
            work = Path(tmp)
            cmd = [
                cl,
                "/nologo",
                "/O2",
                "/MT",
                "/DNDEBUG",
                "/std:c++20",
                "/EHsc",
                "/utf-8",
                "/MP4",
                "/Brepro",
                "/I" + str(files[-2].parent),
                "/I" + str(files[-1].parent),
                *(str(file) for file in files[:-2]),
                "/Fe" + PROGRAM,
            ]
            proc = subprocess.run(cmd, cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if proc.returncode:
                raise Problem(
                    "build_failed",
                    "Could not build the geometry helper.",
                    log=proc.stdout.decode(errors="replace")[-2000:],
                )
            os.replace(work / PROGRAM, output)
    return output


def executable():
    packaged = TOOLS / PROGRAM
    if packaged.is_file():
        return packaged
    return compiler()
