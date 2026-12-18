"""Discover unit tests and describe opt-in checks that need no historical releases."""

import ast
from dataclasses import dataclass
from pathlib import Path
import re

from toolchain.paths import ROOT


@dataclass(frozen=True)
class Check:
    name: str
    source: str
    needs: str = "python"
    args: tuple = ()

    @property
    def unit(self):
        return self.needs == "python"


REPLAYS = (
    "examples/tide",
    "examples/vale",
    "examples/skyway",
    "examples/tidal",
    "templates/platformer",
    "tests/fixtures/platform2d",
)


# Source archives can be used before installing the independent Studio component.
STUDIO = (ROOT / "apps/studio").is_dir()
STUDIO_CHECKS = {
    "studio",
    "locations",
    "navigation",
    "shortcuts",
    "audio_changes",
    "regions",
    "preview",
    "music_fades",
    "audio_balance",
    "tooling",  # tooling checks every CLI case, including Studio export.
}


def unavailable(name):
    return not STUDIO and name.partition(".")[0] in STUDIO_CHECKS


def checks(work: Path, reports: Path, jobs: int, base="HEAD"):
    for check in all_checks(work, reports, jobs, base):
        if not unavailable(check.name):
            yield check


def all_checks(work, reports, jobs, base):
    # Keep discovery side-effect free, including on a machine without optional packages.
    for pattern in ("tests/*/test_*.py", "apps/studio/tests/test_*.py"):
        for file in sorted(ROOT.glob(pattern)):
            group = "studio" if file.parent.name == "tests" else file.parent.name
            name = group + "." + file.stem.removeprefix("test_")
            yield Check(name, file.relative_to(ROOT).as_posix())

    parallel = ("--jobs", str(jobs))
    yield Check("style", "tests/style.py", "git+lint", ("--base", base))
    yield Check("tooling", "tests/integration/tooling.py", "python+art", ("--reports", reports / "tooling"))
    yield Check("core", "ifscape.py", "windows", ("build", "examples/tide", "--tests", "--json", *parallel))
    for project in REPLAYS:
        name = "replay." + Path(project).name
        # Follow integration/acceptance.py for the original two cross-platform games.
        tolerance = ("--tolerance", "0.0001") if project in ("examples/tide", "examples/vale") else ()
        args = (project, "--reports", reports / name, *parallel, *tolerance)
        yield Check(name, "tests/integration/replays.py", "both", args)
    for name, script, game in (
        ("locations", "location_switch", "skyway"),
        ("navigation", "navigation", "vale"),
        ("shortcuts", "shortcut_panel", "vale"),
    ):
        args = ("--project", f"examples/{game}", "--build-dir", work / game, "--reports", reports / name, *parallel)
        yield Check(name, f"apps/studio/tests/{script}.py", "web", args)
    yield Check(
        "templates",
        "tests/cli/integration.py",
        "both",
        (
            "--out",
            work / "templates",
            "--summary-dir",
            reports / "templates",
            *parallel,
        ),
    )
    for name, script in (
        ("tutorial", "tests/integration/tutorial.py"),
        ("build_cache", "tests/regression/build_cache.py"),
    ):
        yield Check(name, script, "both", ("--reports", reports / name, *parallel))
    for script in (
        "tests/regression/runtime_edges.py",
        "tests/regression/trace_coverage.py",
        "tests/regression/paced_replay.py",
        "tests/regression/music_fades.py",
        "tests/regression/audio_balance.py",
        "tests/regression/build_identity.py",
        "tests/integration/scripting.py",
        "tests/visual/platform2d_render.py",
        "apps/studio/tests/audio_changes.py",
        "apps/studio/tests/regions.py",
        "apps/studio/tests/preview.py",
    ):
        name = Path(script).stem
        args = ("--work", work / name, "--reports", reports / name, *parallel)
        yield Check(name, script, "web" if name == "preview" else "both", args)


def find(catalog, query):
    """Search existing checks, standalone scripts, helpers and replays without importing them."""
    sources = {"engine/tests/core_tests.cpp": ["core"]}
    for check in catalog.values():
        sources.setdefault(check.source, []).append(check.name)
    for pattern in (
        "tests/*/*.py",
        "apps/studio/tests/*.py",
        "scripts/test_probe.py",
        "engine/tests/*.cpp",
        "examples/*/tests/**/*.json",
        "templates/*/tests/**/*.json",
        "tests/fixtures/*/tests/**/*.json",
    ):
        for path in ROOT.glob(pattern):
            sources.setdefault(path.relative_to(ROOT).as_posix(), [])

    query = query.casefold()
    for source, names in sorted(sources.items()):
        path = ROOT / source
        about, cases = "", []
        if path.suffix == ".py":
            try:
                tree = ast.parse(path.read_bytes(), filename=source)
            except SyntaxError:
                # During edits even an incomplete module should be findable by path.
                tree = ast.Module(body=[], type_ignores=[])
            about = ast.get_docstring(tree) or ""
            cases = [
                f"{cls.name}.{method.name}"
                for cls in tree.body
                if isinstance(cls, ast.ClassDef)
                for method in cls.body
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test_")
            ]
        elif path.suffix == ".cpp":
            cases = re.findall(r"^void (\w+Tests)\(", path.read_text(encoding="utf-8"), re.MULTILINE)
        matched = [case for case in cases if query in case.casefold()]
        if matched or any(query in value.casefold() for value in (source, about, *names)):
            yield {"source": source, "checks": names, "about": about.partition("\n")[0], "cases": matched}


# Prefixes give review hints, not a dependency graph. Include all matching rules.
AREAS = {
    ".editorconfig": "integration.checks",
    ".clang-format": "integration.checks",
    "ruff.toml": "integration.checks",
    "tests/__main__.py": "unit",
    "tests/catalog.py": "unit",
    "tests/style.py": "integration.checks",
    "tests/support/git.py": "integration.checks performance",
    "tests/support/unit.py": "unit",
    "tests/support/workspace.py": "cli.locations cli.hub cli.workspace cli.sessions integration.checks",
    "tests/support/feedback.py": "cli.feedback cli.locations",
    "tests/support/cli.py": (
        "cli.projects cli.locations cli.compare templates scripting tutorial audio_balance trace_coverage "
        "build_cache build_identity"
    ),
    "ifscape.py": "cli templates",
    "toolchain/paths.py": "unit core templates",
    "toolchain/workspace/": "cli.locations cli.hub cli.workspace cli.projects studio.active_paths locations",
    "apps/hub/": "cli.hub cli.workspace cli.budget cli.sessions cli.studio_export",
    "apps/cli/": "cli templates",
    "apps/studio/": "studio cli.studio_export preview",
    "apps/studio/frontend/sound.js": "cli.replay_preview audio_changes audio_balance music_fades",
    "apps/studio/frontend/ui.js": "cli.replay_preview audio_changes locations",
    "apps/studio/frontend/shortcut": "shortcuts navigation",
    "apps/studio/frontend/panels.js": "locations",
    "toolchain/projects/": "cli.projects cli.scripts cli.workspace cli.locations templates",
    "toolchain/assets/": "cli.art tutorial",
    "toolchain/build/": "cli.staging cli.distribution build_identity build_cache",
    "toolchain/sessions/": "cli.sessions cli.live cli.live_status cli.budget cli.capture_guard",
    "toolchain/inspection/": "cli.compare cli.paired_reports cli.feedback cli.intervals cli.timing cli.motion trace_coverage",
    "CMakeLists.txt": "cli.staging core build_identity build_cache",
    "engine/": "core runtime_edges",
    "engine/include/": "cli.projects cli.timing replay.platform2d replay.vale",
    "engine/src/physics/": "cli.timing replay.platform2d replay.skyway",
    "engine/src/audio/": "cli.mix_audio cli.replay_preview audio_balance music_fades audio_changes",
    "engine/src/replay/": "cli.projects cli.timing trace_coverage paced_replay",
    "engine/src/scripting/": "cli.scripts scripting regions",
    "engine/src/rendering/": "platform2d_render replay.tide",
    "engine/shaders/": "platform2d_render",
    "tests/fixtures/platform2d/": "cli.replay_preview trace_coverage paced_replay platform2d_render regions",
    "tests/fixtures/runtime/": "runtime_edges",
    "tests/integration/project_parity.py": "cli.paired_reports replay.tide",
    "tests/integration/replays.py": "cli.paired_reports",
    "tests/regression/build_identity.py": "cli.staging cli.feedback",
    "tests/regression/build_cache.py": "cli.staging performance",
    "tests/support/paired_reports.py": "cli.paired_reports replay.tide",
    "tests/support/studio_audio.py": "cli.replay_preview audio_changes audio_balance music_fades",
    "tests/regression/replay_preview.py": "cli.replay_preview",
    "tests/regression/music_fades.py": "cli.mix_audio cli.replay_preview",
    "tests/regression/audio_balance.py": "cli.mix_audio cli.replay_preview",
    "tests/performance/": "performance",
    "tests/compatibility/upgrade_studio.py": "cli.upgrade_studio_evidence e2e.release_batch",
    "tests/e2e/retail.py": "cli.vale_route cli.distribution",
    "tests/e2e/release_batch.py": "e2e.release_batch cli.distribution cli.evidence cli.studio_evidence",
    "scripts/": "cli.distribution cli.evidence cli.studio_export cli.studio_evidence cli.upgrade_studio_evidence",
    "templates/": "cli.projects cli.scripts templates",
    "examples/": "cli.art tooling",
    "examples/vale/": "cli.vale_route navigation shortcuts",
    "docs/": "integration.layout",
    "docs/reference/cpp.md": "tutorial",
    "docs/tutorials/assets.md": "tutorial",
    "docs/development/testing.md": "e2e.release_batch",
    "README.md": "integration.layout",
    "CHANGELOG.md": "integration.layout",
}


def select(catalog, names=(), files=()):
    """Return unique selected checks, explicit next steps and uncovered paths."""
    groups = {"unit": {name for name, check in catalog.items() if check.unit}}
    for name in groups["unit"]:
        groups.setdefault(name.split(".")[0], set()).add(name)

    def expand(name):
        if unavailable(name):
            raise ValueError(f"Check {name!r} requires the optional Studio component")
        if name in groups:
            return groups[name]
        if name not in catalog:
            raise ValueError(f"Unknown check {name!r}. See python -m tests --list")
        return {name}

    selected = set()
    suggested = set()
    unmatched = []
    for name in names:
        selected.update(expand(name))
    if files:
        selected.update(expand("integration.layout"))
        for path in files:
            matches = {name for name, check in catalog.items() if check.source == path}
            for prefix, targets in AREAS.items():
                if path == prefix.rstrip("/") or path.startswith(prefix):
                    for name in targets.split():
                        if not unavailable(name):
                            matches.update(expand(name))
            for project in REPLAYS:
                if path == project or path.startswith(project + "/"):
                    matches.add("replay." + Path(project).name)
            if not matches:
                unmatched.append(path)
            selected.update(matches & groups["unit"])
            suggested.update(matches - groups["unit"])
    if unmatched or not selected:
        selected.update(groups["unit"])
    return selected, suggested - selected, unmatched
