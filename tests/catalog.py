"""Discover unit tests and describe opt-in checks that need no historical releases."""

import ast
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re

from toolchain.paths import ROOT
from toolchain.workspace.locations import linked
from toolchain.workspace.workspace import redirected


@dataclass(frozen=True)
class Check:
    name: str
    source: str
    needs: str = "python"
    args: tuple = ()

    @property
    def unit(self):
        return self.needs == "python"


def source_file(path):
    return path.is_file() and path.resolve() == path and not redirected(path.lstat())


def source_glob(root, pattern):
    # A multi-level glob can enter a Windows junction before we see the result.
    part, _, rest = pattern.partition("/")
    for path in root.glob(part):
        if rest:
            if not linked(path) and path.is_dir():
                yield from source_glob(path, rest)
        elif source_file(path):
            yield path


def bundled_tests():
    # Do not follow a junction from a sample into somebody's private game library.
    for base in ("examples", "templates", "tests/fixtures"):
        root = ROOT / base
        if root.resolve() != root:
            continue
        for project in sorted(root.glob("*")):
            if linked(project) or not project.is_dir():
                continue
            folder = project / "tests"
            if not linked(folder) and folder.is_dir():
                yield folder


# Match the CLI's default test suite. Nested visual scripts have different drivers.
REPLAYS = {
    folder.parent.relative_to(ROOT).as_posix(): "replay." + folder.parent.name
    for folder in bundled_tests()
    if source_file(folder.parent / "game.json") and any(map(source_file, folder.glob("*.json")))
}


# Source archives can be used before installing the independent Studio component.
STUDIO = (ROOT / "apps/studio").is_dir()
STUDIO_SCENES = (
    "staging",
    "materials",
    "atelier",
    "rooms",
    "illumination",
    "refresh",
    "motion",
    "sequence",
    "controllers",
    "collision",
)
STUDIO_CHECKS = {
    "studio",
    "studio_native",
    "studio_prefabs",
    "studio_partition",
    "studio_scatter",
    "studio_indirect",
    "studio_terrain",
    "studio_joints",
    "studio_actor",
    "studio_assets",
    *STUDIO_SCENES,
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
    if not STUDIO and name.partition(".")[0] in STUDIO_CHECKS:
        return "the optional Studio component"
    if name == "tooling" and (ROOT / "Studio.json").is_file():
        return "the original Source tree with its Studio sources"


def checks(work: Path, reports: Path, jobs: int, base="HEAD"):
    origins = {}
    for check in all_checks(work, reports, jobs, base):
        if unavailable(check.name):
            continue
        origin = check.args[0] if check.name.startswith("replay.") else check.source
        if check.name in origins:
            raise ValueError(f"Ambiguous check ID {check.name}: {origins[check.name]} and {origin}")
        origins[check.name] = origin
        yield check


def plan(catalog, selected):
    """Keep per-module CLI logs, including when tooling needs the same suite."""
    cli = {name for name in catalog if name.startswith("cli.")}
    combined = "tooling" in selected and bool(cli & selected)
    if combined:
        selected = selected | cli
    for name, check in catalog.items():
        if name not in selected:
            continue
        if combined and name == "tooling":
            check = replace(check, args=(*check.args, "--art-only"))
        elif combined and name in cli:
            check = replace(check, args=("--require-all",))
        yield check


def all_checks(work, reports, jobs, base):
    # Keep discovery side-effect free, including on a machine without optional packages.
    for pattern in ("tests/*/test_*.py", "apps/studio/tests/test_*.py"):
        for file in sorted(source_glob(ROOT, pattern)):
            group = "studio" if file.parent.name == "tests" else file.parent.name
            name = group + "." + file.stem.removeprefix("test_")
            yield Check(name, file.relative_to(ROOT).as_posix())

    parallel = ("--jobs", str(jobs))
    yield Check("style", "tests/style.py", "git+lint", ("--base", base))
    yield Check("tooling", "tests/integration/tooling.py", "python+art", ("--reports", reports / "tooling"))
    yield Check("core", "ifscape.py", "windows", ("build", "templates/2d", "--tests", "--json", *parallel))
    yield Check("input_tracks", "tests/regression/input_tracks.py", "both", ("--work", work / "input_tracks", *parallel))
    yield Check(
        "cooked_textures",
        "tests/visual/cooked_textures.py",
        "windows+art",
        ("--work", work / "cooked_textures", "--reports", reports / "cooked_textures", *parallel),
    )
    yield Check(
        "instances",
        "tests/regression/instances.py",
        "windows+art",
        ("--work", work / "instances", "--reports", reports / "instances", *parallel),
    )
    yield Check(
        "skinning",
        "tests/regression/skinning.py",
        "windows+art",
        ("--work", work / "skinning", "--reports", reports / "skinning", *parallel),
    )
    yield Check(
        "joints3d",
        "tests/regression/joints3d.py",
        "windows",
        ("--work", work / "joints3d", "--reports", reports / "joints3d", *parallel),
    )
    yield Check(
        "motion_matching",
        "tests/regression/motion_matching.py",
        "windows+art",
        ("--work", work / "motion_matching", "--reports", reports / "motion_matching", *parallel),
    )
    yield Check(
        "pose_trace",
        "tests/regression/pose_trace.py",
        "windows",
        ("--work", work / "pose_trace", "--reports", reports / "pose_trace", *parallel),
    )
    yield Check(
        "stairs3d",
        "tests/regression/stairs3d.py",
        "windows",
        ("--work", work / "stairs3d", "--reports", reports / "stairs3d", *parallel),
    )
    yield Check(
        "landing3d",
        "tests/regression/landing3d.py",
        "windows",
        ("--work", work / "landing3d", "--reports", reports / "landing3d", *parallel),
    )
    yield Check(
        "contact_pair3d",
        "tests/regression/contact_pair3d.py",
        "windows",
        ("--work", work / "contact_pair3d", "--reports", reports / "contact_pair3d", *parallel),
    )
    yield Check(
        "ragdoll3d",
        "tests/regression/ragdoll3d.py",
        "windows+art",
        ("--work", work / "ragdoll3d", "--reports", reports / "ragdoll3d", *parallel),
    )
    yield Check(
        "prefetch",
        "tests/regression/prefetch.py",
        "windows+art",
        ("--work", work / "prefetch", "--reports", reports / "prefetch", *parallel),
    )
    yield Check(
        "irradiance",
        "tests/visual/irradiance.py",
        "windows+art",
        ("--work", work / "irradiance", "--reports", reports / "irradiance", "--renderer", "d3d12", *parallel),
    )
    yield Check(
        "clouds",
        "tests/visual/clouds.py",
        "windows+art",
        ("--work", work / "clouds", "--reports", reports / "clouds", *parallel),
    )
    yield Check(
        "water",
        "tests/visual/water.py",
        "windows+art",
        ("--work", work / "water", "--reports", reports / "water", *parallel),
    )
    yield Check(
        "illustration",
        "tests/visual/illustration.py",
        "windows+art",
        ("--work", work / "illustration", "--reports", reports / "illustration", *parallel),
    )
    yield Check(
        "effects",
        "tests/visual/effects.py",
        "windows+art",
        ("--work", work / "effects", "--reports", reports / "effects", *parallel),
    )
    yield Check(
        "d3d12",
        "tests/visual/d3d12.py",
        "windows+art",
        ("--work", work / "d3d12", "--reports", reports / "d3d12", *parallel),
    )
    yield Check(
        "reflections",
        "tests/visual/reflections.py",
        "windows+art",
        ("--work", work / "reflections", "--reports", reports / "reflections", *parallel),
    )
    yield Check(
        "horizon",
        "tests/visual/horizon.py",
        "windows+art",
        ("--work", work / "horizon", "--reports", reports / "horizon", *parallel),
    )
    yield Check(
        "temporal",
        "tests/visual/temporal.py",
        "windows+art",
        ("--work", work / "temporal", "--reports", reports / "temporal", *parallel),
    )
    yield Check(
        "terrain",
        "tests/visual/terrain.py",
        "windows+art",
        ("--work", work / "terrain", "--reports", reports / "terrain", *parallel),
    )
    yield Check(
        "point_shadows",
        "tests/visual/point_shadows.py",
        "windows+art",
        ("--work", work / "point_shadows", "--reports", reports / "point_shadows", *parallel),
    )
    yield Check(
        "shadow_refresh",
        "tests/visual/shadow_refresh.py",
        "windows",
        ("--work", work / "shadow_refresh", "--reports", reports / "shadow_refresh", *parallel),
    )
    yield Check(
        "native_lights",
        "tests/visual/native_lights.py",
        "windows",
        ("--work", work / "native_lights", "--reports", reports / "native_lights", *parallel),
    )
    yield Check(
        "native_session",
        "tests/regression/native_session.py",
        "windows+art",
        ("--work", work / "native_session", "--reports", reports / "native_session", "--d3d12-pick", *parallel),
    )
    yield Check(
        "web_bundle",
        "tests/regression/web_bundle.py",
        "web",
        ("--work", work / "web_bundle", "--reports", reports / "web_bundle", *parallel),
    )
    for project, name in REPLAYS.items():
        # Follow integration/acceptance.py for the original two cross-platform games.
        tolerance = ("--tolerance", "0.0001") if project in ("examples/tide", "examples/vale") else ()
        args = (project, "--reports", reports / name, *parallel, *tolerance)
        yield Check(name, "tests/integration/replays.py", "both", args)
    for name, script, game in (
        ("locations", "location_switch", "2d"),
        ("navigation", "navigation", "basic3d"),
        ("shortcuts", "shortcut_panel", "basic3d"),
    ):
        args = ("--project", f"templates/{game}", "--build-dir", work / game, "--reports", reports / name, *parallel)
        yield Check(name, f"apps/studio/tests/{script}.py", "web", args)
    for name in STUDIO_SCENES:
        args = ("--work", work / name, "--reports", reports / name, *parallel)
        target = "windows" if name == "materials" else "web"
        yield Check(name, f"apps/studio/tests/{name}.py", target, args)
    yield Check(
        "studio_native",
        "apps/studio/tests/native_player.py",
        "windows",
        ("--work", work / "studio_native", "--reports", reports / "studio_native", *parallel),
    )
    yield Check(
        "studio_prefabs",
        "apps/studio/tests/prefab_instances.py",
        "windows",
        ("--work", work / "studio_prefabs", "--reports", reports / "studio_prefabs", *parallel),
    )
    yield Check(
        "studio_partition",
        "apps/studio/tests/partition.py",
        "windows",
        ("--work", work / "studio_partition", "--reports", reports / "studio_partition", *parallel),
    )
    yield Check(
        "studio_scatter",
        "apps/studio/tests/scatter.py",
        "windows",
        ("--work", work / "studio_scatter", "--reports", reports / "studio_scatter", *parallel),
    )
    yield Check(
        "studio_indirect",
        "apps/studio/tests/indirect.py",
        "windows",
        ("--work", work / "studio_indirect", "--reports", reports / "studio_indirect", *parallel),
    )
    yield Check(
        "studio_terrain",
        "apps/studio/tests/terrain_editor.py",
        "windows",
        ("--work", work / "studio_terrain", "--reports", reports / "studio_terrain", *parallel),
    )
    yield Check(
        "studio_joints",
        "apps/studio/tests/joints_editor.py",
        "windows",
        ("--work", work / "studio_joints", "--reports", reports / "studio_joints", *parallel),
    )
    yield Check(
        "studio_actor",
        "apps/studio/tests/actor_editor.py",
        "windows",
        ("--work", work / "studio_actor", "--reports", reports / "studio_actor", *parallel),
    )
    yield Check(
        "studio_assets",
        "apps/studio/tests/asset_editor.py",
        "windows",
        ("--work", work / "studio_assets", "--reports", reports / "studio_assets", *parallel),
    )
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
        "tests/regression/audio_streams.py",
        "tests/regression/audio_rooms.py",
        "tests/regression/acoustic_scenes.py",
        "tests/regression/soundbank.py",
        "tests/regression/animation3d.py",
        "tests/regression/animation_residency.py",
        "tests/regression/build_identity.py",
        "tests/regression/navigation3d.py",
        "tests/regression/mesh3d.py",
        "tests/regression/model_nodes.py",
        "tests/regression/partition.py",
        "tests/regression/residency.py",
        "tests/regression/prefabs.py",
        "tests/integration/scripting.py",
        "tests/visual/platform2d_render.py",
        "tests/visual/probes.py",
        "tests/visual/grading.py",
        "tests/visual/spotlights.py",
        "tests/visual/mist.py",
        "tests/visual/player_keys.py",
        "apps/studio/tests/audio_changes.py",
        "apps/studio/tests/regions.py",
        "apps/studio/tests/preview.py",
    ):
        name = Path(script).stem
        args = ("--work", work / name, "--reports", reports / name, *parallel)
        yield Check(name, script, "web" if name == "preview" else "both", args)


def search_source(path, query):
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = {number for number, line in enumerate(text.splitlines(), 1) if query in line.casefold()}
    cases = []
    about = ""
    if path.suffix == ".py":
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError:
            # During edits even an incomplete module should be findable by path or content.
            tree = ast.Module(body=[], type_ignores=[])
        about = (ast.get_docstring(tree) or "").partition("\n")[0]
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef):
                continue
            for method in cls.body:
                if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or not method.name.startswith(
                    "test_"
                ):
                    continue
                name = f"{cls.name}.{method.name}"
                if query in name.casefold() or not lines.isdisjoint(range(method.lineno, method.end_lineno + 1)):
                    cases.append(name)
    elif path.suffix == ".cpp":
        # The core test functions have a closing brace in the first column.
        for block in re.finditer(r"^void (\w+Tests)\(.*?^}", text, re.MULTILINE | re.DOTALL):
            if query in block[0].casefold():
                cases.append(block[1])
    return about, cases, min(lines, default=None)


def find(catalog, query):
    """Search existing checks, standalone scripts, helpers and replays without importing them."""
    sources = {"engine/tests/core_tests.cpp": ["core"]}
    for check in catalog.values():
        sources.setdefault(check.source, []).append(check.name)
    for folder in bundled_tests():
        suite = REPLAYS.get(folder.parent.relative_to(ROOT).as_posix())
        for base, dirs, files in os.walk(folder):
            here = Path(base)
            dirs[:] = [name for name in dirs if not linked(here / name)]
            for filename in files:
                path = here / filename
                if path.suffix in (".py", ".json"):
                    default_case = here == folder and path.suffix == ".json"
                    sources[path.relative_to(ROOT).as_posix()] = [suite] if default_case and suite else []
    for pattern in (
        "tests/*.py",
        "tests/*/*.py",
        "tests/*/*.ps1",
        "tests/fixtures/*.cpp",
        "tests/fixtures/*.html",
        "tests/fixtures/*/src/*.cpp",
        "apps/studio/tests/*.py",
        "scripts/test_probe.py",
        "engine/tests/*.cpp",
    ):
        for path in source_glob(ROOT, pattern):
            sources.setdefault(path.relative_to(ROOT).as_posix(), [])

    query = query.casefold()
    for source, names in sorted(sources.items()):
        path = ROOT / source
        if not source_file(path):
            # Keep the rest searchable during moves. integration.checks flags stale entries.
            continue
        about, cases, line = search_source(path, query)
        if line or cases or any(query in value.casefold() for value in (source, about, *names)):
            yield {"source": source, "checks": names, "about": about, "cases": cases, "line": line}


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
    "tests/support/workspace.py": "cli.locations cli.hub cli.workspace cli.sessions cli.live integration.checks",
    "tests/support/feedback.py": "cli.feedback cli.locations",
    "tests/support/cli.py": (
        "cli.projects cli.locations cli.compare templates scripting tutorial audio_balance trace_coverage "
        "build_cache build_identity navigation3d"
    ),
    "ifscape.py": "cli templates",
    "toolchain/paths.py": "unit core templates",
    "toolchain/workspace/": "cli.locations cli.hub cli.workspace cli.projects cli.sessions studio.active_paths locations",
    "apps/hub/": "cli.hub cli.workspace cli.budget cli.sessions cli.studio_export",
    "apps/cli/": "cli templates",
    "apps/studio/": "studio cli.studio_export preview",
    "apps/studio/frontend/sound.js": "cli.replay_preview audio_changes audio_balance audio_rooms music_fades acoustic_scenes",
    "apps/studio/frontend/ui.js": "cli.replay_preview audio_changes locations",
    "apps/studio/frontend/shortcut": "shortcuts navigation",
    "apps/studio/frontend/panels.js": "locations studio_assets",
    "apps/studio/frontend/lighting.js": "illumination staging sequence studio_partition studio_indirect studio_assets",
    "apps/studio/frontend/live-field.js": "studio_indirect",
    "apps/studio/frontend/probe-markers.js": "studio_indirect",
    "apps/studio/frontend/resolution.js": "studio_indirect studio_partition",
    "apps/studio/frontend/caustics.js": "studio_indirect",
    "apps/studio/frontend/caustic-volume.js": "studio_indirect",
    "apps/studio/frontend/irradiance.js": "studio_indirect",
    "apps/studio/frontend/reflections.js": "studio_indirect",
    "apps/studio/tests/indirect.py": "studio_indirect",
    "apps/studio/tests/studio_caustics.py": "studio_indirect",
    "apps/studio/tests/studio_follow.py": "studio_indirect",
    "apps/studio/tests/studio_probes.py": "studio_indirect",
    "apps/studio/tests/studio_reflections.py": "studio_indirect",
    "apps/studio/tests/studio_resolution.py": "studio_indirect",
    "apps/studio/lighting_compare.py": "studio_indirect",
    "apps/studio/tests/test_lighting_compare.py": "studio_indirect",
    "apps/studio/image_pair.py": "materials studio_indirect",
    "apps/studio/material_compare.py": "materials",
    "apps/studio/tests/test_irradiance.py": "studio_indirect",
    "apps/studio/asset_source.py": "studio_scatter studio_indirect",
    "apps/studio/frontend/grading.js": "studio_partition studio_indirect",
    "apps/studio/frontend/mirror.js": "illumination",
    "apps/studio/frontend/trial.js": "staging illumination materials motion sequence collision studio_partition studio_joints",
    "apps/studio/frontend/collision": "collision",
    "apps/studio/frontend/focus": "motion sequence",
    "apps/studio/frontend/guides.js": "collision staging studio_joints studio_assets",
    "apps/studio/frontend/joint": "studio_joints",
    "apps/studio/frontend/sequence": "motion sequence",
    "apps/studio/frontend/controller": "controllers",
    "apps/studio/frontend/trial-player.js": "motion controllers",
    "apps/studio/frontend/review.js": "controllers",
    "apps/studio/frontend/motion": "motion studio_assets",
    "apps/studio/socket_frames.py": "motion studio_assets",
    "apps/studio/frontend/resources.js": "refresh sequence controllers studio_scatter studio_assets studio_actor",
    "apps/studio/frontend/asset-": "studio_assets",
    "apps/studio/asset_desk.py": "studio_assets",
    "apps/studio/asset_import.py": "studio_assets",
    "apps/studio/fbx_": "studio_assets",
    "apps/studio/tests/test_fbx_import.py": "studio_assets",
    "apps/studio/actor": "studio.actors studio.actor_play cli.actor studio_actor",
    "apps/studio/frontend/actor-play.js": "studio.actor_play studio_actor",
    "apps/studio/tests/test_actor_play.py": "studio.actor_play studio_actor",
    "apps/studio/tests/actor_editor.py": "studio_actor",
    "apps/studio/cloth.py": "studio.cloth studio_actor",
    "apps/studio/tests/test_cloth.py": "studio.cloth studio_actor",
    "apps/studio/tests/cloth_editor.py": "studio_actor",
    "apps/studio/frontend/cloth": "studio_actor",
    "apps/studio/frontend/motion-prop.js": "studio_actor studio_assets",
    "apps/studio/frontend/motion-grip.js": "studio_actor studio.outfit staging",
    "apps/studio/frontend/motion-outfit.js": "studio_actor studio.outfit",
    "apps/studio/tests/test_outfit.py": "studio.outfit studio_actor",
    "apps/studio/outfit.py": "studio.outfit studio_actor",
    "apps/studio/outfit_body.py": "studio.outfit studio_actor",
    "apps/studio/frontend/asset-actor.js": "studio.actors studio_actor",
    "apps/studio/tests/test_asset_import.py": "studio_assets",
    "apps/studio/tests/asset_": "studio_assets",
    "apps/studio/tests/test_asset_desk.py": "studio_assets",
    "apps/studio/thumbnail": "studio_assets",
    "apps/studio/tests/test_thumbnails.py": "studio_assets",
    "apps/studio/frontend/thumbnails.js": "studio_assets",
    "apps/studio/frontend/model-swap.js": "studio_assets",
    "apps/studio/model_swap.py": "studio_assets",
    "apps/studio/tests/model_swap_editor.py": "studio_assets",
    "apps/studio/frontend/move-in-view.js": "studio_assets",
    "apps/studio/frontend/place-in-view.js": "studio_assets",
    "apps/studio/frontend/placement-frame.js": "studio_assets",
    "apps/studio/frontend/overhead": "studio_assets",
    "apps/studio/frontend/stage.css": "staging studio_assets",
    "apps/studio/tests/move_in_view.py": "studio_assets",
    "apps/studio/frontend/parenting.js": "studio_assets",
    "apps/studio/parenting.py": "studio_assets",
    "apps/studio/tests/arrange_hierarchy.py": "studio_assets",
    "apps/studio/frontend/light-aim.js": "studio_assets",
    "apps/studio/frontend/light-rig.js": "studio_assets",
    "apps/studio/tests/aim_light.py": "studio_assets",
    "apps/studio/frontend/staging.js": "staging studio_assets",
    "apps/studio/tests/test_model_swap.py": "studio_assets",
    "apps/studio/frontend/player.js": "refresh rooms",
    "apps/studio/frontend/native-player.js": "studio_native studio_assets",
    "apps/studio/native.py": "studio_native studio_scatter studio_assets",
    "apps/studio/preview_entities.py": "studio_native native_session",
    "apps/studio/tests/hierarchy.py": "studio_native",
    "toolchain/sessions/player.py": "studio_native cli.live native_session",
    "apps/studio/frontend/material": "materials",
    "apps/studio/frontend/surface.js": "materials",
    "apps/studio/frontend/texture-desk.js": "materials",
    "apps/studio/material_reader.py": "materials",
    "apps/studio/textures.py": "materials",
    "apps/studio/tests/test_textures.py": "materials",
    "apps/studio/tests/finishes.py": "materials",
    "apps/studio/frontend/scene": "staging rooms collision studio_assets",
    "apps/studio/frontend/catalog.js": "atelier illumination motion studio_assets",
    "apps/studio/frontend/opening-motion.js": "motion studio_assets",
    "apps/studio/frontend/catalog.css": "studio_assets",
    "apps/studio/frontend/array": "studio_partition",
    "apps/studio/frontend/composition.js": "atelier studio_partition studio_scatter studio_joints",
    "apps/studio/frontend/scatter.js": "studio_scatter studio_terrain",
    "apps/studio/frontend/brush-": "studio_scatter studio_terrain",
    "apps/studio/frontend/instance-bounds.js": "studio_scatter studio_assets",
    "apps/studio/instance_": "studio_scatter",
    "apps/studio/tests/test_instance_bake.py": "studio_scatter",
    "apps/studio/tests/test_instance_bounds.py": "studio_scatter",
    "apps/studio/arrays.py": "studio_partition studio_scatter",
    "apps/studio/scatter.py": "studio_scatter studio_terrain",
    "apps/studio/surface.py": "studio_scatter",
    "apps/studio/tests/scatter": "studio_scatter",
    "apps/studio/tests/test_scatter.py": "studio_scatter",
    "apps/studio/frontend/placement.js": "atelier studio_assets",
    "apps/studio/scenes.py": "rooms studio_partition",
    "apps/studio/partitions.py": "studio_partition",
    "apps/studio/frontend/partition": "studio_partition",
    "apps/studio/frontend/partition-map.js": "studio_partition studio_terrain studio_assets",
    "apps/studio/frontend/terrain": "studio_terrain",
    "apps/studio/terrain": "studio_terrain",
    "apps/studio/tests/terrain": "studio_terrain",
    "apps/studio/tests/test_terrain": "studio_terrain",
    "apps/studio/tests/partition.py": "studio_partition",
    "apps/studio/tests/grading.py": "studio_partition",
    "apps/studio/tests/test_grading.py": "studio_partition studio_indirect",
    "toolchain/projects/partition.py": "cli.partition partition studio_partition",
    "apps/studio/lighting.py": "illumination studio_partition studio_indirect",
    "apps/studio/resources.py": "refresh sequence controllers studio_scatter studio_assets",
    "apps/studio/sequences.py": "sequence",
    "apps/studio/inputs.py": "controllers",
    "apps/studio/track_assets.py": "sequence controllers",
    "apps/studio/service.py": "refresh",
    "apps/studio/session.py": "refresh rooms sequence collision controllers studio_scatter studio_assets",
    "apps/studio/instances.py": "studio_prefabs",
    "apps/studio/composition.py": "atelier collision studio_prefabs studio_partition studio_scatter studio_joints studio_assets",
    "apps/studio/joints.py": "studio_joints",
    "apps/studio/joint_transform.py": "studio_joints",
    "apps/studio/tests/joint": "studio_joints",
    "apps/studio/tests/test_joints.py": "studio_joints",
    "apps/studio/collision.py": "collision",
    "apps/studio/collision_mesh.py": "collision studio_scatter",
    "engine/src/playtest/observe.cpp": "staging materials atelier illumination motion sequence controllers",
    "engine/src/playtest/session.cpp": "native_session",
    "engine/src/scene/attachments.cpp": "native_session studio_assets",
    "tests/regression/attachments.py": "native_session",
    "tests/visual/d3d12_pick.py": "native_session",
    "engine/src/rendering/dx12/pick": "native_session",
    "engine/src/rendering/dx12/shaders/pick": "native_session",
    "engine/src/rendering/pick": "native_session",
    "engine/src/rendering/frame_data": "native_session",
    "engine/src/rendering/frame_timer.hpp": "cli.frame_profile core",
    "engine/src/replay/frame_report.hpp": "cli.frame_profile core",
    "toolchain/inspection/frame_profile": "cli.frame_profile",
    "toolchain/inspection/pose.py": "cli.pose pose_trace",
    "engine/src/replay/pose_trace": "cli.pose pose_trace",
    "tests/regression/limb_pivots.py": "pose_trace",
    "engine/src/animation/foot_contact.hpp": "core pose_trace motion_matching",
    "engine/src/scene/surface_status.hpp": "core pose_trace motion_matching mesh3d",
    "engine/src/replay/step_trace": "cli.pose pose_trace",
    "docs/pose_trace.md": "cli.pose pose_trace",
    "engine/src/platform/live.hpp": "native_session cli.live",
    "engine/src/platform/preview_entities.hpp": "native_session studio_native",
    "engine/src/playtest/sequence.hpp": "sequence",
    "engine/src/scene/sequence3d.cpp": "sequence",
    "toolchain/build/build.py": "sequence controllers studio_scatter web_bundle cli.staging cli.compiler_retry",
    "toolchain/build/diagnostics.py": "cli.compiler_retry",
    "toolchain/build/retry.py": "cli.compiler_retry",
    "engine/Player.cmake": "cli.compiler_retry templates",
    "toolchain/build/content.py": "cli.staging cli.distribution",
    "engine/web/bundle.js": "web_bundle",
    "engine/src/playtest/motion.hpp": "motion",
    "engine/src/animation/": "motion",
    "engine/src/animation/animation3d.cpp": "animation3d contact_pair3d",
    "engine/src/animation/limb.hpp": "core pose_trace contact_pair3d motion_matching",
    "engine/src/animation/constraints.cpp": "core pose_trace contact_pair3d motion_matching",
    "engine/src/animation/motion_warp3d.cpp": "core animation3d",
    "engine/include/ifscape/motion_warp3d.hpp": "core animation3d",
    "engine/src/physics/buoyancy3d.cpp": "core",
    "engine/include/ifscape/buoyancy3d.hpp": "core",
    "engine/tests/buoyancy3d.hpp": "core",
    "docs/buoyancy3d.md": "core",
    "engine/tests/motion_warp_tests.hpp": "core animation3d",
    "docs/motion_warp3d.md": "core animation3d",
    "engine/src/animation/footing3d.cpp": "core replay.locomotion motion_matching landing3d stairs3d pose_trace",
    "engine/include/ifscape/footing3d.hpp": "core replay.locomotion motion_matching landing3d stairs3d pose_trace",
    "engine/src/animation/reaction3d.cpp": "core",
    "engine/include/ifscape/reaction3d.hpp": "core",
    "engine/tests/reaction_tests.hpp": "core animation3d",
    "docs/reaction3d.md": "core",
    "engine/src/animation/ragdoll": "core ragdoll3d",
    "engine/include/ifscape/ragdoll3d.hpp": "core ragdoll3d",
    "engine/tests/ragdoll_tests.hpp": "core ragdoll3d",
    "docs/ragdoll3d.md": "core ragdoll3d cli.ragdoll",
    "toolchain/assets/ragdoll": "cli.ragdoll cli.actor ragdoll3d",
    "toolchain/assets/skin_pose.py": "cli.ragdoll cli.actor cli.lod",
    "toolchain/assets/actor": "cli.actor ragdoll3d studio.actors pose_trace",
    "docs/actor.md": "cli.actor ragdoll3d",
    "engine/src/animation/contact_fit3d.cpp": "core animation3d contact_pair3d",
    "engine/src/animation/contact_space.hpp": "core animation3d contact_pair3d",
    "engine/src/animation/contact_pair3d.cpp": "core contact_pair3d",
    "engine/include/ifscape/contact_fit3d.hpp": "core animation3d contact_pair3d",
    "engine/tests/contact_fit_tests.hpp": "core contact_pair3d",
    "docs/contact_fit3d.md": "core contact_pair3d",
    "tests/fixtures/motion/handoff.lua": "contact_pair3d",
    "tests/fixtures/motion/approach.lua": "contact_pair3d",
    "engine/tests/foot_lock_tests.hpp": "core replay.locomotion",
    "docs/footing3d.md": "core replay.locomotion motion_matching stairs3d",
    "engine/src/animation/document.cpp": "core animation3d animation_residency model_nodes",
    "engine/src/animation/clip_library.cpp": "core animation_residency skinning prefetch",
    "engine/src/animation/rig.hpp": "core animation3d animation_residency skinning",
    "engine/src/assets/assets.cpp": "core residency animation_residency prefetch",
    "engine/src/assets/assets.hpp": "core residency animation_residency prefetch",
    "engine/src/assets/prefetch": "prefetch residency",
    "engine/src/rendering/texture_stream": "prefetch residency",
    "engine/src/rendering/instances": "instances cli.instances",
    "engine/src/rendering/pose_pool": "core skinning",
    "engine/src/rendering/temporal": "skinning temporal",
    "engine/src/rendering/reflections": "reflections",
    "engine/shaders/reflection": "reflections",
    "engine/src/rendering/irradiance": "irradiance cli.irradiance",
    "engine/src/rendering/cube.hpp": "point_shadows irradiance probes",
    "engine/src/rendering/projectors.cpp": "point_shadows shadow_refresh spotlights",
    "engine/src/rendering/shadow_cache": "point_shadows shadow_refresh",
    "engine/shaders/project.glsl": "point_shadows spotlights",
    "engine/src/rendering/bake_field.cpp": "irradiance",
    "tests/visual/live_field.py": "irradiance",
    "engine/src/rendering/dx12/live_field": "irradiance",
    "engine/src/rendering/dx12/transport": "irradiance",
    "engine/src/rendering/dx12/shaders/transport": "irradiance",
    "engine/src/rendering/dx12/shaders/field.hlsli": "irradiance",
    "engine/shaders/irradiance.glsl": "irradiance",
    "toolchain/assets/irradiance": "irradiance cli.irradiance studio_indirect",
    "toolchain/assets/capture.py": "irradiance cli.irradiance probes",
    "toolchain/assets/instances": "instances cli.instances",
    "toolchain/assets/batch.py": "cli.batch cli.instances",
    "toolchain/assets/lod": "cli.lod skinning",
    "toolchain/assets/publish.py": "cli.terrain cli.batch studio_assets",
    "toolchain/assets/relocate": "cli.asset_move studio_assets",
    "toolchain/assets/relocate_fbx.py": "cli.fbx_batch",
    "toolchain/assets/fbx_batch.py": "cli.asset_move",
    "toolchain/assets/fbx_register.py": "cli.guide",
    "toolchain/assets/dependencies.py": "cli.audit cli.asset_move studio_assets",
    "toolchain/assets/audit.py": "cli.audit cli.fbx_batch studio_assets",
    "toolchain/assets/import_audit.py": "cli.audit cli.fbx_batch cli.guide",
    "toolchain/build/package.py": "cli.fbx_batch",
    "toolchain/assets/terrain": "cli.terrain terrain studio_terrain",
    "engine/shaders/terrain.glsl": "terrain",
    "docs/terrain.md": "cli.terrain terrain",
    "docs/instances.md": "instances cli.instances",
    "engine/src/rendering/grading": "cli.look grading",
    "engine/shaders/grading.glsl": "cli.look grading",
    "toolchain/assets/look.py": "cli.look grading",
    "engine/tests/clip_library.hpp": "core animation_residency",
    "engine/src/animation/animation_graph3d.cpp": "core animation3d",
    "engine/src/animation/inertial.cpp": "core animation3d",
    "engine/src/animation/inertia3d.cpp": "core animation3d",
    "engine/src/animation/inertia3d.hpp": "core animation3d",
    "engine/src/animation/spring": "core animation3d",
    "engine/src/animation/rigid_rig": "core cli.pmx animation3d",
    "engine/include/ifscape/spring3d.hpp": "core animation3d",
    "engine/src/physics/articulation": "core cli.pmx animation3d",
    "engine/src/physics/pose_stream.hpp": "core animation3d",
    "engine/src/physics/fabric/": "core animation3d",
    "toolchain/assets/pmx_physics.py": "cli.pmx core",
    "engine/src/physics/particle_contacts.hpp": "core mesh3d",
    "engine/tests/garment_tests.hpp": "core",
    "engine/tests/spring_tests.hpp": "core",
    "third_party/jolt/": "core animation3d joints3d mesh3d",
    "third_party/motion-matching/": "core animation3d",
    "engine/include/ifscape/inertia3d.hpp": "core animation3d",
    "engine/src/animation/graph": "core animation3d",
    "engine/src/animation/linear_keys": "core animation3d replay.locomotion",
    "engine/tests/linear_keys.hpp": "core animation3d",
    "engine/include/ifscape/animation_graph3d.hpp": "core animation3d",
    "engine/tests/animation_graph_tests.hpp": "core animation3d",
    "engine/tests/inertial_tests.hpp": "core animation3d",
    "docs/animation_graph3d.md": "core animation3d",
    "engine/src/animation/root_motion": "core animation3d cli.root_motion",
    "engine/include/ifscape/animation3d.hpp": "animation3d contact_pair3d",
    "engine/shaders/world.vert": "animation3d instances skinning temporal",
    "engine/tests/animation3d.hpp": "animation3d",
    "toolchain/assets/root_motion.py": "animation3d cli.root_motion",
    "toolchain/assets/root_bake.py": "animation3d cli.root_motion",
    "toolchain/assets/gait": "animation3d cli.gait cli.actor cli.retarget_plan cli.motion_index",
    "toolchain/assets/motion_index": "cli.motion_index motion_matching",
    "toolchain/assets/motion_actor": "cli.motion_index cli.actor motion_matching pose_trace",
    "toolchain/assets/motion_features": "cli.motion_index motion_matching pose_trace",
    "engine/include/ifscape/motion_matching3d.hpp": "core motion_matching",
    "engine/src/animation/motion_": "core motion_matching",
    "engine/tests/motion_matching_tests.hpp": "core motion_matching",
    "tests/fixtures/motion/matching.lua": "motion_matching",
    "templates/locomotion/art/ual1.motion-index.json": "motion_matching",
    "templates/locomotion/art/motion-index.json": "cli.motion_index motion_matching",
    "templates/locomotion/assets/": "landing3d ragdoll3d stairs3d pose_trace",
    "templates/locomotion/assets/scripts/handoff.lua": "contact_pair3d",
    "templates/locomotion/assets/actor.prefab.json": "contact_pair3d",
    "templates/locomotion/scenes/main.json": "ragdoll3d",
    "templates/locomotion/game.json": "ragdoll3d",
    "docs/motion_matching3d.md": "core cli.motion_index motion_matching",
    "toolchain/assets/retarget": "cli.retarget cli.retarget_plan cli.ragdoll",
    "toolchain/assets/retarget_io.py": "cli.root_motion cli.retarget cli.gait cli.retarget_plan",
    "toolchain/assets/retarget_pose.py": "cli.root_motion cli.retarget cli.gait cli.retarget_plan",
    "docs/retarget": "cli.retarget cli.retarget_plan",
    "toolchain/assets/models.py": "cli.root_motion cli.dcc cli.model_cache cli.model_bindings",
    "toolchain/assets/model_bindings.py": "cli.model_bindings cli.fbx_batch studio_assets",
    "toolchain/assets/fbx_changes.py": "cli.model_bindings",
    "toolchain/projects/validate.py": "cli.model_cache cli.model_bindings",
    "toolchain/assets/blender": "cli.dcc cli.fbx cli.fbx_batch studio_assets",
    "toolchain/assets/fbx": "cli.fbx cli.fbx_batch studio_assets",
    "toolchain/assets/preflight": "cli.dcc cli.fbx cli.fbx_batch cli.retarget",
    "tests/fixtures/dcc/": "cli.dcc cli.fbx",
    "docs/blender.md": "cli.dcc cli.fbx cli.fbx_batch cli.guide",
    "docs/animation3d.md": "animation3d contact_pair3d cli.root_motion cli.gait",
    "templates/locomotion/assets/models/actor.glb": (
        "animation3d animation_residency motion_matching cli.root_motion cli.gait cli.retarget "
        "cli.retarget_plan cli.ragdoll cli.lod skinning contact_pair3d"
    ),
    "templates/locomotion/assets/gait.motion.json": "cli.gait",
    "apps/studio/frontend/docks.js": "navigation locations audio_changes",
    "apps/studio/tests/browser.py": "navigation locations audio_changes shortcuts regions preview",
    "toolchain/projects/": "cli.projects cli.scripts cli.workspace cli.locations templates",
    "toolchain/assets/": "cli.art cli.audit cli.ibl tutorial probes",
    "toolchain/build/": "cli.staging cli.distribution build_identity build_cache",
    "toolchain/sessions/": "cli.sessions cli.live cli.live_status cli.budget cli.capture_guard",
    "toolchain/inspection/": "cli.compare cli.paired_reports cli.feedback cli.intervals cli.timing cli.motion trace_coverage",
    "CMakeLists.txt": "cli.staging core build_identity build_cache",
    "engine/": "core runtime_edges",
    "engine/include/": "cli.projects cli.timing replay.platform2d replay.3d",
    "engine/src/physics/plane": "core cli.timing replay.platform2d replay.platformer",
    "engine/src/physics/platform2d": "core cli.timing replay.platform2d replay.platformer",
    "engine/src/physics/physics": "core cli.timing replay.platform2d replay.platformer replay.3d",
    "engine/src/physics/jolt": "core animation3d mesh3d joints3d",
    "engine/src/physics/Jolt.cmake": "core animation3d mesh3d joints3d",
    "engine/src/physics/character3d.cpp": "core navigation3d mesh3d",
    "engine/tests/character3d.hpp": "core",
    "engine/include/ifscape/character3d.hpp": "core navigation3d mesh3d",
    "docs/character3d.md": "core",
    "engine/src/physics/mesh3d.cpp": "mesh3d",
    "engine/src/physics/joints3d": "core cli.joints3d joints3d",
    "engine/src/scene/joints3d": "core cli.joints3d joints3d",
    "toolchain/projects/joints3d": "cli.joints3d joints3d",
    "engine/src/physics/surface3d.cpp": "core mesh3d",
    "engine/src/physics/space.": "core mesh3d joints3d ragdoll3d",
    "engine/src/physics/dynamics3d.cpp": "core joints3d",
    "engine/src/physics/collision3d.cpp": "core mesh3d navigation3d",
    "engine/src/physics/capsule_motion.cpp": "core mesh3d",
    "engine/src/physics/contact_roots.hpp": "core mesh3d",
    "engine/src/physics/rotation3d.hpp": "core joints3d ragdoll3d",
    "engine/src/physics/terrain": "core terrain mesh3d",
    "engine/tests/collision3d.hpp": "core",
    "engine/tests/dynamics3d.hpp": "core",
    "engine/tests/joints3d.hpp": "core joints3d",
    "docs/dynamics3d.md": "core joints3d",
    "docs/mesh3d.md": "core mesh3d",
    "engine/tests/mesh3d.hpp": "mesh3d",
    "engine/src/animation/nodes.cpp": "core model_nodes cli.model_nodes",
    "engine/tests/model_nodes.hpp": "core model_nodes",
    "engine/src/rendering/pick.hpp": "model_nodes",
    "toolchain/assets/model_nodes.py": "cli.model_nodes model_nodes",
    "docs/model_nodes.md": "core model_nodes cli.model_nodes",
    "engine/include/ifscape/navigation3d.hpp": "navigation3d",
    "engine/src/navigation/": "navigation3d",
    "engine/src/scripting/navigation": "navigation3d",
    "engine/src/replay/replay.cpp": "navigation3d",
    "engine/tests/navigation3d.hpp": "navigation3d",
    "third_party/recastnavigation/": "core navigation3d",
    "toolchain/inspection/navigation.py": "cli.projects navigation3d",
    "toolchain/inspection/replay.py": "cli.projects cli.pose pose_trace navigation3d",
    "docs/navigation3d.md": "navigation3d",
    "engine/src/audio/": "cli.mix_audio cli.replay_preview audio_balance audio_streams audio_rooms music_fades audio_changes soundbank acoustic_scenes",
    "engine/include/ifscape/soundbank.hpp": "core soundbank",
    "engine/src/scripting/script_audio.cpp": "soundbank",
    "engine/src/runtime/input_track.cpp": "core input_tracks controllers",
    "engine/include/ifscape/input_track.hpp": "core input_tracks controllers",
    "engine/src/platform/web.cpp": "input_tracks controllers",
    "toolchain/projects/soundbank.py": "soundbank acoustic_scenes",
    "toolchain/projects/prefabs.py": "cli.prefabs prefabs cli.projects cli.study",
    "toolchain/assets/prefab.py": "cli.prefabs",
    "engine/src/scene/prefabs": "core cli.prefabs prefabs",
    "toolchain/projects/acoustics.py": "acoustic_scenes",
    "engine/web/acoustics.js": "audio_rooms audio_streams audio_balance music_fades acoustic_scenes",
    "engine/src/runtime/interaction.cpp": "core templates audio_rooms acoustic_scenes",
    "engine/include/ifscape/motion3d.hpp": "core templates",
    "engine/src/scene/motion3d.cpp": "core templates",
    "templates/3d/": "templates",
    "docs/pointer.md": "cli.guide templates",
    "engine/src/scripting/script.cpp": "audio_streams audio_rooms input_tracks acoustic_scenes",
    "engine/src/scene/world.cpp": "acoustic_scenes mesh3d",
    "engine/tests/acoustic_scenes.hpp": "core acoustic_scenes",
    "tests/fixtures/acoustic_scenes/": "acoustic_scenes",
    "engine/tests/audio_rooms.hpp": "core audio_rooms",
    "engine/tests/audio_streams.hpp": "audio_streams",
    "third_party/include/stb_vorbis.c": "core audio_streams",
    "tests/fixtures/media/pair.ogg": "core audio_streams",
    "docs/audio.md": "audio_streams audio_balance audio_rooms music_fades acoustic_scenes",
    "docs/acoustic-scenes.md": "acoustic_scenes",
    "engine/src/replay/": "cli.projects cli.timing trace_coverage paced_replay",
    "engine/src/scripting/": "cli.scripts scripting regions",
    "engine/src/rendering/": "platform2d_render replay.2d replay.3d probes spotlights native_lights shadow_refresh temporal mist skinning",
    "engine/shaders/": "platform2d_render probes spotlights native_lights mist",
    "tests/fixtures/platform2d/": "cli.replay_preview trace_coverage paced_replay platform2d_render regions",
    "tests/fixtures/media/": "cli.art cli.compare tutorial",
    "tests/fixtures/workshop/": "tutorial",
    "tests/fixtures/motion/": "cli.replay_preview preview audio_changes replay.motion",
    "tests/fixtures/runtime/": "runtime_edges",
    "tests/integration/project_parity.py": "cli.paired_reports replay.motion",
    "tests/integration/replays.py": "cli.paired_reports",
    "tests/integration/live_cycle.py": "cli.live cli.live_status",
    "tests/regression/build_identity.py": "cli.staging cli.feedback",
    "tests/regression/build_cache.py": "cli.staging performance",
    "tests/support/paired_reports.py": "cli.paired_reports replay.motion",
    "tests/support/studio_audio.py": "cli.replay_preview audio_changes audio_balance music_fades",
    "tests/regression/replay_preview.py": "cli.replay_preview",
    "tests/regression/music_fades.py": "cli.mix_audio cli.replay_preview",
    "tests/regression/audio_balance.py": "cli.mix_audio cli.replay_preview",
    "tests/performance/": "performance",
    "tests/e2e/current_players.py": "cli.distribution cli.evidence e2e.release_batch",
    "tests/e2e/retail_route.py": "cli.distribution cli.evidence",
    "tests/e2e/quality.py": "integration.checks cli.evidence e2e.release_batch",
    "tests/e2e/vale_evidence.py": "cli.vale_route",
    "tests/support/feedback_player.py": "cli.feedback cli.intervals cli.evidence",
    "tests/e2e/offline_handoff.py": "cli.feedback cli.intervals cli.evidence",
    "tests/e2e/offline.py": "integration.checks cli.studio_export cli.distribution e2e.release_batch",
    "tests/e2e/retail.py": "cli.vale_route cli.distribution",
    "tests/e2e/release_batch.py": "e2e.release_batch cli.distribution cli.evidence cli.studio_evidence",
    "scripts/devkit.py": "cli.devkit e2e.release_batch",
    "scripts/bootstrap.py": "cli.devkit e2e.release_batch",
    "scripts/wheels-cp314-win_amd64.json": "cli.devkit e2e.release_batch",
    "scripts/": "cli.distribution cli.evidence cli.studio_export cli.studio_evidence e2e.release_batch",
    "templates/": "cli.projects cli.scripts templates",
    "templates/2d/": "tooling locations",
    "templates/basic3d/": "navigation shortcuts",
    "examples/": "cli.projects",
    "examples/vale/": "cli.vale_route",
    "README.md": "integration.layout",
    "VISION.md": "integration.layout",
    "AGENTS.md": "integration.layout",
    "licenses/": "integration.layout cli.distribution cli.devkit",
}


def select(catalog, names=(), files=()):
    """Return unique selected checks, explicit next steps and uncovered paths."""
    groups = {"unit": {name for name, check in catalog.items() if check.unit}}
    for name in groups["unit"]:
        groups.setdefault(name.split(".")[0], set()).add(name)

    def expand(name):
        if reason := unavailable(name):
            raise ValueError(f"Check {name!r} requires {reason}")
        if name in groups:
            return groups[name]
        if name not in catalog:
            raise ValueError(f"Unknown check {name!r}. See python -m tests --list")
        return {name}

    selected = set()
    suggested = set()
    unmatched = []

    def spelling(path):
        return path.casefold() if os.name == "nt" else path

    for name in names:
        selected.update(expand(name))
    if files:
        selected.update(expand("integration.layout"))
        for original in files:
            path = spelling(original)
            matches = {name for name, check in catalog.items() if spelling(check.source) == path}
            for prefix, targets in AREAS.items():
                prefix = spelling(prefix)
                if path == prefix.rstrip("/") or path.startswith(prefix):
                    for name in targets.split():
                        if not unavailable(name):
                            matches.update(expand(name))
            for project, name in REPLAYS.items():
                project = spelling(project)
                if path == project or path.startswith(project + "/"):
                    matches.add(name)
            if not matches:
                unmatched.append(original)
            selected.update(matches & groups["unit"])
            suggested.update(matches - groups["unit"])
    if unmatched or not selected:
        selected.update(groups["unit"])
    return selected, suggested - selected, unmatched
