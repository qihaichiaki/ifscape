"""Change one locomotion source in the draft without changing an instance or a prefab."""

from __future__ import annotations

from hashlib import sha256

from toolchain.assets.model_nodes import Layout
from toolchain.assets.models import _metadata
from toolchain.build.identity import fingerprint
from toolchain.projects.prefabs import PrefabLibrary, source_path
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace.workspace import guard_project

from .instances import External


SLOT = "/prefabs/actor"


def check(ok, message, **details):
    if not ok:
        raise Problem("actor_binding", message, **details)


def controller(template):
    mesh = template.get("mesh")
    props = template.get("properties")
    config = props.get("locomotion") if isinstance(props, dict) else None
    check(
        set(template) == {"mesh", "properties"}
        and isinstance(mesh, dict)
        and isinstance(mesh.get("model"), str)
        and isinstance(config, dict)
        and set(props) <= {"locomotion", "mantleSocket"}
        and ("mantleSocket" not in props or isinstance(props["mantleSocket"], str) and props["mantleSocket"])
        and config.get("schema") == "ifscape.locomotion/1",
        "只支持第三人称模板中独立的角色预制件。请保留自定义组件并手动整合。",
    )
    return config


def candidate(doc, entry, versions=None, *, restoring=False):
    scene = doc.docs[doc.scene]
    before = scene.get("prefabs", {}).get("actor")
    row = doc.rows.get("actor", {})
    check(
        isinstance(before, dict)
        and set(before) == {"source"}
        and source_path(before["source"])
        and "actor" in doc.first[doc.scene].get("prefabs", {}),
        "请在第三人称角色所在场景试用。",
    )
    if not restoring:
        # Recovery replays edits to the rows in the same transaction. The saved
        # scene may still have an override or copy that undo already removed.
        check(row.get("prefab") == "actor", "请在第三人称角色所在场景试用。")
        check(
            not {"mesh", "properties", "children"}.intersection(row)
            and not any(r.get("prefab") == "actor" and k != "actor" for k, r in doc.rows.items()),
            "当前角色有实例覆盖或其他对象共享此来源。请先拆分引用或清理覆盖。",
        )
    check(source_path(entry) and before["source"] != entry, "请选择另一个角色预制件。")
    controller(doc.instances.templates["actor"])
    item = External(doc.project, "actor", entry, versions)
    controller(item.template)
    return item


def config_file(session, name):
    expected = session.versions["resources"].get(name) if isinstance(name, str) else None
    check(expected and name.startswith("assets/") and name.endswith(".json"), "找不到角色配置。", file=name)
    data = guard_project(session.project.path / name).read_bytes()
    check(sha256(data).hexdigest() == expected, "角色配置已有修改，请刷新资源。", file=name)
    return parse_object(data, name)


def analyze(session, item):
    """Check the graph, gait and named clips used at startup by locomotion's rig.bind."""
    config = controller(item.template)
    mesh = item.template["mesh"]
    graph = config_file(session, config.get("graph"))
    try:
        states = graph["states"]
        gait = config_file(session, states[graph["initial"]]["motion"])
        cycles = gait["clips"]
        check(
            len(cycles) >= 3 and cycles[0]["speed"] == 0 and gait["events"][0]["tag"],
            "步态需要初始站姿、至少两个移动循环和落脚标记。",
        )
        check(
            not config.get("feet") or len(config["feet"]) == 2 and len(config["support"]) == len(cycles) - 1,
            "双脚支撑配置与步态数量不符。",
        )
        clips = [row["clip"] for row in cycles] + [states["air"]["clip"], *config.get("rise", [])]
        if "jab" in config:
            clips.append(config["jab"]["clip"])
        if "ragdoll" in config:
            config_file(session, config["ragdoll"])
        if mesh.get("animation"):
            clips.append(mesh["animation"])
        model = mesh["model"]
        check(isinstance(model, str) and all(isinstance(key, str) and key for key in clips), "动作名称不正确。")
    except (KeyError, TypeError, IndexError) as exc:
        raise Problem("actor_binding", "请检查角色的动画图、步态和起身配置。") from exc
    info = next((f for f in session.files if f["path"] == model), {})
    missing = sorted(set(clips) - set(info.get("clips", ())))
    check(not missing, "角色模型缺少所需动作。", model=model, clips=missing)
    result = dict(model=model, graph=config["graph"], clips=list(dict.fromkeys(clips)), hit="ragdoll" in config)
    mantle = item.template["properties"].get("mantleSocket")
    if "jab" in config or mantle:
        layout = Layout(_metadata(guard_project(session.project.path / model))[0])
    if mantle:
        layout.resolve(mantle)
        result["mantleSocket"] = mantle
    if "jab" in config:
        root = config["jab"].get("root")
        check(isinstance(root, str) and bool(root), "请指定出拳层的根骨。")
        layout.resolve(root)
        result["jabRoot"] = root
    return result


def plan(session, file):
    from .asset_desk import current

    current(session)
    doc = session.doc
    item = candidate(doc, file, session.versions)
    result = analyze(session, item)
    scene = doc.docs[doc.scene]
    preview = {**scene, "prefabs": {**scene["prefabs"], "actor": item.definition}}
    # Merely browsing an actor must not cache an unbound file in the active
    # document. A resource refresh can change that file before the next trial.
    doc.check({**doc.docs, doc.scene: preview}, library=PrefabLibrary(doc.project))
    attached = [key for key, v in doc.current["entities"].items() if v.get("parent") == "actor" and v.get("parentNode")]
    config = doc.docs["game.json"].get("config", {})
    mantle, controls = config.get("mantle"), config.get("controls")
    if (
        isinstance(mantle, str)
        and mantle in doc.instances.templates
        and isinstance(controls, dict)
        and controls.get("mantle")
    ):
        previous = doc.instances.templates["actor"]["properties"].get("mantleSocket")
        result["mantle"] = {"previous": previous, "next": result.get("mantleSocket")}
        if result["mantle"]["next"]:
            cloth = doc.instances.templates[mantle].get("mesh", {}).get("cloth") or {}
            layout = Layout(_metadata(guard_project(session.project.path / result["model"]))[0])
            for group in cloth.get("hulls", []):
                for name in group:
                    layout.resolve(name)
            for capsule in cloth.get("capsules", []):
                for field in ("nodeA", "nodeB"):
                    if name := capsule.get(field):
                        layout.resolve(name)
    result.update(
        entry=file,
        path=SLOT,
        scene=doc.scene,
        revision=session.revision,
        sockets=attached,
        previous=scene["prefabs"]["actor"]["source"],
        previousModel=doc.current["entities"]["actor"]["mesh"]["model"],
    )
    result["planHash"] = fingerprint([session.project.copy_id, session.stamp, doc.content, result])
    return result, item


def apply(session, args, actor):
    check(args.keys() == {"entry", "planHash"}, "请先检查角色的来源与依赖。")
    check(not session.requests and not session.runtime.get("playing"), "请先停止试玩。")
    result, item = plan(session, args["entry"])
    check(args["planHash"] == result["planHash"], "角色预演已过期，请重新核对。")
    doc = session.doc
    doc.instances.alternate(item)
    patch = dict(doc.patch)
    if doc.first[doc.scene]["prefabs"]["actor"] == item.definition:
        patch.pop(SLOT, None)
    else:
        patch[SLOT] = item.definition
    doc.record(patch, "试用第三人称角色", actor)
    doc.undo[-1].selection = (session.selected_ids, ["actor"])
    session.reconcile(["actor"])
    return {"binding": result}
