"""Field evidence from validator declarations, never an inferred JSON schema."""

import ast

from toolchain.projects.project import Problem


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _key(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript) and _key(node.value) == "game" and _text(node.slice) == "player":
        return "player"
    return ""


def _fields(method, var):
    """Only literal keys accessed on the selected object, within this method."""
    for node in ast.walk(method):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            kind, args = node.func.attr, node.args
            if kind == "get" and _key(node.func.value) == var and args:
                yield _text(args[0]), "field"
            elif kind == "obj" and len(args) == 3 and _key(args[1]) == var:
                yield _text(args[2]), "object"
            elif kind == "fields" and len(args) == 2:
                subject = args[1]
                if isinstance(subject, ast.Call) and len(subject.args) == 3:
                    subject = subject.args[2]
                if (_key(subject) or _text(subject)) != var:
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "vectors" and isinstance(keyword.value, ast.Dict):
                        for k, v in zip(keyword.value.keys, keyword.value.values):
                            yield _text(k), "vector" + (str(v.value) if isinstance(v, ast.Constant) else "")
                    elif keyword.arg in ("numbers", "colors", "flags"):
                        for word in _text(keyword.value).split():
                            yield word, keyword.arg[:-1]
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            if _key(node.comparators[0]) == var:
                yield _text(node.left), "field"
        elif isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple) and _key(node.target):
            # for key in ("width", "height"): check(game.get(key))
            loop = _key(node.target)
            for item in ast.walk(node):
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "get":
                    match = _key(item.func.value) == var and item.args and _key(item.args[0]) == loop
                elif isinstance(item, ast.Compare) and isinstance(item.ops[0], (ast.In, ast.NotIn)):
                    match = _key(item.comparators[0]) == var and _key(item.left) == loop
                else:
                    match = False
                if match:
                    for word in node.iter.elts:
                        yield _text(word), "field"
                    break


# Map validator-local names to public JSON locations. The field names,
# vector widths and eligible types themselves are read from the validators.
SUBJECTS = {
    "game": (("manifest", "game"), ("player", "game")),
    "player": (("player", "player"),),
    "scene": (("_scene", "data"), ("view", "data")),
    "entity": (("entity", "obj"), ("_scene", "part")),
    "mesh": (("mesh_fields", "mesh"),),
    "body3d": (("entity", "body"),),
    "light": (("entity", "light"),),
    "decal": (("entity", "decal"),),
    "particles3d": (("particle_fields", "layer"),),
    "probe": (("entity", "probe"),),
    "sprite": (("entity", "sprite"),),
    "environment": (("view", "env"),),
    "ocean": (("view", "ocean"),),
    "camera2d": (("view", "flat"),),
    "camera3d": (("view", "camera"),),
    "mesh.layers": (("animation_layers", "layer"),),
    "mesh.constraints": (("constraints", "item"),),
}


def _record(name, file, line, fields):
    if not fields:
        raise Problem("guide_drift", f"Cannot discover scene fields for {name} from {file}.")
    return "scene:" + name, {"source": f"{file}:{line}", "title": name, "fields": sorted(fields)}


def fields(read):
    path = "toolchain/projects/validate.py"
    project = "toolchain/projects/project.py"
    tree = ast.parse(read(path))
    methods = {
        m.name: m
        for c in tree.body
        if isinstance(c, ast.ClassDef) and c.name == "Check"
        for m in c.body
        if isinstance(m, ast.FunctionDef)
    }
    for name, selectors in SUBJECTS.items():
        names, types, lines = set(), {}, []
        for method, var in selectors:
            if method not in methods:
                raise Problem("guide_drift", f"Missing Check.{method} in {path}.")
            lines.append(methods[method].lineno)
            for key, label in _fields(methods[method], var):
                if key:
                    names.add(key)
                    if label != "field":
                        types.setdefault(label, set()).add(key)
        if name == "game":
            module = ast.parse(read(project))
            load = next(
                n
                for c in module.body
                if isinstance(c, ast.ClassDef) and c.name == "Project"
                for n in c.body
                if isinstance(n, ast.FunctionDef) and n.name == "load"
            )
            names.update(k for k, _ in _fields(load, "game") if k)
        id_, row = _record(name, path, lines[0], names)
        if types:
            row["types"] = {k: sorted(v) for k, v in types.items()}
        if len(lines) > 1:
            row["also"] = [f"{path}:{line}" for line in lines[1:]]
        if name == "game":
            row.setdefault("also", []).append(f"{project}:{load.lineno}")
        yield id_, row

    path = "toolchain/projects/partition.py"
    calls = [
        n
        for n in ast.walk(ast.parse(read(path)))
        if isinstance(n, ast.Call) and _key(n.func) == "fields" and len(n.args) == 3 and isinstance(n.args[-1], ast.Set)
    ]
    for arg, name in (("value", "partition"), ("row", "partition.cells")):
        call = next((n for n in calls if _key(n.args[0]) == arg), None)
        if call is None:
            raise Problem("guide_drift", f"Cannot discover {name} in {path}.")
        yield _record(name, path, call.lineno, ast.literal_eval(call.args[-1]))

    from toolchain.projects.joints3d import FIELDS
    from toolchain.assets.materials import MAPS

    path = "toolchain/projects/joints3d.py"
    # Retain the source fingerprint even for the directly imported field set.
    body = read(path)
    yield _record("joints3d", path, body[: body.index("FIELDS =")].count("\n") + 1, FIELDS)

    path = "toolchain/assets/materials.py"
    body = read(path)
    names = set(MAPS)
    for node in ast.walk(ast.parse(body)):
        if isinstance(node, ast.Compare) and _key(node.left) == "key":
            if isinstance(node.ops[0], ast.In) and isinstance(node.comparators[0], ast.Tuple):
                names.update(ast.literal_eval(node.comparators[0]))
            elif isinstance(node.ops[0], ast.Eq) and _text(node.comparators[0]):
                names.add(_text(node.comparators[0]))
    yield _record("mesh.materials", path, body[: body.index("MAPS =")].count("\n") + 1, names)
