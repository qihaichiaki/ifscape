"""One reproducible playable scene shared by isolated rehearsal and publication."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math

from toolchain.build.identity import fingerprint
from toolchain.paths import ROOT
from toolchain.projects.prefabs import source_path
from toolchain.projects.project import Problem, read_object
from toolchain.workspace.workspace import guard_project

from . import actor_binding, asset_desk, writeback
from .document import require
from .instances import External


TEMPLATE = ROOT / "templates/locomotion"
MODULES = ("main", "camera", "drive", "pose", "rig", "fall", "handoff", "overlay")
# Standalone scenes with no controllable actor can still be opened in Studio.
ENTRY = b"""-- The reusable movement, camera and pose code lives beside this file.
local controller = require("controller")

local function start(c)
    local actor = c.entity("actor")
    local binding = actor and actor.properties and actor.properties.locomotion
    if binding and binding.schema == "ifscape.locomotion/1" then controller.start(c) end
end

local function active(callback)
    return function(c, ...)
        if c.state.actor then return callback(c, ...) end
    end
end

return {start=start, update=active(controller.update),
    afterPhysics=active(controller.afterPhysics), draw=active(controller.draw)}
"""


@dataclass
class Scene:
    files: dict[str, bytes]
    manifest: bytes
    report: dict

    def versions(self, session):
        old = session.versions
        result = {**old, "scripts": dict(old["scripts"]), "resources": dict(old["resources"])}
        for name, data in {**self.files, "game.json": self.manifest}.items():
            result["scripts" if name.endswith(".lua") else "resources"][name] = sha256(data).hexdigest()
        return result


def components(session, support, extra):
    """Add only explicitly requested missing colliders in the private copy."""
    doc = session.doc
    bodies = {}
    mask = 1
    require(
        isinstance(support, str)
        and isinstance(extra, list)
        and len(extra) <= 32
        and all(isinstance(key, str) and key for key in extra),
        "请指定落脚面 surface，可另选最多 32 个实体作为障碍。",
        "actor_surface",
    )
    for key in dict.fromkeys(([support] if support else []) + extra):
        entity = doc.current["entities"].get(key)
        require(
            entity and key in doc.rows and not entity.get("parent"), "请选择源场景的根对象。", "actor_surface", id=key
        )
        body = entity.get("body3d")
        if body:
            require(
                not body.get("sensor") and body.get("category", 1) > 0,
                "所选表面是触发区或没有可查询的分类，请另选落点或修改碰撞体。",
                "actor_surface",
                id=key,
            )
            mask |= body.get("category", 1)
            continue
        mesh = entity.get("mesh", {})
        model = mesh.get("model")
        if model in ("@cube", "@sphere"):
            size = [abs(v) for v in entity.get("scale", [1, 1, 1])]
            require(
                model == "@cube" or max(size) - min(size) < 1e-6, "非等比球体请先设置碰撞。", "actor_surface", id=key
            )
            bodies[key] = dict(type="static", shape="box" if model == "@cube" else "sphere", size=size)
        else:
            require(
                model
                and model.endswith((".gltf", ".glb"))
                and not any(mesh.get(k) for k in ("instances", "animation")),
                "请为实例组或运动模型先设置碰撞，再选择落点。",
                "actor_surface",
                id=key,
            )
            bodies[key] = {"type": "static", "shape": "mesh"}
    return bodies, mask


def scene_copy(session, entry, model, at, heading, bodies):
    original = session.doc.docs[session.doc.scene]
    prefabs = original.get("prefabs", {})
    # The palette can already have placed this very model under its default
    # name. Keep the ID for attachment references, never replace authored logic.
    occupied = "actor" in session.doc.current["entities"]
    row = session.doc.rows.get("actor", {})
    reference = {"source": entry}
    plain = set(row) <= {"id", "position", "rotation", "mesh", "prefab"} and (
        row.get("mesh", {}).get("model") == model
        and set(row["mesh"]) <= {"model", "animation"}
        and "prefab" not in row
        or "mesh" not in row
        and prefabs.get(row.get("prefab")) == reference
    )
    require(
        prefabs.get("actor", reference) == reference and (not occupied or plain) and "actor" not in bodies,
        "actor 名称已被占用。若当前是第三人称模板，请改用「换用此角色」。",
        "actor_conflict",
    )
    rows = []
    for row in original.get("entities", []):
        key = row["id"]
        if key != "actor":
            rows.append({**row, "body3d": bodies[key]} if key in bodies else row)
    rows.append({"id": "actor", "prefab": "actor", "position": at, "rotation": [0, heading, 0]})
    return {**original, "prefabs": {**prefabs, "actor": reference}, "entities": rows}


def targets(session):
    names = {k.casefold() for kind in ("resources", "scripts") for k in session.versions[kind]}
    for i in range(1, 1001):
        suffix = "player" if i == 1 else f"player{i}"
        scene, folder, sound = f"scenes/{suffix}.json", f"assets/scripts/{suffix}", f"assets/sound/{suffix}.wav"
        if scene not in names and sound not in names and not any(f.startswith(folder + "/") for f in names):
            return scene, folder, sound
    raise Problem("actor_paths", "无法为角色找到可用目录。")


def blank_entry(data):
    trusted = (ROOT / "templates/basic3d/assets/scripts/main.lua").read_text(encoding="utf-8-sig")
    return data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n") == trusted.encode()


def reset_history(session):
    return [d.scene for d in [session.doc, *session.library.cache.values()] if d.undo or d.redo]


def config(session, game, at, heading, mask):
    template = read_object(TEMPLATE / "game.json")
    # The showcase's cloak needs its own prefab and compatible sockets.
    # A fitted character can have a completely different skeleton.
    controls = {
        k: template["config"][k]
        for k in ("controls", "motion", "view", "footIK", "footLocks", "footAlignment", "volume")
    }
    controls["controls"].pop("mantle", None)
    controls["motion"]["mask"] = controls["view"]["mask"] = mask
    controls["view"]["yaw"] = (heading - 180) % 360
    controls["resetBelow"] = min(-4, at[1] - 4)
    reasons = []
    original = game["script"]
    entry = guard_project(session.project.path / original).read_bytes()
    require(
        sha256(entry).hexdigest() == session.versions["scripts"].get(original),
        "入口脚本已变动，请先刷新。",
        "source_conflict",
    )
    if not blank_entry(entry):
        reasons.append("项目已有自定义脚本，仅在隔离副本内使用第三人称控制器。")
    if set(game.get("config", {})).intersection(controls):
        reasons.append("已有同名控制参数，请手动合并配置。")
    if session.doc.overrides:
        reasons.append("当前使用场景草稿。切换入口前请先保存并重新试跑。")
    return controls, reasons


def plan(session, args):
    entry, point = args.get("entry"), args.get("at")
    heading, support = args.get("heading", 180), args.get("surface", "")
    require(
        set(args) <= {"entry", "at", "heading", "surface", "solids"}
        and source_path(entry)
        and isinstance(point, list)
        and len(point) == 3
        and all(type(v) in (int, float) and -100000 <= v <= 100000 and math.isfinite(v) for v in [*point, heading]),
        "请指定角色预制件 entry、出生点 at:[x,y,z]，可选朝向 heading 和落脚面 surface。",
        "actor_settings",
    )
    require(session.doc.three and "script" in session.project.game, "请选择 Lua 三维场景。", "actor_scene")
    asset_desk.current(session)
    item = External(session.project, "actor", entry, session.versions)
    actor = actor_binding.analyze(session, item)
    bodies, mask = components(session, support, args.get("solids", []))
    at = [round(p, 5) for p in point]
    scene = scene_copy(session, entry, actor["model"], at, heading, bodies)
    target, folder, sound = targets(session)
    old = session.doc.docs["game.json"]
    controls, reasons = config(session, old, at, heading, mask)
    game = {
        **old,
        "scene": target,
        "script": f"{folder}/main.lua",
        "config": {**old.get("config", {}), **controls},
        "preload": [*old.get("preload", []), sound],
    }
    manifest = writeback.patched(session.doc.raw["game.json"], session.doc.first["game.json"], game)
    files = {sound: (TEMPLATE / "assets/sound/step.wav").read_bytes()}
    for module in MODULES:
        name = "controller" if module == "main" else module
        data = (TEMPLATE / f"assets/scripts/{module}.lua").read_bytes()
        files[f"{folder}/{name}.lua"] = data.replace(b'"assets/sound/step.wav"', b'"' + sound.encode() + b'"')
    files[game["script"]] = ENTRY
    files[target] = (json.dumps(scene, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    report = dict(
        revision=session.revision,
        scene=session.doc.scene,
        entry=entry,
        actor=actor,
        at=at,
        heading=heading,
        surface=support,
        addedColliders=bodies,
        replacesStandIn="actor" in session.doc.rows,
        files=list(files),
        config=controls,
        previous={"scene": old["scene"], "script": old["script"]},
        next={"scene": target, "script": game["script"]},
        canInstall=not reasons,
        reasons=reasons,
        resetHistory=reset_history(session),
    )
    report["planHash"] = fingerprint(
        [
            session.project.copy_id,
            session.stamp,
            session.doc.content,
            {k: sha256(v).hexdigest() for k, v in {**files, "game.json": manifest}.items()},
        ]
    )
    return Scene(files, manifest, report)
