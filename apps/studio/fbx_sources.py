"""Project-local FBX discovery. Reading a source never starts Blender."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets

from toolchain.assets import blender
from toolchain.assets.relocate_paths import asset, portable
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy
from . import asset_desk, track_assets
from .document import entity_path, require

RECIPE_BYTES = 256 * 1024
IMAGE = (".png", ".jpg", ".jpeg")


def describe():
    return {
        "list": {"op": "resources.fbx", "args": {"query": "", "limit": 30}},
        "read": {"op": "resources.fbx", "args": {"file": "art/hero/hero.fbx"}},
        "registration": {"op": "resources.fbx", "args": {"file": "art/hero/hero.fbx.json", "register": True}},
        "plan": {
            "op": "resources.fbx",
            "args": {
                "file": "art/hero/hero.fbx",
                "output": "assets/models/hero.glb",
                "textures": {"BaseColor.png": "textures/coat.png"},
            },
        },
        "scope": "Read-only. Select an FBX or its JSON recipe under art/. Confirm conversion in the local Studio window.",
    }


def windows_roots():
    """Use the fixed Blender install names. Never look in PATH or the project."""
    import winreg

    for key, name in (
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion", "ProgramFilesDir"),
        (r"SOFTWARE\Valve\Steam", "InstallPath"),
        (r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as handle:
                raw, kind = winreg.QueryValueEx(handle, name)
            if kind != winreg.REG_SZ or not re.fullmatch(r"[A-Za-z]:[\\/].*", raw):
                continue
            root = Path(raw)
            if name == "InstallPath":
                yield root / "steamapps/common/Blender/blender.exe"
            else:
                directory = policy().guard(root / "Blender Foundation")
                if directory.is_dir():
                    releases = [
                        (tuple(map(int, match.groups())), candidate)
                        for candidate in directory.iterdir()
                        if (match := re.fullmatch(r"Blender (\d+)\.(\d+)", candidate.name)) and int(match[1]) >= 5
                    ]
                    for _, candidate in sorted(releases, reverse=True):
                        yield candidate / "blender.exe"
        except (OSError, Problem, ValueError):
            continue


def installed():
    if os.name != "nt":
        return None
    explicit = os.environ.get("IFSCAPE_BLENDER")
    for candidate in (Path(explicit),) if explicit else windows_roots():
        if not candidate.is_absolute() or not re.fullmatch("[A-Za-z]:", candidate.drive):
            continue
        try:
            binary = policy().guard(candidate)
            if binary.name.lower() == "blender.exe" and binary.is_file() and binary.resolve() == binary:
                return binary
        except (OSError, ValueError, Problem):
            continue
    return None


def safe_path(project, name, *, ext):
    require(
        portable(name).startswith("art/") and name.lower().endswith(ext) and len(name.encode("utf-8")) <= 260,
        "请选择工程 art/ 内的 FBX 或导入配方。",
        "bad_fbx_path",
    )
    policy().guard_project(project.path / name)
    path = track_assets.target(project, name, "fbx")
    require(not path.exists() or path.is_file() and path.stat().st_nlink == 1, "请使用独立的普通文件。", "linked_path")
    return path


def recipe_value(path):
    with path.open("rb") as stream:
        raw = stream.read(RECIPE_BYTES + 1)
    require(len(raw) <= RECIPE_BYTES, "FBX 配方须在 256 KiB 内。", "invalid_recipe")
    value = parse_object(raw, path.name)
    require(
        isinstance(value.get("source"), str) and value["source"].lower().endswith(".fbx"),
        "请选择 FBX 配方。工作台不会打开或执行 .blend。",
        "invalid_recipe",
    )
    return value


def listing(session, args):
    query = args.get("query", "")
    require(isinstance(query, str) and args.keys() <= {"query", "offset", "limit"}, "请指定来源路径或搜索词。")
    selection = asset_desk.page(args)
    terms = query.casefold().split()
    project = session.project
    items = []
    for name, path, stat in policy().project_files(project.path / "art"):
        if not name.lower().endswith((".fbx", ".json")) or not all(term in name.casefold() for term in terms):
            continue
        recipe = name.lower().endswith(".json")
        if recipe and not name.endswith(".fbx.json"):
            if stat.st_size > RECIPE_BYTES:
                continue
            try:
                recipe_value(safe_path(project, name, ext=".json"))
            except (OSError, Problem):
                continue
        items.append({"file": name, "recipe": recipe, "bytes": stat.st_size})
    items.sort(key=lambda item: (not item["recipe"], item["file"].casefold()))
    return {"revision": session.revision, "items": items[selection], "total": len(items)}


def images(project, recipe):
    rules = policy()
    root = recipe.parent
    choices = []
    for _, path, _ in rules.project_files(root):
        if path.suffix.lower() in IMAGE:
            choices.append(path.relative_to(root).as_posix())
            if len(choices) >= 256:
                break
    return sorted(choices, key=str.casefold)


def input_files(project, args):
    require(args.keys() <= {"file", "output", "textures", "rename"}, "只能选择工程来源、GLB 输出和贴图或动作映射。")
    name = args["file"]
    requested = safe_path(project, name, ext=(".fbx", ".json"))
    require(requested.is_file(), "请重新选择已有的 FBX 或配方。", "missing_source")
    raw = requested.suffix.lower() == ".fbx"
    recipe = safe_path(project, name[:-4] + ".fbx.json", ext=".json") if raw else requested
    existing = recipe.exists()
    if existing:
        require(args.keys() == {"file"}, "已保存的配方请在工程 art/ 中编辑后重新检查。", "saved_recipe")
        value = recipe_value(recipe)
    else:
        options = {key: args[key] for key in ("textures", "rename") if key in args}
        value = {"source": requested.name, "output": args.get("output", f"assets/models/{requested.stem}.glb")}
        if options:
            value["fbx"] = options
        require(
            len(json.dumps(value, ensure_ascii=False, indent=2).encode()) < RECIPE_BYTES,
            "FBX 配方须在 256 KiB 内。",
            "invalid_recipe",
        )
    prefix = recipe.parent.relative_to(project.path).as_posix() + "/"
    source = safe_path(project, prefix + value["source"], ext=".fbx")
    require(not raw or requested == source, "同名配方引用了其他 FBX，请核对配方。", "recipe_conflict")
    options = value.get("fbx", {})
    require(isinstance(options, dict) and isinstance(options.get("textures", {}), dict), "请检查贴图映射。")
    require(
        not options.get("motionOnly"),
        "这是独立动作库。请用 asset blender 导入到 art/，再用 asset retarget 转到可见的角色模型。",
        "motion_library",
    )
    for texture in options.get("textures", {}).values():
        require(isinstance(texture, str), "请填写相对配方的贴图文件名。")
        safe_path(project, prefix + texture, ext=IMAGE)
    output = asset(value.get("output"))
    require(output.lower().endswith(".glb"), "请指定 assets/ 内的 GLB 文件。", "bad_fbx_output")
    policy().guard_project(project.path / output)
    target = track_assets.target(project, output, "fbx")
    require(
        not target.exists() or target.is_file() and target.stat().st_nlink == 1, "目标必须为独立的 GLB。", "linked_path"
    )
    return source, recipe, value, existing


@dataclass(frozen=True)
class Approval:
    client: str
    copy: str
    revision: int
    stamp: str
    recipe: Path
    value: dict
    existing: bool
    expected: str
    previous: str | None
    nonce: str
    imports: Path | None = None
    check_only: bool = False
    binary: Path | None = None


def live_bindings(doc, output):
    from toolchain.assets.model_bindings import Bindings

    refs = Bindings(doc.project, policy(), targets={output})
    rows = doc.current["entities"]
    for key, row in rows.items():
        mesh = row.get("mesh") or {}
        if mesh.get("model") == output:
            refs.entity(doc.scene, entity_path(key), mesh, row)
        if node := row.get("parentNode"):
            parent = rows.get(row.get("parent"), {})
            if (parent.get("mesh") or {}).get("model") == output:
                refs.add(output, doc.scene, entity_path(key) + "/parentNode", "node", node)
    return refs


def editing(doc, output):
    """Saved-file dependency graphs cannot see a prop just placed in the viewport."""
    ids, clips, slots = [], set(), set()
    for key, row in doc.current["entities"].items():
        mesh = row.get("mesh") or {}
        if output not in (mesh.get("model"), mesh.get("lodModel"), (row.get("body3d") or {}).get("model")):
            continue
        ids.append(key)
        clips.update(mesh[k] for k in ("animation", "blendAnimation") if mesh.get(k))
        slots.update(mesh.get("materials") or {})
    return dict(scene=doc.scene, count=len(ids), ids=ids[:12], clips=sorted(clips)[:32], slots=sorted(slots)[:32])


@dataclass(frozen=True)
class RegistrationApproval:
    client: str
    copy: str
    revision: int
    stamp: str
    recipe: Path
    imports: Path
    token: str
    nonce: str


def registration(session, recipe, manifest, ui):
    from toolchain.assets.fbx_register import Registration

    plan = Registration(recipe, manifest, project=session.project.path)
    result = plan.report()
    require(
        session.versions["resources"].get(result["output"]) == result["sha256"],
        "请先检查模型在工作台外的变化。",
        "source_conflict",
    )
    if ui and plan.actions:
        session.fbx_registration = RegistrationApproval(
            session.client,
            session.project.copy_id,
            session.revision,
            session.stamp,
            recipe,
            plan.path,
            plan.hash,
            secrets.token_hex(16),
        )
        result["ticket"] = session.fbx_registration.nonce
    return {"revision": session.revision, **result}


def register(session, args):
    from toolchain.assets.fbx_register import Registration

    review = session.fbx_registration
    session.fbx_registration = None
    require(
        review
        and args == {"ticket": review.nonce}
        and session.client == review.client
        and session.project.copy_id == review.copy
        and session.revision == review.revision
        and session.stamp == review.stamp,
        "工作台已经变化，请重新预演登记。",
        "stale_plan",
    )
    require(
        not session.requests and not session.converting and not session.interval and not session.draft,
        "请先结束当前操作或回看。",
        "viewport_busy",
    )
    plan = Registration(review.recipe, review.imports, project=session.project.path)
    result = plan.apply(review.token)
    return {"revision": session.revision, "result": {"registration": result}}


def review(session, args, *, ui=False):
    if ui:
        session.fbx_review = None
        session.fbx_registration = None
    if "file" not in args:
        return listing(session, args)
    project = session.project
    args = dict(args)
    sharing = args.pop("register", False)
    require(type(sharing) is bool, "register 应为布尔值。", "invalid_recipe")
    manifest = safe_path(project, args.pop("imports"), ext=".json") if "imports" in args else None
    source, recipe, value, existing = input_files(project, args)
    require(manifest is None or existing, "请先保存单件配方，再关联导入清单。", "invalid_recipe")
    if sharing:
        require(existing, "请先导入模型并保存配方。", "invalid_recipe")
        return registration(session, recipe, manifest, ui)
    binary = session.blender
    if binary and locations.overlap(binary, project.path):
        binary = None
    try:
        result = blender.fbx_status(project.path, recipe, value, binary, **({"imports": manifest} if manifest else {}))
    except Problem as error:
        if error.code != "fbx_textures":
            raise
        result = {
            "status": "textures",
            "missing": error.details.get("missing", []),
            "unused": error.details.get("unused", []),
            "fbx": error.details.get("fbx", {}),
        }
    output = value["output"]
    mounted = session.versions["resources"].get(output)
    status = result["status"]
    info = {
        **result,
        "file": output,
        "revision": session.revision,
        "recipe": recipe.relative_to(project.path).as_posix(),
        "source": source.relative_to(project.path).as_posix(),
        "value": value,
        "output": output,
        "existing": existing,
        "blenderReady": binary is not None,
    }
    if not existing and any(not item["embedded"] for item in result["fbx"]["textures"]):
        info["choices"] = images(project, recipe)
    if mounted:
        why = asset_desk.usage(session, {"file": output, "limit": 8})
        info["usage"] = {k: why[k] for k in ("directCount", "sceneCount", "scenes", "references", "draft")}
        info["usage"]["editing"] = editing(session.doc, output)
        if session.doc.changes:
            info["draftBindings"] = live_bindings(session.doc, output).summary(output)
        before = next((r for r in session.files if r["path"] == output), {})
        info["clips"] = before.get("clips", [])[:64]
    if ui and (binary or result.get("checkOnly")):
        if binary:
            info["executable"] = str(binary)
        if status in ("missing", "stale") and result.get("inputSha256") and session.target == "windows":
            require(mounted == result.get("sha256"), "请先检查工作台外部的资源变化。", "source_conflict")
            session.fbx_review = Approval(
                session.client,
                project.copy_id,
                session.revision,
                session.stamp,
                recipe,
                value,
                existing,
                result["inputSha256"],
                mounted,
                secrets.token_hex(16),
                manifest,
                bool(result.get("checkOnly")),
                binary,
            )
            info["ticket"] = session.fbx_review.nonce
    return info
