"""Scene lighting and budget inspection without serializing every mesh."""

from toolchain.assets.iblfile import inspect_probe
from toolchain.assets.look import inspect_look

from .document import entity_path, require

GRADE = ("filmic", "warmth", "tint", "contrast", "exposure", "saturation", "vignette", "look", "lookStrength")


def info(file, root):
    path = file.relative_to(root).as_posix()
    if (
        not path.startswith("assets/")
        or not path.endswith((".ibl", ".look"))
        or len(path.encode("utf-8")) > 240
        or any(p.startswith(".") or p.endswith((".", " ")) for p in path.split("/"))
    ):
        return {}
    try:
        if path.endswith(".look"):
            metadata = inspect_look(file)
            return {"look": {k: metadata[k] for k in ("edge", "space", "minimum", "maximum")}}
        metadata = inspect_probe(file)
    except (ValueError, OSError):
        # The whole-project validator reports malformed inputs. Do not
        # advertise them as valid drag sources in an offline session.
        return {}
    return {"probe": {"size": metadata["size"], "levels": metadata["levels"]}}


def listing(session, args):
    doc = session.doc
    require(doc.three, "请选择三维场景。")
    offset, limit, query = args.get("offset", 0), args.get("limit", 24), args.get("query", "")
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, "请检查分页范围。")
    require(isinstance(query, str), "请提供筛选关键字。")
    terms = query.casefold().split()
    only = args.get("only", "lights")
    require(only in ("lights", "looks"), "请选择灯光 lights 或调色表 looks。")
    grade = {key: doc.current["environment"][key] for key in GRADE}
    if only == "looks":
        looks = [
            row
            for row in session.files
            if "look" in row and all(t in (row["path"] + " " + row["look"]["space"]).casefold() for t in terms)
        ]
        return {
            "revision": session.revision,
            "scene": doc.scene,
            "environment": grade,
            "total": len(looks),
            "items": looks[offset : offset + limit],
        }
    count, items = 0, []
    for key, obj in doc.current["entities"].items():
        if "light" not in obj and "probe" not in obj:
            continue
        member = doc.instances.members.get(key)
        text = " ".join(
            (
                key,
                member.name if member else "",
                member.file if member and member.file else "",
                obj.get("light", {}).get("cookie", ""),
                obj.get("probe", {}).get("map", ""),
                "light" if "light" in obj else "",
                "probe" if "probe" in obj else "",
            )
        ).casefold()
        if not all(t in text for t in terms):
            continue
        if offset <= count < offset + limit:
            row = {
                k: obj[k]
                for k in ("id", "parent", "position", "rotation", "scale", "visible", "light", "probe")
                if k in obj
            }
            if member:
                row["instance"] = member.summary()
            items.append({**row, "path": entity_path(key) + "/"})
        count += 1
    result = {
        "scene": doc.scene,
        "revision": session.revision,
        "total": count,
        "items": items,
        "environment": {
            **grade,
            **{k: v for k, v in doc.current["environment"].items() if k.startswith(("ibl", "mirror", "mist"))},
        },
    }
    frame = session.runtime
    if frame.get("scene") == doc.scene and frame.get("content") == doc.content:
        stage = frame.get("resources", {}).get("gpu", {}).get("stage", {})
        fields = (
            "localLights",
            "lightOverflow",
            "gridLights",
            "clusters",
            "lightUploadBytes",
            "indirectShadows",
            "indirectOverflow",
            "spotShadows",
            "projectors",
            "projectorOverflow",
            "volumeLights",
            "volumeOverflow",
            "probeVolumes",
            "reflectionDraws",
            "targetBytes",
            "probeCount",
            "probeBytes",
            "color",
        )
        result["runtime"] = {"frame": frame.get("frame"), **{k: stage[k] for k in fields if k in stage}}
    return result
