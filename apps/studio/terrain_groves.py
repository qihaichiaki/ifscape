"""Give a derived terrain its own editable scatter recipes and immutable streams."""

from collections import OrderedDict
from pathlib import PurePosixPath

from toolchain.assets.instances import HEADER, RECORD, compile_instances
from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem

from . import composition, instance_assets, instance_bake
from .collision_mesh import mounted_bytes, MAX_BYTES
from .document import require


MAX_REPLANT = 16


class Groves:
    def __init__(self, grid):
        self.grid = grid
        session = grid.session
        self.sources = {}
        self.info = {}
        self.cache = OrderedDict()
        self.replanted = {}
        self.chosen = []
        sizes = {item["path"]: item.get("bytes", 0) for item in session.files if item["type"] == "instances"}
        for key, row in session.doc.rows.items():
            file = (row.get("mesh") or {}).get("instances", "")
            if not isinstance(file, str) or not file.startswith("assets/instances/grove_"):
                continue
            try:
                source = instance_bake.stored(session, key)
            except (Problem, OSError, ValueError) as exc:
                # Keep arbitrary or stale assets unchanged and make the reason visible.
                self.info[key] = dict(id=key, editable=False, reason=str(exc))
                continue
            self.sources[key] = source
            spec = source["copy"]["scatter"]
            target = spec.get("target")
            valid = (
                spec.get("surface") == "terrain"
                and isinstance(target, str)
                and target in grid.ids
                and not grid.partitioned
            )
            count = max(0, (sizes.get(file, 0) - HEADER.size) // RECORD.size)
            self.info[key] = dict(id=key, editable=True, canReplant=valid, count=count)
        self.signature = {key: r["instances"]["recipeSource"] for key, r in self.sources.items()}

    def verify(self):
        for key, expected in self.signature.items():
            current = instance_bake.stored(self.grid.session, key)
            require(
                current["instances"]["recipeSource"] == expected,
                "地形试算后散布配方已更改，请重新载入。",
                "recipe_conflict",
                id=key,
            )

    def selection(self, keys):
        require(
            isinstance(keys, list)
            and len(keys) <= MAX_REPLANT
            and all(isinstance(k, str) and self.info.get(k, {}).get("canReplant") for k in keys)
            and len(set(keys)) == len(keys),
            f"请选用这份地形关联的可编辑散布组，最多 {MAX_REPLANT} 组。",
            "invalid_groves",
        )
        return keys.copy()

    def generate(self, key):
        source = self.sources[key]
        session = self.grid.session
        plan = composition.plan(session, {"copy": source["copy"]}, terrain=self.grid)
        data = instance_assets.draft(session, plan, {"clusterSize": source["instances"]["clusterSize"]})
        mesh = session.doc.rows[key]["mesh"]
        require(
            dict(data["mesh"], instances=source["file"]) == mesh,
            "散布原件的模型或材质已改变，请从新原件散布。",
            "recipe_conflict",
            id=key,
        )
        return compile_instances(data["source"]["instances"], data["clusterSize"])

    def update(self, keys, strokes):
        result = {}
        if keys and self.grid.editor.authored:
            stamp = fingerprint(strokes)
            for key in keys:
                token = (stamp, key)
                if token not in self.cache:
                    self.cache[token] = self.generate(key)
                    if len(self.cache) > MAX_REPLANT * 2:
                        self.cache.popitem(last=False)
                self.cache.move_to_end(token)
                result[key] = self.cache[token]
        self.replanted = result
        self.chosen = keys

    def report(self):
        items = []
        for key, item in self.info.items():
            if key in self.replanted:
                raw = self.replanted[key]
                item = dict(item, placed=HEADER.unpack_from(raw)[1], sha256=digest(raw))
            items.append(item.copy())
        return {"items": items, "replant": self.chosen.copy(), "maxReplant": MAX_REPLANT}

    def outputs(self, main, scene):
        if not self.sources:
            return
        rows = {row["id"]: row for row in main["entities"]}
        for key, source in self.sources.items():
            raw = self.replanted.get(key)
            if raw is None:
                raw = mounted_bytes(self.grid.session, source["file"], MAX_BYTES)
            asset_hash = digest(raw)
            label = PurePosixPath(source["file"]).stem[:43]
            stem = label + "_" + fingerprint([scene, key, asset_hash])[:14]
            file, recipe = instance_bake.available(self.grid.project, stem)
            mesh = rows[key]["mesh"]
            mesh["instances"] = file
            base = {k: v for k, v in mesh.items() if k != "instances"}
            author = instance_bake.recipe_bytes(
                scene, key, file, asset_hash, source["copy"], base, source["instances"]["clusterSize"]
            )
            yield file, raw
            yield recipe, author
