"""Rebuild Vale assets or compare a fresh generation to the checked-in project."""

import argparse
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / ".tools/python"))
import gltf

STEPS = ("courier", "landscape", "trees", "architecture", "bells", "horizon", "ornaments", "sound")
ROOT = Path(__file__).resolve().parents[1]


def build(destination, scene):
    # Import in one pass after choosing the output root. Module-specific entry
    # points such as 'python courier.py' keep their checked-in default paths.
    gltf.ASSETS = destination / "assets"
    for name in STEPS:
        importlib.import_module(name).make()
    if scene:
        importlib.import_module("scene").make()


def manifest(root, scene):
    files = sorted((root / "assets").rglob("*"))
    if scene:
        files.append(root / "scenes/main.json")
    return {
        p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in files
        if p.is_file() and not p.name.startswith(".")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", action="store_true", help="also generate scenes/main.json from layout.py")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output", type=Path, help="write to a new staging directory")
    group.add_argument("--check", action="store_true", help="compare bytes in a fresh temporary tree")
    args = parser.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory(prefix="vale-art-") as folder:
            temp = Path(folder)
            build(temp, args.scene)
            expected = manifest(ROOT, args.scene)
            generated = manifest(temp, args.scene)
            mismatch = sorted(
                k for k in expected.keys() | generated.keys() if expected.get(k) != generated.get(k)
            )
            print(json.dumps({"ok": not mismatch, "files": len(generated), "mismatch": mismatch}))
            return int(bool(mismatch))
    root = args.output.resolve() if args.output else ROOT
    if args.output and root.exists() and (not root.is_dir() or any(root.iterdir())):
        parser.error("choose an empty output directory")
    build(root, args.scene)
    return 0


if __name__ == "__main__":
    sys.exit(main())
