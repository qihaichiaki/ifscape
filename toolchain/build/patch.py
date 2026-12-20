"""Offline delta delivery between two trusted, locally produced release archives."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
import tempfile

from toolchain.build.content import sha256
from toolchain.build.package import _place
from toolchain.build.patch_archive import DIGEST, MAX_FILE, MAX_PACKAGE, regular, release, require, verify
from toolchain.build.patch_stream import generate, replay
from toolchain.projects.project import Problem
from toolchain.workspace import locations, workspace


def register(command):
    sub = command("patch", "Build or restore a local update between trusted Windows release ZIPs")
    actions = sub.add_subparsers(dest="action", required=True)
    for name, description in (
        ("make", "Compare release ZIPs with adjacent .manifest.json files and write a new update"),
        ("apply", "Rebuild the exact target ZIP and manifest in a new directory, without installing or running"),
    ):
        action = actions.add_parser(name, allow_abbrev=False, help=description, description=description)
        action.add_argument("base", help="original unmodified Windows release ZIP")
        action.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="compact JSON")
        if name == "make":
            action.add_argument("target", help="next Windows release ZIP from the same project")
            action.add_argument("--out", required=True, help="new .ifpatch file")
        else:
            action.add_argument("update", help="trusted local .ifpatch from patch make")
            action.add_argument("--dest", required=True, help="new directory that does not yet exist")
            action.add_argument("--sha256", help="expected patchSha256 reported by patch make")


def _fresh(value):
    path = workspace.direct_policy().guard(value, project=True)
    locations.protect_generated(path)
    require(not path.exists(), "目标已存在，请指定未使用的新路径。", "output_exists", path=str(path))
    return path


@contextmanager
def _publication(dest):
    parent = next(p for p in dest.parents if p.exists())
    require(parent.is_dir(), "输出的父路径必须是文件夹。", "invalid_output", path=str(parent))
    with tempfile.TemporaryDirectory(prefix=".ifscape-update-", dir=parent) as temp:
        ready = Path(temp) / "ready"
        yield ready
        _fresh(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _fresh(dest)
        try:
            _place(ready, dest)
        except FileExistsError as exc:
            raise Problem("output_exists", "发布期间目标已出现，请指定未使用的新路径。", path=str(dest)) from exc


def make(base, target, out):
    dest = _fresh(out)
    require(dest.suffix.lower() == ".ifpatch", "请将 --out 指向新的 .ifpatch 文件。", "invalid_output")
    base, previous, old = release(base)
    target, manifest, new = release(target)
    require(old["project"] == new["project"], "两版的工程 ID 不同，无法制作更新。", "wrong_project")
    verify(base, old)
    verify(target, new)
    with _publication(dest) as ready:
        generate(base, old, target, new, manifest, ready)
        proof = replay(base, ready)
        require(
            proof["archiveSha256"] == new["sha256"] and release(target)[1] == manifest and release(base)[1] == previous,
            "制作更新时发行清单已变动。",
            "changed_package",
        )
        patch_bytes = ready.stat().st_size
        patch_hash = sha256(ready)
    before, after = old["files"], new["files"]
    common = before.keys() & after.keys()
    return {
        **proof,
        "patch": str(dest),
        "patchSha256": patch_hash,
        "patchBytes": patch_bytes,
        "added": len(after) - len(common),
        "removed": len(before) - len(common),
        "modified": sum(before[k] != after[k] for k in common),
    }


def apply(base, update, dest, expected=None):
    dest = _fresh(dest)
    base = regular(base, ".zip", MAX_PACKAGE)
    update = regular(update, ".ifpatch", MAX_PACKAGE + MAX_FILE)
    patch_hash = sha256(update)
    if expected is not None:
        require(
            DIGEST.fullmatch(expected.lower()) and expected.lower() == patch_hash,
            "差异包 SHA-256 与指定值不一致，请确认版本与传输完整性。",
            "wrong_patch",
            patchSha256=patch_hash,
        )
    with _publication(dest) as ready:
        ready.mkdir()
        proof = replay(base, update, ready)
        require(sha256(update) == patch_hash, "还原期间差异包已变动。", "changed_package")
    archive = dest / (proof["project"] + "-windows.zip")
    return {
        **proof,
        "patchSha256": patch_hash,
        "directory": str(dest),
        "archive": str(archive),
        "manifest": str(archive.with_suffix(".manifest.json")),
    }


def dispatch(args):
    if args.action == "make":
        return {"action": args.action, **make(args.base, args.target, args.out)}
    return {"action": args.action, **apply(args.base, args.update, args.dest, args.sha256)}
