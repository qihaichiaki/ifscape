"""Local Studio fixtures that also work in the standalone component."""

from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from toolchain.paths import ROOT
from toolchain.projects.project import Project, scratch_dir
from toolchain.workspace import locations


def studio_home(case) -> Path:
    stack = ExitStack()
    case.addCleanup(stack.close)
    tmp = stack.enter_context(tempfile.TemporaryDirectory(dir=scratch_dir()))
    home = Path(tmp) / "引擎 home"
    home.mkdir()
    # Keep first-launch settings absent while routing games/ probes to the test root.
    stack.enter_context(patch.dict(os.environ, IFSCAPE_HOME=str(home)))
    stack.enter_context(patch.object(locations, "ROOT", home))
    os.environ.pop("IFSCAPE_HUB_CONFIG", None)
    return home


def template(name):
    return Project.load(str(ROOT / "templates" / name))
