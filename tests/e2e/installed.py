"""Verify a fresh installed Hub without opening windows on the input desktop."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.e2e.desktop_hub import launch_exe
from tests.e2e.desktop_workbench import verify
from tests.support import isolated_desktop
from tests.support.host import require
from toolchain.projects.project import write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    api = isolated_desktop.Windows()
    name = api.name(api.current(api.thread()))
    require(name.startswith("IfscapeQA-"), "Run via tests/support/isolated_desktop.py")
    isolated_desktop.probe(api, name)
    root = args.install.resolve()
    require(not (root / "Engine/examples").exists(), "Installed Hub must work without prototypes")
    library = root.parent / "Projects"
    require(not library.exists() or not any(library.iterdir()), "Expected a new game library")
    require(not (root / ".ifscape.local.json").exists(), "A clean workbench must not pin build machine paths")
    info = verify(root, args.scratch.resolve())
    require(info["initialProjects"] == 0, "Expected an empty game library")
    info["launch"] = launch_exe(root)
    write_json(args.reports / "installed.json", dict(info, ok=True))


if __name__ == "__main__":
    main()
