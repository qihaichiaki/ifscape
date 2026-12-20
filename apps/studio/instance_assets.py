"""Read-only inspection and explicit handoff of a layout to the static instance compiler."""

from copy import deepcopy
from hashlib import sha256
from pathlib import PurePosixPath

from toolchain.assets.instances import HEADER, LIMIT, RECORD, compile_instances, inspect_instances
from toolchain.build.package import sha256 as file_hash
from toolchain.projects.project import Problem
from toolchain.projects.validate import Check
from toolchain.workspace.workspace import guard_project

from .document import require
from .instance_bounds import bound


def mounted(session, name, *, limit=None):
    expected = session.versions["resources"].get(name)
    require(name.startswith("assets/") and expected, "请选择已加载的工程资源。", "missing_resource", file=name)
    file = guard_project(session.project.path / name)
    require(
        file.is_file()
        and file.resolve() == file
        and (limit is None or file.stat().st_size <= limit)
        and file_hash(file) == expected,
        "文件已更改，请检查资源更新。",
        "source_conflict",
        file=name,
    )
    return file, expected


def model_envelope(session, models):
    """Reuse mounted glTF accessor envelopes. Include both LODs in local space."""
    boxes = []
    for model in models:
        require(isinstance(model, str), "模型路径无效。", "unknown_asset")
        if model in ("@cube", "@sphere"):
            box = [[-0.5] * 3, [0.5] * 3]
        else:
            entry = next((f for f in session.files if f["path"] == model and f["type"] in ("gltf", "glb")), None)
            require(entry, "请选择工程中已载入的模型。", "unknown_asset", file=model)
            box = entry.get("box")
        if not box:
            return None
        boxes.append(box)
    return tuple(tuple(op(axis) for axis in zip(*(box[i] for box in boxes))) for i, op in enumerate((min, max)))


def inspect(session, name, model=None, lod=None):
    """Read a potentially multi-MiB stream only when selected or inspected."""
    try:
        path, expected = mounted(session, name, limit=HEADER.size + LIMIT * RECORD.size)
        cached = getattr(session, "_instance_metadata", None)
        if not cached or cached[0] != expected:
            cached = session._instance_metadata = expected, inspect_instances(path), {}
        _, info, boxes = cached
        box = None
        if model is not None:
            envelope = model_envelope(session, [model, lod] if lod else [model])
            if envelope:
                if envelope not in boxes:
                    if len(boxes) == 32:
                        boxes.pop(next(iter(boxes)))
                    boxes[envelope] = bound(path, info["count"], envelope)
                box = boxes[envelope]
    except OSError as exc:
        raise Problem("source_conflict", "无法访问该实例文件，请检查资源更新。", file=name) from exc
    except ValueError as exc:
        raise Problem("bad_instances", str(exc), file=name) from exc
    return {
        "source": name,
        "label": PurePosixPath(name).name,
        "kind": "instances",
        "instances": info,
        **({"box": box} if model is not None else {}),
        "sha256": expected,
    }


def validate_model(session, mesh):
    check = Check(session.project)
    check.file = session.doc.scene
    check.instances("/mesh", {**mesh, "instances": "assets/pending.instances"}, planned=True)
    if mesh.get("nodes"):
        check.nodes("/mesh/nodes", mesh["nodes"], mesh["model"], mesh.get("lodModel"))
    for name in check.instance_selections:
        try:
            file, _ = mounted(session, name)
            check.file = name
            check.asset(file, size=file.stat().st_size)
        except (ValueError, KeyError, IndexError, OSError, TypeError, AttributeError, OverflowError) as exc:
            raise Problem("bad_instances", "无法读取静态模型。", file=name) from exc
    require(
        not check.issues,
        "请使用没有蒙皮、形变、动画和半透明材质的静态模型。",
        "bad_instances",
        issues=check.issues[:8],
    )


def draft(session, plan, options):
    """Return only the *new* placements. No file writes or scene references."""
    require(
        isinstance(options, dict) and options.keys() <= {"clusterSize"}, "请提供 instances 对象，可选 clusterSize。"
    )
    pattern = plan.get("pattern", {})
    count = pattern.get("copies")
    require(pattern.get("kind") == "scatter", "请使用表面散布配方。")
    require(
        count and not (pattern["shortfall"] and pattern["strict"]),
        "有效落点不足。",
        "scatter_shortfall",
        pattern=pattern,
    )
    item = session.doc.current["entities"][pattern["pivot"]]
    mesh = item.get("mesh") or {}
    require(
        pattern["nodes"] == count
        and not item.get("parent")
        and item.get("visible", True)
        and item.keys() <= {"id", "prefab", "position", "rotation", "scale", "visible", "mesh", "parent"}
        and not mesh.get("instances")
        and (mesh.get("model") in ("@cube", "@sphere") or mesh.get("model", "").endswith((".glb", ".gltf"))),
        "实例清单仅适用于单个可见静态模型根对象。含子级、碰撞或其他组件的布景请保留为可编辑对象。",
        "unsupported_instance_group",
    )
    validate_model(session, mesh)
    rows = [
        {field: deepcopy(row.get(field, item[field])) for field in ("position", "rotation", "scale")}
        for row in plan["additions"]
    ]
    size = options.get("clusterSize", 64)
    try:
        data = compile_instances(rows, size)
    except ValueError as exc:
        raise Problem("bad_instances", str(exc)) from exc
    return {
        "source": {"instances": rows},
        "mesh": deepcopy(mesh),
        "clusterSize": size,
        "count": len(rows),
        "bytes": len(data),
        "sha256": sha256(data).hexdigest(),
    }
