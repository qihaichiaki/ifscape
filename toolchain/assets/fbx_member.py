"""A single authoring operation backed by a project's portable import set."""

from pathlib import Path

from toolchain.build.content import sha256
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace.workspace import direct_policy
from . import fbx, fbx_batch


def location(recipe, project, imports, *, creating=False):
    root = project or next((d for d in recipe.parents if (d / "game.json").is_file()), None)
    if root is None or not recipe.is_relative_to(root / "art"):
        if creating or imports is not None:
            raise Problem("invalid_recipe", "Keep the imports manifest and FBX recipe in the same game's art folder.")
        return None
    rules = direct_policy()
    candidate = Path(imports).absolute() if imports is not None else root / "art" / "imports.json"
    if not candidate.is_relative_to(root / "art") or ".." in candidate.parts:
        raise Problem("invalid_recipe", "Choose an import manifest under this project's art directory.")
    path = rules.guard_project(candidate)
    if not creating and imports is None and (path == recipe or not path.exists()):
        return None
    if (
        not path.is_relative_to(root / "art")
        or path.suffix.lower() != ".json"
        or path == recipe
        or path.with_suffix(".lock.json") == recipe
        or path.name.lower().endswith(".lock.json")
        or not recipe.is_relative_to(path.parent)
    ):
        raise Problem("invalid_recipe", "Choose a JSON manifest inside art/ above the selected recipe.")
    return root, path, recipe.relative_to(path.parent).as_posix()


def resolve(recipe, spec, binary, recipe_hash, project, imports):
    match = location(recipe, project, imports)
    if not match:
        return None
    root, path, key = match
    rules = direct_policy()
    if not path.is_file():
        raise Problem(
            "missing_imports",
            "Cannot find the selected FBX import manifest. Check the path or omit --imports to use art/imports.json.",
            file=str(path),
        )
    raw = fbx.regular(path, rules).read_bytes()
    doc = parse_object(raw, str(path))
    if imports is None and "imports" not in doc:
        return None  # A regular recipe may itself be named imports.json.
    names = fbx_batch.manifest_names(doc)
    if key not in names:
        if imports is None and key.casefold() not in {k.casefold() for k in names}:
            return None
        raise Problem(
            "invalid_recipe", "List this exact relative recipe name in the import set.", recipe=key, file=str(path)
        )
    if not recipe.is_file():
        raise Problem("invalid_recipe", "Save the registered FBX recipe before importing it.", recipe=key)
    plan = fbx_batch.Plan(path, digest(raw), doc, binary, member=key)
    item = plan.items[0]
    if (
        plan.root != root
        or item.path != recipe
        or item.target != root / spec["output"]
        or item.inputs["recipe"] != recipe_hash
    ):
        raise Problem("changed", "The selected FBX recipe changed. Preview it again.")
    if item.before and item.target.stat().st_nlink != 1:
        raise Problem("linked_path", "Choose a GLB without hard links.", file=str(item.target))
    ownership(plan, names, item)
    return Member(plan, item, doc)


def ownership(plan, names, item):
    # A previously published binding is sufficient in a sparse checkout.
    # For new destinations, also check the declared outputs of unbuilt recipes.
    target = item.spec["output"].casefold()
    known = {k: v.get("output") for k, v in plan.old.items() if isinstance(v, dict)}
    for key, output in known.items():
        if key != item.key and isinstance(output, str) and output.casefold() == target:
            raise Problem("invalid_recipe", "Another import owns this GLB. Review the full manifest.", recipe=key)
    if known.get(item.key) == item.spec["output"]:
        return
    for key in names:
        if key == item.key:
            continue
        recipe = fbx.regular(plan.path.parent / key, plan.rules)
        output = parse_object(recipe.read_bytes(), str(recipe)).get("output")
        if isinstance(output, str) and output.casefold() == target:
            raise Problem("invalid_recipe", "Two recipes target the same GLB. Choose a distinct output.", recipe=key)


class Member:
    def __init__(self, plan, item, doc):
        self.plan, self.item, self.doc = plan, item, doc

    def state(self):
        item = self.item
        return {
            "imports": self.plan.name,
            "registered": item.key in self.plan.old,
            "status": item.state,
            "sha256": item.before,
            "changes": item.changes,
            **({"checkOnly": True} if item.check_only else {}),
            **({"changedTextures": item.textures} if item.textures else {}),
        }

    def check(self):
        plan = self.plan
        if sha256(fbx.regular(plan.path, plan.rules)) != plan.raw_hash:
            raise Problem("changed", "The import manifest changed. Preview again.")
        fresh = fbx_batch.Plan(plan.path, plan.raw_hash, self.doc, plan.binary, member=self.item.key)
        if fresh.stamp != plan.stamp:
            raise Problem("changed", "FBX inputs, the model or its import lock changed. Preview again.")
        ownership(fresh, self.doc["imports"], fresh.items[0])

    def publish(self, file, report):
        from .fbx_publish import commit

        self.check()
        if sha256(self.plan.rules.guard(file)) != report["sha256"] or file.stat().st_nlink != 1:
            raise Problem("changed", "The staged FBX result changed. Preview again.")
        self.item.report, self.item.staged = report, file
        self.item.check_only = False
        self.plan.dirty = [self.item]  # Includes an explicitly authorized --replace.
        commit(self.plan, file.parent)
