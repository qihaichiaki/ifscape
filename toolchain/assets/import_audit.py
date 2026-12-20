"""Check the explicitly selected production receipts against the game going to players."""

from __future__ import annotations

from pathlib import Path

from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem, check_folder_name, parse_object
from toolchain.workspace.workspace import direct_policy

from . import fbx, fbx_batch


def _manifest(project, value):
    raw = Path(value)
    path = raw if raw.is_absolute() else project.path / raw
    if (
        not path.is_relative_to(project.path / "art")
        or ".." in path.parts
        or path.suffix.lower() != ".json"
        or path.name.lower().endswith(".lock.json")
    ):
        raise Problem("invalid_recipe", "Use a project import manifest such as art/imports.json.", file=str(value))
    for part in path.relative_to(project.path).parts:
        check_folder_name(part)
    return fbx.regular(path, direct_policy())


class ImportAudit:
    """No author tools or implicit discovery. One fingerprint per complete, selected import set."""

    def __init__(self, project, manifests, *, resources=None):
        self.project = project
        self.manifests = []
        self.outputs = {}
        self.issues = []
        signatures = {}
        receipts = {}
        self.assets = {}
        for value in manifests:
            path = _manifest(project, value)
            name = path.relative_to(project.path).as_posix()
            if name in signatures:
                raise Problem("invalid_recipe", "Select each import manifest only once.", file=name)
            try:
                raw = path.read_bytes()
                plan = fbx_batch.Plan(
                    path, digest(raw), parse_object(raw, name), None, audit_project=project, resources=resources
                )
            except Problem as exc:
                exc.details.setdefault("imports", name)
                raise
            self.manifests.append(name)
            signatures[name] = plan.stamp
            # This identity travels with the delivery. Use canonical recipe
            # contents rather than local paths or checkout line endings.
            receipts[name] = fingerprint(plan.records())
            for item in plan.items:
                output = item.spec["output"]
                if output.casefold() in self.outputs:
                    raise Problem(
                        "invalid_recipe",
                        "Choose one owner for each imported model.",
                        file=output,
                        imports=[self.outputs[output.casefold()]["manifest"], name],
                    )
                row = dict(
                    manifest=name,
                    recipe=item.path.relative_to(project.path).as_posix(),
                    source=item.source.relative_to(project.path).as_posix(),
                    output=output,
                    status=item.state,
                )
                self.outputs[output.casefold()] = row
                if output.startswith("assets/"):
                    self.assets[output] = item.before
                if item.state != "current":
                    if item.changes:
                        row["changes"] = item.changes
                    if item.textures:
                        row["changedTextures"] = item.textures[:12]
                        row["textureFiles"] = {
                            k: item.images[k].relative_to(project.path).as_posix()
                            for k in item.textures[:12]
                            if k in item.images
                        }
                    if item.check_only:
                        row["checkOnly"] = True
                    self.issues.append(row)
            for key in plan.detached:
                self.issues.append(dict(manifest=name, entry=key, status="detached"))
        self.stamp = fingerprint(signatures)
        self.proof = dict(manifests=len(signatures), models=len(self.outputs), identity=fingerprint(receipts))

    def report(self, *, audit=None, top=6):
        def detail(row):
            if audit is None or "output" not in row:
                return row
            scenes = [scene for scene, files in audit.by_scene.items() if row["output"] in files]
            return {**row, "scenes": scenes[:top], "sceneCount": len(scenes)}

        return {
            **self.proof,
            "files": self.manifests,
            "issueCount": len(self.issues),
            "issues": [detail(row) for row in self.issues[:top]],
        }

    def require(self, *, resources=None):
        if self.issues:
            raise Problem(
                "stale_imports",
                "The selected import sets do not match the game. Review asset blender <manifest> --status, "
                "refresh the import records, then package again.",
                imports=self.report(),
            )
        if resources is not None:
            for name, expected in self.assets.items():
                if resources.get(name) != expected:
                    raise Problem(
                        "changed_imports",
                        "Player data does not match the verified model. Rebuild before packaging.",
                        file=name,
                    )

    def verify(self):
        # Never trust the first snapshot while compression is under way.
        fresh = ImportAudit(self.project, self.manifests)
        fresh.require()
        if fresh.stamp != self.stamp or fresh.proof != self.proof:
            raise Problem(
                "changed_imports", "Imports changed during packaging. Check the selected manifests and try again."
            )
