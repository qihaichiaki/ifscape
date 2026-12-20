"""Move verified FBX results and keep their portable import receipts usable."""

from __future__ import annotations

import posixpath

from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem, parse_object

from . import fbx_batch, preflight
from .relocate_paths import conflict, portable


def _require(condition, message):
    if not condition:
        raise Problem("invalid_import_lock", message)


def _read(inputs, name):
    _require(
        name in inputs.hashes and inputs.sizes[name] <= 32 * 1024**2, "Restore the matching FBX recipe or manifest."
    )
    path = inputs.checked(name)
    raw = path.read_bytes()
    if digest(raw) != inputs.hashes[name]:
        raise conflict(name)
    return parse_object(raw, name), raw


def _binding(inputs, lock, moves, pending, changes):
    record, raw = _read(inputs, lock)
    if record.get("format") != fbx_batch.FORMAT:
        return {}, []
    index = portable(record.get("manifest"))
    _require(
        set(record) == {"format", "manifest", "entries", "digest"}
        and index.lower().endswith(".json")
        and index[:-5] + ".lock.json" == lock,
        "Restore the original FBX import manifest and lock.",
    )
    entries = fbx_batch.lock_entries(lock, raw, index)
    doc, _ = _read(inputs, index)
    members = set(fbx_batch.manifest_names(doc))
    recipes, fields = {}, []
    for key, entry in sorted(entries.items()):
        model = entry.get("output") if isinstance(entry, dict) else None
        if not isinstance(model, str) or model not in moves:
            continue
        _require(key in members, "Refresh detached FBX recipes before moving a model.")
        recipe = posixpath.join(posixpath.dirname(index), portable(key))
        spec, _ = _read(inputs, recipe)
        preflight.requirements(inputs.path(recipe), spec)
        signature = entry.get("inputs")
        pointer = "/entries/" + key.replace("~", "~0").replace("/", "~1")
        _require(
            portable(spec.get("source")).lower().endswith(".fbx")
            and not spec.get("fbx", {}).get("motionOnly")
            and spec.get("output") == model
            and model.lower().endswith(".glb")
            and isinstance(signature, dict)
            and signature.get("recipe") == fingerprint(spec)
            and entry.get("sha256") == inputs.hashes[model]
            and not changes.get(model)
            and pending.get((recipe, "/output")) == pending.get((lock, pointer + "/output")) == model,
            "The FBX recipe, GLB or lock changed. Review asset blender --status before moving the model.",
        )
        after = moves[model]
        recipes[recipe] = model
        fields.append({"kind": "fbxOutput", "at": pointer + "/output", "before": model, "after": after})
        entry["output"] = after
        updated = fingerprint({**spec, "output": after})
        fields.append(
            {"kind": "fbxRecipe", "at": pointer + "/inputs/recipe", "before": signature["recipe"], "after": updated}
        )
        signature["recipe"] = updated

    if fields:
        # The filename and recipe hash are the only dependency changes. Never
        # bless newer source art, a changed importer, or edited model bytes.
        updated = fingerprint({"format": fbx_batch.FORMAT, "manifest": index, "entries": entries})
        fields.append({"kind": "fbxLock", "at": "/digest", "before": record["digest"], "after": updated})
    return recipes, fields


def relocate(inputs, moves, edges, changes, blocked):
    pending = {(edge.source, edge.at): edge.target for edge in edges}
    accepted, problems = set(), {}
    for lock in sorted({edge.source for edge in edges if edge.source.endswith(".lock.json")}):
        try:
            recipes, fields = _binding(inputs, lock, moves, pending, changes)
        except Problem as exc:
            if exc.code == "source_conflict":
                raise
            problems[lock] = str(exc)
            continue
        for name, model in recipes.items():
            if (name, "/output") not in accepted:
                changes[name].append({"kind": "fbxRecipe", "at": "/output", "before": model, "after": moves[model]})
                accepted.add((name, "/output"))
        if fields:
            changes[lock].extend(fields)
            accepted.update((lock, field["at"]) for field in fields if field["kind"] == "fbxOutput")
    for edge in edges:
        if (edge.source, edge.at) not in accepted:
            message = "Custom data requires manual review."
            if edge.at == "/output":
                message += " For an FBX recipe, first register the model with an imports manifest."
            blocked.append({**edge.json(), "message": problems.get(edge.source, message)})
