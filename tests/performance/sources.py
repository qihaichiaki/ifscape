"""Select build inputs from the measured revision, independent of the host checkout."""

from pathlib import Path

from tests.support.git import git, revision

CURRENT = ("apps", "toolchain", "scripts", "licenses")
LEGACY = ("tools", "cmake", "LICENSES")


def select_inputs(root: Path, ref: str | None, *, sdk=False):
    layout = CURRENT
    templates = ("templates/basic2d", "templates/3d") if sdk else ("templates/2d",)
    if ref is not None:
        ref = revision(ref, root=root)
        names = git("ls-tree", "-z", "--name-only", ref, "--", *CURRENT, *LEGACY, *templates, root=root)
        roots = set(names.split("\0"))
        if not roots.issuperset(templates):
            raise ValueError(f"The experiment requires {' and '.join(templates)} at {ref}")
        if roots.issuperset(LEGACY):
            layout = LEGACY
        elif not roots.issuperset(CURRENT):
            raise ValueError(f"Unsupported Ifscape source layout at {ref}")

    paths = ("ifscape.py", "CMakeLists.txt", "engine", "third_party", *layout)
    if sdk:
        extra = ("studio", "tests/probe.html") if layout == LEGACY else ("tests/fixtures/probe.html",)
        return ref, (*paths, ".gitattributes", "templates", *extra)
    return ref, (*paths, *templates)


def archive_inputs(root: Path, commit: str, paths, target: Path):
    git("-c", "core.autocrlf=false", "archive", "--format=zip", "--output", target, commit, "--", *paths, root=root)
