"""Byte-affecting Blender settings, sandbox and credits for model conversion."""

from __future__ import annotations

import os
from pathlib import Path

from .preflight_data import require


def notices(*values):
    """Keep whole, original notices. A second bake must not append the same block twice."""
    text = ""
    for block in values:
        if block is None:
            continue
        require(isinstance(block, str) and "\0" not in block, "/asset/copyright", "Expected glTF copyright text")
        if block and f"\n{block}\n" not in f"\n{text}\n":
            text = text + "\n" + block if text else block
    return text


def invocation(binary, folder, job):
    script = Path(__file__).with_name("blender_export.py").resolve()
    cmd = [
        binary,
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        *(["--offline-mode", "--threads", "2"] if "fbx" in job or "batch" in job else []),
        "--python-exit-code",
        "1",
        "--python",
        script,
        "--",
        folder,
    ]
    env = dict(
        {k: v for k, v in os.environ.items() if not k.upper().startswith(("BLENDER_", "PYTHON"))},
        TEMP=str(folder),
        TMP=str(folder),
        TMPDIR=str(folder),
        BLENDER_USER_RESOURCES=str(folder / "resources"),
        BLENDER_USER_EXTENSIONS=str(folder / "extensions"),
        BLENDER_USER_CONFIG=str(folder / "config"),
        BLENDER_USER_SCRIPTS=str(folder / "scripts"),
    )
    return cmd, env


def prepare(folder, spec, source, inputs, images):
    from . import fbx

    job = {
        "source": str(source),
        "destination": str(folder / "model.glb"),
        "collection": spec.get("collection"),
        "animations": spec.get("animations", "actions"),
    }
    metadata = None
    if images is not None:
        metadata, prepared = fbx.prepare(source, folder, spec, inputs, images)
        job.update(prepared)
    notice = notices((metadata or {}).get("copyright"), spec.get("copyright"))
    if notice:
        job["copyright"] = notice
    return job, metadata
