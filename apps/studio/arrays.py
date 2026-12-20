"""World-space repeated groups shared by the visual planner and headless operations."""

from bisect import bisect_right
from math import atan2, degrees, dist, hypot, isclose

from .document import require, valid_value, ZERO
from .transforms import UNITS, angles, cross, matrix, mul, parent_pose, pose, rotation, to_local

MAX_ROWS = 1024
MAX_NODES = 4096
MAX_POINTS = 128
EPS = 1e-6


def samples(sites, count):
    # A fixed stride aliases the column count on a regular grid. Keep
    # endpoints, then give each spare slot to the least covered area.
    chosen = [len(sites) - 1]
    nearest = [dist(point, sites[0]) for point in sites]
    if count > 1:
        chosen.insert(0, 0)
        nearest[0] = -1
    while len(chosen) < count:
        point = sites[chosen[-1]]
        nearest[chosen[-1]] = -1
        nearest = [min(d, dist(p, point)) for d, p in zip(nearest, sites)]
        chosen.append(nearest.index(max(nearest)))
    return sorted(chosen)


def check_size(count, rows, nodes):
    require(count > 0, "阵列须至少新增一份。路线间距不能超过全长。")
    require(
        count * rows <= MAX_ROWS and count * nodes <= MAX_NODES,
        f"每次最多新增 {MAX_ROWS} 行场景对象、展开后至多 {MAX_NODES} 个节点。",
        "too_many_entities",
        size=rows,
        nodes=nodes,
        copies=count,
        limit=min(MAX_ROWS // rows, MAX_NODES // nodes),
    )


def check_vector(value, field):
    require(valid_value(value, ZERO), "请提供三维世界坐标或向量。", field=field)
    return value


def grid(spec, origin, rows, nodes):
    require(
        isinstance(spec, dict) and set(spec) == {"columns", "rows", "columnStep", "rowStep"},
        "请指定行列数和两个步进向量。",
    )
    nx, nz = spec["columns"], spec["rows"]
    require(
        all(type(n) is int and 1 <= n <= MAX_ROWS + 1 for n in (nx, nz)), "行数和列数应为 1 到 1025 的整数，包含原件。"
    )
    check_size(nx * nz - 1, rows, nodes)
    dx, dz = (check_vector(spec[key], key) for key in ("columnStep", "rowStep"))
    x, z = hypot(*dx), hypot(*dz)
    require((nx == 1 or x >= EPS) and (nz == 1 or z >= EPS), "有多列或多行时，对应步进不能为零。")
    if nx > 1 and nz > 1:
        require(hypot(*cross(dx, dz)) > EPS * x * z, "行列步进方向平行，请分开两个方向。")
    sites = [
        ([p + a * i + b * j for p, a, b in zip(origin, dx, dz)], 0) for j in range(nz) for i in range(nx) if i or j
    ]
    return sites, {"kind": "grid", "columns": nx, "rows": nz}


def path(spec, origin, rows, nodes):
    require(isinstance(spec, dict) and set(spec) <= {"points", "spacing", "align", "closed"}, "路线参数无效。")
    points, spacing = spec.get("points"), spec.get("spacing")
    closed, align = spec.get("closed", False), spec.get("align", False)
    require(type(closed) is bool and type(align) is bool, "闭合和转向只能设置为开或关。")
    require(valid_value(spacing, 0) and spacing >= EPS, "请填写大于零的间距，最小 0.000001 米。", field="spacing")
    low = 2 if closed else 1
    require(
        isinstance(points, list) and low <= len(points) <= MAX_POINTS,
        f"请在原件之后指定 {low} 到 {MAX_POINTS} 个途经点。",
    )
    route = [origin, *[check_vector(p, f"points/{i}") for i, p in enumerate(points)]]
    if closed:
        route.append(origin)
    lengths, headings, vectors = [0.0], [], []
    for i, (start, end) in enumerate(zip(route, route[1:])):
        v = [b - a for a, b in zip(start, end)]
        distance = hypot(*v)
        require(
            distance >= EPS and lengths[-1] + distance > lengths[-1], f"第 {i + 1} 段太短，请合并相邻点。", segment=i
        )
        require(not align or hypot(v[0], v[2]) >= EPS, f"第 {i + 1} 段为竖直方向，无法转向。", segment=i)
        vectors.append(v)
        lengths.append(lengths[-1] + distance)
        headings.append(degrees(atan2(v[0], v[2])))

    # Carry the remainder through every bend. A knot uses the outgoing
    # tangent. On a closed route, never duplicate the source at the seam.
    total = lengths[-1]
    ratio = total / spacing
    exact = isclose(ratio, round(ratio), rel_tol=0, abs_tol=1e-12)
    count = round(ratio) - int(closed) if exact else int(ratio)
    check_size(count, rows, nodes)
    sites = []
    for n in range(1, count + 1):
        d = min(n * spacing, total)
        i = min(len(vectors) - 1, bisect_right(lengths, d + spacing * 1e-12) - 1)
        t = max(0, (d - lengths[i]) / (lengths[i + 1] - lengths[i]))
        site = [p + t * delta for p, delta in zip(route[i], vectors[i])]
        yaw = (headings[i] - headings[0] + 180) % 360 - 180 if align else 0
        sites.append((site, yaw))
    return sites, {"kind": "path", "length": total, "spacing": spacing, "closed": closed, "align": align}


def surface_turn(yaw, normal):
    turn = rotation([0, yaw, 0])
    if normal:
        # Shortest arc from world Y to the sampled normal. Yaw around
        # that new up axis, preserving the authored tilt of each root.
        axis = [normal[2], 0, -normal[0]]
        tilt = []
        for v in UNITS:
            c = cross(axis, v)
            tilt.append([i + j + k / (1 + normal[1]) for i, j, k in zip(v, c, cross(axis, c))])
        turn = matrix(tilt, turn)
    return turn


def place_root(objects, key, cache, origin, site, yaw, normal=None, factor=1, *, row=None):
    """Keep each branch rigid. Children inherit the copied local transforms."""
    p, axes, orientation = pose(objects, key, cache)
    delta = [(x - y) * factor for x, y in zip(p, origin)]
    result = {}
    turn = UNITS
    if yaw or normal:
        turn = surface_turn(yaw, normal)
        delta = mul(turn, delta)
        world = angles(matrix(turn, orientation))
        local = to_local(objects, key, "rotation", world, cache)
        parent = objects[key].get("parent")
        if parent:
            # A nonuniform or mirrored ancestor can make a world-space
            # turn impossible with only a rotation on this local node.
            basis = matrix(parent_pose(objects, objects[key], cache)[1], rotation(local))
            for expected, axis, scale in zip(matrix(turn, axes), basis, objects[key]["scale"]):
                error = hypot(*(a - b * scale for a, b in zip(expected, axis)))
                require(
                    error <= EPS * hypot(*expected),
                    f"{key} 的父级缩放会改变阵列形状。请一并复制父级或关闭转向。",
                    "incompatible_scale",
                    id=key,
                )
        result["rotation"] = [round(v, 8) for v in local]
    if factor != 1:
        result["scale"] = check_vector([round(v * factor, 8) for v in objects[key]["scale"]], "scale")
        require(all(abs(v) >= EPS for v in result["scale"]), "变化后的缩放过小，请增大最小倍率。")
    if row is not None and (body := objects[key].get("body3d")) is not None:
        # Primitive sizes and both offsets are measured in metres. Mesh
        # vertices already inherit instance scale. Keep inherited keys sparse.
        fields = ["offset", "localOffset"]
        if body.get("shape") != "mesh":
            fields.append("size")
        for field in fields:
            old = body.get(field, [1, 1, 1] if field == "size" else ZERO)
            raw = mul(turn, old) if field == "offset" else old
            value = [round(v * factor, 8) for v in raw]
            if value != old:
                result.setdefault("body3d", dict(row.get("body3d") or {}))[field] = value
    end = [p + d for p, d in zip(site, delta)]
    if end != p:
        local = to_local(objects, key, "position", end, cache)
        result["position"] = check_vector([round(v, 8) for v in local], "position")
    return result
