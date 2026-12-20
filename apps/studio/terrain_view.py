"""A temporary player owns every modified mesh. No gameplay state is patched."""

from math import cos, isfinite, sin, tau
from pathlib import Path
from tempfile import TemporaryDirectory

from toolchain.assets.terrain import tile_models
from toolchain.build.identity import digest
from toolchain.projects.project import Problem

from .collision_mesh import mounted_bytes, MAX_BYTES
from .document import require
from .native import check_file, checked
from .terrain_window import Camera, Window, coarse

MAX_MODELS = 256
MAX_BYTES_STAGED = 128 * 1024**2


def outline(s, x, z, radius):
    require(type(radius) in (float, int) and 0.001 <= radius <= 100000, "画笔半径无效。")
    result = []
    for i in range(48):
        u = x + radius * cos(tau * i / 48)
        v = z + radius * sin(tau * i / 48)
        if s.origin[0] <= u <= s.origin[0] + s.size[0] and s.origin[2] <= v <= s.origin[2] + s.size[2]:
            result.append(s.sample(u, v)["position"])
        else:
            result.append(None)
    return result


class Viewport:
    def __init__(self, grid):
        self.grid = grid
        self.window = Window(grid)
        self.names = {pair: name for name, pair in grid.ids.items()}
        self.chunks = {}
        self.token = self.work = None
        self.draws = {}
        self.memory = 0
        self.files = set()
        self.borrowed = set()

    def invalidate(self, tiles):
        for pair in tiles:
            self.draws.pop(pair, None)
        self.window.update(tiles)
        for key in list(self.chunks):
            block, baseline = key
            if not baseline and any(block.includes(*pair) for pair in tiles):
                self.chunks.pop(key)

    def close(self):
        if self.token:
            player = self.host.trials.pop(self.token, None)
            self.token = None
            if player:
                try:
                    player.close()
                except (OSError, Problem):
                    pass
        if self.work:
            self.work.cleanup()
            self.work = None
        self.memory = 0
        self.files.clear()
        self.borrowed.clear()
        self.draws.clear()
        self.chunks.clear()

    def start(self):
        s = self.grid.session
        self.host = s.native
        self.token = self.host.trial(dict(action="open"))["token"]
        try:
            player = self.host.trials[self.token]
            scene = self.grid.entry
            if scene == s.project.game["scene"] and not s.editor_arrival:
                sample = checked(player.session("hold"))
            else:
                sample = self.host.trial(
                    dict(
                        token=self.token, action="seek", recording=dict(scene=scene, arrival=s.editor_arrival, steps=[])
                    )
                )
            require(sample["session"]["scene"] == scene, "当前场景已在启动时切换。", "wrong_scene")
            entities = sample["final"]["entities"]
            self.loaded = {v: k for k, v in self.grid.ids.items() if k in entities}
            require(self.loaded or self.grid.partitioned, "当前场景未载入任何地块。", "terrain_unloaded")
            self.ids = {f"terrain_{self.token}_{x}_{z}": key for (x, z), key in self.names.items()}
            require(not self.ids.keys() & entities.keys(), "临时地块名冲突。")
            self.alias = {value: k for k, value in self.ids.items()}
        except Exception:
            self.close()
            raise

    def write(self, name, raw):
        dest = self.root / name
        check_file(dest, writable=True, allow_missing=True)
        with dest.open("xb") as file:
            file.write(raw)

    def model(self, raw, suffix=".glb"):
        grid = self.grid
        if not self.work:
            path = self.host.data / "assets"
            require(
                path.is_dir()
                and path.resolve() == path
                and self.host.data == Path(self.host.work.name).resolve() / "bin/data",
                "临时资源目录已变化。",
                "rebuild_required",
            )
            self.work = TemporaryDirectory(dir=path, prefix="studio_sculpt_", ignore_cleanup_errors=True)
            self.root = Path(self.work.name)
            for name in ("base.png", "normal.png", "surface.png"):
                self.write(name, mounted_bytes(grid.session, grid.assets + name, MAX_BYTES))
        name = digest(raw) + suffix
        if name not in self.files:
            self.write(name, raw)
            self.files.add(name)
            self.memory += len(raw)
        return "assets/" + self.root.name + "/" + name

    def stage(self, pair, changed):
        grid = self.grid
        key = self.alias[self.names[pair]]
        if not changed:
            x, z = pair
            self.borrowed.add(pair)
            mesh = dict(grid.meshes[pair], model=grid.assets + f"{x}_{z}.glb")
            return dict(id=key, position=grid.centers[pair], mesh=mesh)
        if pair in self.draws:
            return self.draws[pair]
        center, raw, _ = tile_models(grid.surface, *pair)
        mesh = dict(grid.meshes[pair], model=self.model(raw))
        ghost = dict(id=key, position=center, mesh=mesh)
        self.draws[pair] = ghost
        return ghost

    def block(self, block, original):
        key = block, original
        if original and (block, False) in self.chunks and not any(block.includes(*p) for p in self.grid.editor.dirty):
            return self.chunks[block, False]
        if key not in self.chunks:
            center, raw = coarse(self.grid.editor, block, original=original)
            name = self.alias[self.names[block.x, block.z]]
            self.chunks[key] = dict(id=name, position=center, mesh=dict(model=self.model(raw)))
        return self.chunks[key]

    def frame(self, args, *, raw, placement=None):
        grid = self.grid
        s = grid.session
        game = s.doc.docs["game.json"]
        width, height = game["width"], game["height"]
        camera = s.camera_value(args.get("camera3d", s.view["camera"]))
        query = dict(camera3d=camera)
        if "environment" in args:
            fog = args["environment"]
            require(
                isinstance(fog, dict)
                and set(fog) == {"fogStart", "fogEnd", "mistDensity"}
                and all(type(n) in (int, float) and 0 <= n < 1e8 for n in fog.values())
                and fog["fogEnd"] > fog["fogStart"]
                and fog["mistDensity"] == 0,
                "请检查布景雾效。",
            )
            query["environment"] = fog
        if "point" in args:
            point = args["point"]
            require(
                isinstance(point, list)
                and len(point) == 2
                and all(
                    type(n) in (float, int) and 0 <= n < limit and isfinite(n)
                    for n, limit in zip(point, (width, height))
                ),
                "请在画面内选择位置。",
            )
            query.update(point=point, image=False)
        original = args.get("original", False)
        require(type(original) is bool, "请指定是否看原始画面。")
        if self.token and (
            self.host is not s.native
            or self.token not in self.host.trials
            or len(self.files) + len(self.borrowed) > MAX_MODELS
            or self.memory > MAX_BYTES_STAGED
        ):
            self.close()
        if not self.token:
            self.start()
        lens = Camera(camera, width, height)
        groups = {} if original else grid.groves.replanted
        slots = 64 - len(groups) - (len(placement.visuals) if placement else 0)
        missing, blocks = self.window.select(lens, self.loaded, slots=slots)
        active = grid.editor.dirty
        if not original:
            moves = list(grid.contacts.positions())
            if moves:
                query["previews"] = moves
        staged = len(self.files)
        try:
            if blocks:
                query["hidden"] = list(self.loaded.values())
                query["additions"] = [self.block(b, original) for b in blocks]
            else:
                replace = set() if original else active & self.loaded.keys()
                # A view aimed outside an edited world has no blocks.
                if len(replace) > slots:
                    query["hidden"] = [self.loaded[p] for p in sorted(replace)]
                elif replace or missing:
                    query["hidden"] = [self.loaded[pair] for pair in sorted(replace)]
                    query["additions"] = [
                        self.stage(pair, not original and pair in active) for pair in sorted(missing | replace)
                    ]
            for n, (key, data) in enumerate(groups.items()):
                alias = f"grove_{self.token}_{n}"
                self.ids[alias] = key
                mesh = dict(s.doc.rows[key]["mesh"], instances=self.model(data, ".instances"))
                query.setdefault("hidden", []).append(key)
                query.setdefault("additions", []).append(dict(id=alias, mesh=mesh))
            if placement:
                if placement.hidden:
                    query.setdefault("hidden", []).extend(placement.hidden)
                if placement.stream:
                    mesh = dict(placement.visuals[0]["mesh"], instances=self.model(placement.stream, ".instances"))
                    query.setdefault("additions", []).append(dict(id="scatter_" + self.token, mesh=mesh))
                elif placement.visuals:
                    query.setdefault("additions", []).extend(placement.visuals)
        except Exception:
            self.close()
            raise
        player = self.host.trials[self.token]
        if raw and "point" not in query:
            frame = checked(player.preview("observe", (width, height), query=query))
        else:
            frame = checked(player.session("observe", query=query))
        result = dict(
            camera3d=camera,
            width=width,
            height=height,
            loaded=len(self.loaded),
            remote=len(missing),
            grouped=len(blocks),
            stride=blocks[0].stride if blocks else 1,
            changed=len(active & (self.loaded.keys() | missing)),
            staged=len(self.files) - staged,
            original=original,
        )
        if placement:
            result.update(placed=placement.count, instanced=bool(placement.stream))
        if "point" in query:
            pick = frame["pick"]
            entity = self.ids.get(pick["id"], pick["id"])
            result["id"] = entity
            if not original and entity not in grid.ids:
                contact = grid.contacts.item(entity)
                if contact:
                    result["contact"] = contact
            world = (pick.get("surface") or {}).get("world")
            if world and entity in grid.ids:
                source = grid.surface
                x, z = [max(source.origin[i], min(world[i], source.origin[i] + source.size[i])) for i in (0, 2)]
                if blocks:
                    entity = self.names[tuple(source.sample(x, z)["tile"])]
                    result["id"] = entity
                result["hit"] = dict(position=world, point=[x, z], tile=grid.ids[entity])
                if not original:
                    result["hit"]["sample"] = source.sample(x, z)
                    if "trace" in args:
                        points = args["trace"]
                        require(
                            isinstance(points, list)
                            and len(points) <= 512
                            and all(
                                isinstance(p, list)
                                and len(p) == 2
                                and all(
                                    type(n) in (int, float) and 0 <= n < limit for n, limit in zip(p, (width, height))
                                )
                                for p in points
                            ),
                            "中间轨迹最多 512 个画面坐标。",
                        )
                        path = lens.trace(source, points, result["stride"]) if points else []
                        require(path is not None, "笔迹途经地形外部。请缩短笔迹，或从俯视角度绘制。", "terrain_miss")
                        result["hit"]["path"] = path
                    if "radius" in args:
                        result["hit"]["outline"] = outline(source, x, z, args["radius"])
        else:
            for key in ("image", "previewFrame"):
                if key in frame:
                    result[key] = frame[key]
        return result
