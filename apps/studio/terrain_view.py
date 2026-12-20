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
        self.token = self.work = None
        self.draws = {}
        self.memory = 0
        self.files = set()

    def invalidate(self, tiles):
        for pair in tiles:
            self.draws.pop(pair, None)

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
        self.draws.clear()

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
            require(self.loaded, "当前场景未载入任何地块，检查分区跟随点与加载距离。", "terrain_unloaded")
            self.ids = {f"terrain_{self.token}_{x}_{z}": key for (x, z), key in self.loaded.items()}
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

    def stage(self, pair):
        if pair in self.draws:
            return self.draws[pair]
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
        center, raw, _ = tile_models(grid.surface, *pair)
        name = digest(raw) + ".glb"
        if name not in self.files:
            self.write(name, raw)
            self.files.add(name)
            self.memory += len(raw)
        mesh = dict(grid.meshes[pair], model="assets/" + self.root.name + "/" + name)
        ghost = dict(id=self.alias[self.loaded[pair]], position=center, mesh=mesh)
        self.draws[pair] = ghost
        return ghost

    def frame(self, args, *, raw):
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
            or len(self.files) > MAX_MODELS
            or self.memory > MAX_BYTES_STAGED
        ):
            self.close()
        if not self.token:
            self.start()
        active = sorted(grid.editor.dirty & self.loaded.keys())
        staged = len(self.files)
        if active and not original:
            require(
                len(active) <= 64,
                "当前视口一次可试改 64 个已载入地块。请缩短笔迹，或通过 terrain.derive 另存大范围改动。",
                "terrain_preview_limit",
                tiles=len(active),
            )
            try:
                query["hidden"] = [self.loaded[pair] for pair in active]
                query["additions"] = [self.stage(pair) for pair in active]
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
            changed=len(active),
            staged=len(self.files) - staged,
            original=original,
        )
        if "point" in query:
            pick = frame["pick"]
            entity = self.ids.get(pick["id"], pick["id"])
            result["id"] = entity
            world = (pick.get("surface") or {}).get("world")
            if world and entity in grid.ids:
                source = grid.surface
                x, z = [max(source.origin[i], min(world[i], source.origin[i] + source.size[i])) for i in (0, 2)]
                result["hit"] = dict(position=world, point=[x, z], tile=grid.ids[entity])
                if not original:
                    result["hit"]["sample"] = source.sample(x, z)
                    if "radius" in args:
                        result["hit"]["outline"] = outline(source, x, z, args["radius"])
        else:
            for key in ("image", "previewFrame"):
                if key in frame:
                    result[key] = frame[key]
        return result
