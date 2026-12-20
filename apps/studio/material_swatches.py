"""Isolated contact sheets for shared materials and inline trial settings."""

from dataclasses import dataclass

from toolchain.assets.materials import MAPS, resolve
from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem
from . import material_library, thumbnails
from .document import require
from .thumbnail_layout import WIDTH, HEIGHT, COLUMNS, ROWS, LIMIT


@dataclass
class Swatch:
    key: str
    settings: dict
    media: dict
    nodes = ()
    spread = False


class Swatches(thumbnails.Sheet):
    def __init__(self, session, args):
        from toolchain.inspection.swatch import VERSION

        require(thumbnails.supported(session), "当前宿主不能预览独立材质样品。", "unsupported_host")
        items = args.get("items")
        require(
            args.keys() <= {"items", "angle", "shape", "scene", "stamp"}
            and isinstance(items, list)
            and 0 < len(items) <= LIMIT,
            "请指定 1 至 12 个样品。",
        )
        self.angle = args.get("angle", 0)
        self.shape = args.get("shape", "sphere")
        require(type(self.angle) in (int, float) and -360 <= self.angle <= 360, "请指定 -360 到 360 的旋转角度。")
        require(self.shape in ("sphere", "tile"), "样品形状应为 sphere 或 tile。")
        self.bind(session, args)
        resources = session.versions["resources"]
        self.reserved = {name.casefold() for name in resources if name.casefold().startswith("assets/_ifscape_swatch/")}
        library = {}

        def read(name):
            if name not in library:
                library[name] = material_library.load(session, name)["material"]
            return library[name]

        for item in items:
            require(isinstance(item, dict) and set(item) in ({"file"}, {"material"}), "请传入 file 或 material。")
            row = {}
            try:
                if "file" in item:
                    require(isinstance(item["file"], str), "请提供共享材质文件名。")
                    row["file"] = item["file"]
                    settings = read(item["file"])
                    # The user can switch to another tab immediately after
                    # clicking a rendered card. No second read for binding.
                    row.update(material=settings, source=resources[item["file"]])
                else:
                    try:
                        settings = resolve(item["material"], read)
                    except ValueError as exc:
                        raise Problem("invalid_material", str(exc)) from exc
                    material_library.checked(session, settings)
                media = {settings[key]: resources[settings[key]] for key in MAPS if settings.get(key)}
                key = fingerprint(["swatch", VERSION, self.version, self.shape, self.angle, settings, media])
                self.unique.setdefault(key, Swatch(key, settings, media))
                row["key"] = key
            except Problem as exc:
                row.update(reason=str(exc), code=exc.code)
            self.rows.append(row)

    def generated(self):
        # CPU generation and all staging happen outside the authoring lock.
        from toolchain.inspection import swatch

        data = swatch.assets()
        for name in data:
            require(
                name.casefold() not in self.reserved,
                "样品与项目文件同名，已跳过预览。",
                "protected_path",
                file=name,
            )
        return data

    def query(self, items):
        from toolchain.inspection import swatch

        return swatch.sheet(
            [item.settings for item in items],
            columns=COLUMNS,
            rows=ROWS,
            aspect=WIDTH / HEIGHT,
            angle=self.angle,
            shape=self.shape,
        )
