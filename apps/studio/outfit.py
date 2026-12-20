"""Move a reviewed set of bone attachments between characters, without writing files."""

from copy import deepcopy
from math import hypot

from toolchain.assets.model_nodes import Layout, selector
from toolchain.assets.models import _metadata
from toolchain.build.content import sha256
from toolchain.projects.project import Problem
from toolchain.workspace.workspace import guard_project
from . import composition, transforms, outfit_body
from .bounds import local
from .document import SceneCheck, require, valid_value, ZERO

FORMAT = "ifscape.outfit/1"
TRS = ("position", "rotation", "scale")


def describe():
    return {
        "op": "outfit",
        "capture": {"id": "actor", "add": [{"source": "assets/torch.glb", "parentNode": "hand_r"}]},
        "fit": {"id": "courier", "recipe": "<capture.recipe>", "map": {"hand_r": "mittR"}},
        "usage": "省略 add 可从当前角色挂件提取。方案只引用模型和预制件。目标工程要先有资源，可用 assets 映射新路径。"
        "ready 为真后核对 mapping，用返回的 add 调用 plan、compose。不会自动写文件。",
        "alignment": "body 按双肩朝向对齐，按背部外形和肩高试配披风。bind（默认）按模型初始姿势对齐。local 只换骨骼。",
    }


def name(value, label):
    require(isinstance(value, str) and 0 < len(value) <= 4096 and "\0" not in value, "需要有效的" + label + "。")
    return value


class Rig(Layout):
    """The same active node checks as Studio sockets, with offline retarget labels."""

    def __init__(self, session, owner):
        from toolchain.assets.retarget_match import candidates, spine

        actor = session.doc.current["entities"].get(name(owner, "角色 ID"), {})
        mesh = actor.get("mesh") or {}
        model = mesh.get("model")
        versions = session.versions["resources"]
        require(
            model in versions and model.startswith("assets/") and not mesh.get("instances"), "请选择一名 glTF 角色。"
        )
        self.file, self.digest = guard_project(session.project.path / model), versions[model]
        super().__init__(_metadata(self.file)[0])
        require(sha256(self.file) == self.digest, "角色模型已有变化，请先刷新资源。", "source_conflict", file=model)
        found = candidates(self)
        self.roles = {key: [i for i in group if i in self.active] for key, group in found.items()}
        try:
            self.roles["spine"] = spine(self, self.roles)
        except Problem:
            # Branched backbones are unsafe to match automatically.
            self.roles.pop("spine", None)
        self.by_index = {i: role for role, group in self.roles.items() for i in group}
        self.model = model
        self.frames = {}

    def label(self, i):
        return selector(self.nodes, self.names, i)

    def ancestors(self, i):
        while (i := self.parent[i]) is not None:
            yield i

    def under(self, child, parent):
        return child == parent or parent in self.ancestors(child)

    def frame(self, i):
        pending = []
        j = i
        while j is not None and j not in self.frames:
            pending.append(j)
            j = self.parent[j]
        origin, axes = self.frames.get(j, (ZERO, transforms.UNITS))
        for joint in reversed(pending):
            try:
                at, rot = local(self.nodes[joint])
            except ValueError as exc:
                raise Problem("outfit_bind", "角色的初始姿势无效。", node=self.label(joint)) from exc
            origin = [x + y for x, y in zip(origin, transforms.mul(axes, at))]
            axes = transforms.matrix(axes, rot)
            require(
                valid_value(origin, ZERO) and all(valid_value(v, ZERO) for v in axes),
                "角色挂点的初始变换超出范围。",
                node=self.label(joint),
            )
            self.frames[joint] = origin, axes
        return origin, axes

    def position(self, i):
        return self.frame(i)[0]

    def bind(self, i):
        axes = self.frame(i)[1]
        return axes if uniform(axes) else None

    def describe(self, key):
        i = self.resolve(key)
        role = self.by_index.get(i)
        result = dict(label=self.label(i), bind=self.bind(i), origin=self.position(i))
        if role and (role == "spine" or len(self.roles[role]) == 1):
            result["role"] = role
            if role == "spine":
                group = self.roles[role]
                result["chain"] = [group.index(i), len(group)]
        return result

    def match(self, key, spec, same, explicit):
        from toolchain.assets.retarget_match import sample_chain

        require(isinstance(spec, dict), "装配方案缺少挂点信息。", node=key)
        label = name(spec.get("label"), "来源骨骼")
        role = spec.get("role")
        require(role is None or isinstance(role, str), "骨骼部位无效。", node=key)
        if key in explicit:
            node = self.resolve(name(explicit[key], "目标骨骼"))
            return self.label(node), "manual"
        if same:
            return self.label(self.resolve(key)), "same"
        if not label.startswith("#") and len(self.names.get(label, [])) == 1 and self.names[label][0] in self.active:
            return label, "name"
        choices = self.roles.get(role, [])
        if role == "spine" and choices:
            chain = spec.get("chain")
            require(
                isinstance(chain, list)
                and len(chain) == 2
                and all(type(n) is int for n in chain)
                and 0 <= chain[0] < chain[1] <= 4096,
                "脊柱映射需要有效的链序号。",
            )
            return self.label(sample_chain(choices, chain[1])[chain[0]]), "spine"
        if len(choices) == 1:
            return self.label(choices[0]), "role"
        return None, "unresolved"


def mounted(session, owner):
    """Read direct authored children only. Leave gameplay-only additions alone."""
    doc = session.doc
    result = []
    for key, entity in doc.current["entities"].items():
        if entity.get("parent") != owner or not entity.get("parentNode") or key not in doc.rows:
            continue
        row = doc.rows[key]
        mesh = entity.get("mesh") or {}
        source = "prefab:" + row["prefab"] if row.get("prefab") else mesh.get("model")
        require(source, "该挂件需要先提取为预制件。", id=key)
        item = {k: entity[k] for k in (*TRS, "parentNode")}
        if isinstance(mesh.get("cloth"), dict):
            item["capsules"] = mesh["cloth"].get("capsules", [])
            item["hulls"] = mesh["cloth"].get("hulls", [])
        result.append({"source": source, **item})
    return result


def prepare(session, owner, items, assets):
    require(isinstance(items, list) and 1 <= len(items) <= 64, "请指定 1～64 件道具，或选择已挂接道具的角色。")
    sources, parts = {}, []
    for item in items:
        require(
            isinstance(item, dict)
            and item.keys() <= {"source", "parent", "parentNode", *TRS, "capsules", "hulls", "grip"}
            and item.get("parent", owner) == owner,
            "请使用同一角色的挂件与局部变换。",
        )
        source = name(item.get("source"), "道具来源")
        key = name(assets.get(source, source), "目标资源")
        if key not in sources:
            sources[key] = composition.resolve(session, key)
        entry = sources[key]
        mount = entry.get("attachment", {})
        require(
            entry["kind"] in ("model", "prefab") and not mount.get("rigid"), "请选无刚体的模型或预制件。", source=key
        )
        defaults = {**entry["visual"], "position": mount.get("position", ZERO)}
        part = dict(source=entry.get("file") or entry["source"], parentNode=name(item.get("parentNode"), "挂点"))
        for field in TRS:
            fallback = [1, 1, 1] if field == "scale" else ZERO
            part[field] = composition.vector(item.get(field, defaults.get(field, fallback)), field)
        if "grip" in item:
            part["grip"] = composition.vector(item["grip"], "grip")
            part["position"] = item.get("position", ZERO)
            composition.grip_offset(part, defaults)
        mesh = defaults.get("mesh") or {}
        cloth = mesh.get("cloth")
        fields = [k for k in ("capsules", "hulls") if k in item or isinstance(cloth, dict) and cloth.get(k)]
        if fields:
            require(isinstance(cloth, dict), "目标预制件没有布料，无法绑定碰撞体。", source=key)
            colliders = {k: item.get(k, cloth.get(k)) for k in fields}
            check = SceneCheck(session.project)
            check.cloth("/mesh", {**mesh, "cloth": {**cloth, **colliders}})
            require(not check.issues, "请检查挂件的碰撞体。", issues=check.issues[:8])
            part.update(deepcopy(colliders))
        parts.append((entry, part))
    return parts


def slots(parts):
    keys = {}
    for _, part in parts:
        keys[part["parentNode"]] = None
        for group in part.get("hulls", []):
            for joint in group:
                keys[joint] = None
        for cap in part.get("capsules", []):
            for key in ("nodeA", "nodeB"):
                if cap.get(key):
                    keys[cap[key]] = None
    require(len(keys) <= 256, "一套装配最多涉及 256 个角色骨骼。")
    return keys


def uniform(axes):
    r = hypot(*axes[0])
    return (
        1e-9 < r <= 1e9
        and all(abs(hypot(*v) - r) <= 1.0e-5 * r for v in axes)
        and all(abs(transforms.dot(axes[i], axes[i - 1])) <= 1e-5 * r * r for i in range(3))
        and abs(transforms.determinant(axes) / r**3 - 1) < 1.0e-5
    )


def conversion(before, after, turn=None):
    """Convert between uniform, right-handed bind bases. Keep offsets relative to each anchor."""
    for axes in (before, after):
        if axes is None:
            return None
        require(
            isinstance(axes, list) and len(axes) == 3 and all(valid_value(v, ZERO) for v in axes),
            "方案中的绑定坐标轴无效。",
        )
        require(uniform(axes), "绑定坐标轴需要正向等比缩放。")
    if turn is not None:
        before = transforms.matrix(turn, before)
    det = transforms.determinant(after)
    change = [transforms.coordinates(after, v, det) for v in before]
    return change


def transfer(part, mapped, matrices):
    original = part["parentNode"]
    part["parentNode"] = mapped[original]
    if original in matrices:
        axes = matrices[original]
        part["position"] = transforms.mul(axes, part["position"])
        # Separate the scales after multiplying the bases to preserve the
        # small per-axis differences of float-exported unit transforms.
        basis = transforms.matrix(axes, transforms.rotation(part["rotation"]))
        scales = [hypot(*v) for v in basis]
        part["rotation"] = transforms.angles([[v / s for v in axis] for axis, s in zip(basis, scales)])
        part["scale"] = [v if abs(s - 1) < 1e-8 else v * s for v, s in zip(part["scale"], scales)]
    if "hulls" in part:
        # A shorter spine can map multiple source joints onto one.
        part["hulls"] = [list(dict.fromkeys(mapped[node] for node in group)) for group in part["hulls"]]
    for cap in part.get("capsules", []):
        a = cap.get("nodeA", "")
        b = cap.get("nodeB", a)
        if b and b in matrices and ("b" in cap or a != b):
            cap["b"] = transforms.mul(matrices[b], cap.get("b", cap["a"]))
        elif b != a and a in matrices and "b" not in cap:
            cap["b"] = list(cap["a"])
        if a in matrices:
            cap["a"] = transforms.mul(matrices[a], cap["a"])
        for endpoint in ("nodeA", "nodeB"):
            if cap.get(endpoint):
                cap[endpoint] = mapped[cap[endpoint]]


def addition(owner, entry, part):
    out = dict(source=entry["source"], parent=owner, parentNode=part["parentNode"])
    visual = entry["visual"]
    defaults = {**visual, "position": entry.get("attachment", {}).get("position", ZERO)}
    if isinstance((visual.get("mesh") or {}).get("cloth"), dict):
        defaults["capsules"] = visual["mesh"]["cloth"].get("capsules", [])
        defaults["hulls"] = visual["mesh"]["cloth"].get("hulls", [])
    for field in (*TRS, "capsules", "hulls"):
        if field not in part:
            continue
        fallback = [1, 1, 1] if field == "scale" else ZERO
        if field in TRS:
            composition.vector(part[field], field)
        if defaults.get(field, fallback) != part[field]:
            out[field] = part[field]
    if "grip" in part:
        composition.grip_offset(part, defaults)
        out.update(grip=part["grip"], position=part["position"])
    return out


def plan(session, args):
    require(args.keys() <= {"id", "add", "recipe", "map", "assets", "alignment"}, "装配方案有未知参数。")
    owner = args.get("id", session.selection)
    rig = Rig(session, owner)
    result = dict(id=owner, scene=session.doc.scene, revision=session.revision)
    recipe = args.get("recipe")
    if "recipe" not in args:
        require(args.keys() <= {"id", "add"}, "提取装配方案仅接受 id 和 add。")
        parts = prepare(session, owner, args["add"] if "add" in args else mounted(session, owner), {})
        joints = {key: rig.describe(key) for key in slots(parts)}
        result["recipe"] = dict(format=FORMAT, rig=rig.digest, joints=joints, items=[p for _, p in parts])
        body = outfit_body.measure(session, rig)
        if body:
            result["recipe"]["body"] = body
        return result
    require(
        isinstance(recipe, dict)
        and recipe.get("format") == FORMAT
        and isinstance(recipe.get("joints"), dict)
        and isinstance(recipe.get("rig"), str)
        and "add" not in args,
        "请输入有效的装配方案。",
    )
    explicit, assets, alignment = args.get("map", {}), args.get("assets", {}), args.get("alignment", "bind")
    require(
        isinstance(explicit, dict) and isinstance(assets, dict) and alignment in ("body", "bind", "local"),
        "请检查挂点映射、资源映射和对齐方式。",
    )
    parts = prepare(session, owner, recipe.get("items"), assets)
    keys = slots(parts)
    require(keys.keys() == recipe["joints"].keys(), "方案骨骼列表与挂件不符，请核对资源和胶囊。")
    require(assets.keys() <= {item["source"] for item in recipe["items"]}, "资源映射中含有未使用的来源。")
    require(explicit.keys() <= keys.keys(), "手动映射中含有未使用的挂点。")
    mapped, mapping, matrices, blocked = {}, [], {}, []
    same = rig.digest == recipe["rig"]
    body = None
    if alignment == "body" and not same:
        body = outfit_body.Fit(recipe.get("body"), outfit_body.measure(session, rig), recipe["joints"], rig)
        result["bodyFit"] = body.report()
    for key in keys:
        spec = recipe["joints"].get(key)
        target, via = rig.match(key, spec, same, explicit)
        row = dict(source=key, role=spec.get("role"), target=target, via=via)
        if target:
            mapped[key] = target
            if alignment != "local" and (not same or key != target and via == "manual"):
                matrix = conversion(spec.get("bind"), rig.bind(rig.resolve(target)), body.turn if body else None)
                if matrix is None:
                    blocked.append(key)
                elif matrix != transforms.UNITS:
                    matrices[key] = matrix
                    row["scale"] = hypot(*matrix[0])
        mapping.append(row)
    missing = [key for key in keys if key not in mapped]
    result.update(
        mapping=mapping,
        sameRig=same,
        alignment=alignment,
        unresolved=missing,
        incompatible=blocked,
        ready=not missing and not blocked,
    )
    if result["ready"]:
        for entry, part in parts:
            mesh = entry["visual"].get("mesh") or {}
            original = deepcopy(part) if body and isinstance(mesh.get("cloth"), dict) else None
            transfer(part, mapped, matrices)
            if original:
                body.drape(original, part)
            colliders = {k: part[k] for k in ("capsules", "hulls") if k in part}
            if colliders:
                check = SceneCheck(session.project)
                check.cloth("/mesh", {**mesh, "cloth": {**mesh["cloth"], **colliders}})
                require(not check.issues, "请检查换算后的碰撞体。", issues=check.issues[:8])
        result["add"] = [addition(owner, entry, part) for entry, part in parts]
    return result
