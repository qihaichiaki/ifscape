"""Preserve selected authored offsets while sculpting the terrain below them."""

import numpy as np

from .composition import UNIT_BOX
from .document import require
from .model_swap import measure
from .terrain_window import heights
from .transforms import pose


LIMIT = 128
NEAR = 0.15


def page_args(params):
    view = params.get("contacts", {})
    require(isinstance(view, dict) and view.keys() <= {"query", "start", "limit"}, "请检查贴地列表参数。")
    query, start, limit = view.get("query", ""), view.get("start", 0), view.get("limit", 64)
    require(
        isinstance(query, str)
        and len(query) <= 256
        and type(start) is int
        and start >= 0
        and type(limit) is int
        and 1 <= limit <= LIMIT,
        "请检查贴地筛选词与分页范围。",
    )
    return query.strip().casefold(), start, limit


class Contacts:
    def __init__(self, grid):
        doc = grid.session.doc
        self.surface = s = grid.surface
        self.objects = entities = doc.current["entities"]
        fixed = {link[key] for link in grid.source.get("joints3d", []) for key in ("a", "b")}
        parents = {v.get("parent") for v in entities.values()}
        self.index = {}
        coordinates = []
        for key in doc.rows:
            obj = entities[key]
            if key in grid.ids or key in fixed or obj.get("parent") or not obj.get("visible", True):
                continue
            mesh = obj.get("mesh") or {}
            if (not mesh and key not in parents) or mesh.get("instances"):
                continue
            if (obj.get("body3d") or {}).get("type", "static") != "static":
                continue
            x, _, z = obj["position"]
            if float(s.x[0]) <= x <= float(s.x[-1]) and float(s.z[0]) <= z <= float(s.z[-1]):
                self.index[key] = len(coordinates)
                coordinates.append((x, z))
        self.keys = tuple(self.index)
        self.chosen = []
        self.boxes = {item["path"]: item["box"] for item in grid.session.files if item.get("box")}
        self.boxes.update({"@cube": UNIT_BOX, "@sphere": UNIT_BOX})
        self.near = {}
        if coordinates:
            self.x, self.z = np.array(coordinates, dtype=float).T
            self.before = heights(s, self.x, self.z)
            self.delta = np.zeros_like(self.before)

    def update(self):
        if self.index:
            self.delta = heights(self.surface, self.x, self.z) - self.before

    def selection(self, keys):
        require(
            isinstance(keys, list)
            and len(keys) <= LIMIT
            and all(isinstance(k, str) for k in keys)
            and len(keys) == len(set(keys)),
            f"贴地最多选择 {LIMIT} 个不同的根物件。",
        )
        for key in keys:
            require(key in self.index, "请选择地形内独立、可见且无关节的静态根物件。", "invalid_contact", id=key)
        return list(keys)

    def contact(self, key):
        if key in self.near:
            return self.near[key]
        row = self.objects[key]
        y = self.before[self.index[key]]
        pivot = row["position"][1] - y
        model = (row.get("mesh") or {}).get("model")
        gap = pivot
        if abs(pivot) > NEAR and model in self.boxes:
            rx, _, rz = row["rotation"]
            if not rx and not rz:
                # Upright props only rotate in XZ. Avoid assembling complete
                # world matrices for large planted groups of static meshes.
                bottom = pivot + min(row["scale"][1] * p[1] for p in self.boxes[model])
            else:
                position, axes, _ = pose(self.objects, key, {})
                bottom = measure(model, self.boxes[model], position, axes, "base")["anchor"][1] - y
            if abs(bottom) < abs(gap):
                gap = bottom
        self.near[key] = float(gap)
        return float(gap)

    def item(self, key):
        while key in self.objects and self.objects[key].get("parent"):
            key = self.objects[key]["parent"]
        i = self.index.get(key)
        if i is not None and abs(self.delta[i]) >= 0.001:
            gap = self.contact(key)
            return dict(
                id=key,
                near=abs(gap) <= NEAR,
                gap=gap,
                delta=float(self.delta[i]),
                position=list(self.objects[key]["position"]),
            )

    def page(self, query, start, limit):
        rows = []
        if self.index:
            for i in np.flatnonzero(abs(self.delta) >= 0.001):
                key = self.keys[i]
                if not query or query in key.casefold():
                    rows.append((abs(self.contact(key)) > NEAR, -abs(self.delta[i]), key))
        rows.sort()
        page = [self.item(key) for _, _, key in rows[start : start + limit]]
        return dict(
            items=page,
            start=start,
            total=len(rows),
            follow=self.chosen.copy(),
            near=sum(not far for far, _, _ in rows),
            maxFollow=LIMIT,
        )

    def positions(self):
        for key in self.chosen:
            dy = float(self.delta[self.index[key]])
            if dy:
                x, y, z = self.objects[key]["position"]
                yield {"id": key, "position": [x, y + dy, z]}

    def apply(self, main):
        if self.chosen:
            rows = {row["id"]: row for row in main["entities"]}
            for change in self.positions():
                rows[change["id"]]["position"] = change["position"]
