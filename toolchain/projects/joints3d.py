"""Scene-local rigid body constraint diagnostics after prefab expansion."""

from toolchain.projects.prefabs import pointer
from toolchain.projects.validate import number, vector

FIELDS = frozenset("id type a b anchor axis limits motor enabled collide breakForce breakTorque".split())


def check_joints(check, rows, bodies):
    if not isinstance(rows, list):
        check.issue("/joints3d", "expected an array")
        return
    ids, pairs = set(), set()
    for index, row in enumerate(rows):
        path = f"/joints3d/{index}"
        if not isinstance(row, dict):
            check.issue(path, "expected a joint definition")
            continue
        for field in sorted(row.keys() - FIELDS):
            check.issue(path + "/" + pointer(field), "unknown joint field")
        name = row.get("id")
        if not isinstance(name, str) or not name or name in ids:
            check.issue(path + "/id", "expected a unique nonempty joint id")
        else:
            ids.add(name)
        kind = row.get("type")
        if kind not in ("hinge", "slider", "fixed", "ball"):
            check.issue(path + "/type", "expected hinge, slider, fixed or ball")
        check.fields(
            path,
            row,
            vectors={"anchor": 3, "axis": 3, "limits": 2},
            flags="collide enabled",
            numbers="breakForce breakTorque",
        )
        check.ranges(path, row, nonnegative="breakForce breakTorque")
        if "anchor" not in row:
            check.issue(path + "/anchor", "expected world anchor")
        dynamic = False
        found = []
        for end in ("a", "b"):
            key = row.get(end)
            if not isinstance(key, str) or key not in bodies or bodies[key].get("sensor"):
                check.issue(path + "/" + end, "expected a root body3d without sensor")
                continue
            found.append(key)
            if bodies[key].get("type") == "dynamic":
                dynamic = True
                if bodies[key].get("lockRotation", True):
                    check.issue(path + "/" + end, f"set lockRotation=false on {key!r}")
        if len(found) == 2:
            pair = tuple(sorted(found))
            if pair[0] == pair[1] or pair in pairs:
                check.issue(path + "/b", "expected two different bodies not already connected")
            pairs.add(pair)
            if not dynamic:
                check.issue(path, "at least one endpoint must be dynamic")
        if kind not in ("hinge", "slider"):
            for field in ("axis", "limits", "motor"):
                if field in row:
                    check.issue(path + "/" + field, "only hinge or slider supports this field")
            continue
        axis = row.get("axis")
        if vector(axis, 3) and not 1e-12 < sum(x * x for x in axis) <= 3.4e38:
            check.issue(path + "/axis", "expected a finite nonzero axis")
        limits = row.get("limits")
        if vector(limits, 2):
            lo, hi = limits
            if not lo <= 0 <= hi or not lo < hi or (kind == "hinge" and not -180 <= lo < hi <= 180):
                check.issue(path + "/limits", "span zero with distinct ends, hinge within -180..180 degrees")
        if "motor" in row:
            motor = check.obj(path, row, "motor")
            if motor.keys() != {"speed", "maxForce"}:
                check.issue(path + "/motor", "expected speed and maxForce")
            for key in ("speed", "maxForce"):
                if key in motor and not number(motor[key]):
                    check.issue(path + "/motor/" + key, "expected a finite number")
            check.ranges(path + "/motor", motor, positive="maxForce")
