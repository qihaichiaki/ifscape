"""Scene lighting and budget inspection without serializing every mesh."""

from toolchain.assets.iblfile import inspect_probe
from toolchain.assets.irradiance import HEADER, LIMIT, STRIDE, inspect_field
from toolchain.assets.look import inspect_look
from toolchain.projects.project import Problem

from .asset_source import mounted
from .document import entity_path, require
from . import caustics

GRADE = ("filmic", "warmth", "tint", "contrast", "exposure", "saturation", "vignette", "look", "lookStrength")
FORMATS = (".ibl", ".look", ".irradiance")
SUN = ("sun", "direction", "intensity", "ground", "sunSize", "clouds", "cloudScale")


def describe():
    return {
        "only": ["lights", "looks", "irradiance", "caustics"],
        "caustics": caustics.describe(),
        "atmosphere": {
            "op": "lighting.sample",
            "args": {
                "environment": {"sun": "#ffffff", "intensity": 9, "atmosphere": {"scale": 28, "skyLight": 2}},
                "image": True,
            },
            "sun": list(SUN),
            "settings": "D3D12。atmosphere 对象合并到当前草稿，false 关闭。按 changes 整组提交 edit。"
            "scale 表示每世界米的光学米数。seaLevel 为世界 Y 坐标。白色日光从强度 9 起试。",
            "stats": "lighting.atmosphere 给出 enabled、altitudeKm、sunElevation 和更新标记。省略时宿主使用手工天空。",
        },
        "temporal": {
            "op": "lighting.sample",
            "args": {"environment": {"renderScale": 0.75}, "image": True},
            "settings": "renderScale 0.5..1, temporalAA boolean, temporalSharpness 0..1. Only D3D12 scales the input.",
            "compare": "Sample again at renderScale=1 with the same camera and ticks. Compare the output PNGs at 1:1.",
            "sizes": "Read result.lighting.temporal (inputSize, outputSize, upscaling). Single frames have no temporal history. Check continuous play separately in runtime.temporal.",
            "apply": "Submit nonempty result.changes to edit at the same revision.",
        },
        "positionLight": {
            "op": "aimLight",
            "args": {
                "point": [640, 360],
                "view": "scene",
                "orbit": {"azimuth": -32, "elevation": 28, "distance": 2.5},
                "light": {"cone": 18, "intensity": 10},
                "image": True,
            },
            "target": "One of point (visible model pixel), target (object id), at (world [x,y,z]).",
            "source": "Omit id for a new spot. Supply id to adjust an existing light. A point light needs cone>0 to aim.",
            "pose": "Keep existing position, set world position, use fromPoint (pixel, offset toward camera defaults to 0.08 m), or orbit around target. Degrees from lens, right positive.",
            "apply": "Submit result.add to compose or result.changes to edit at the same revision if nonempty.",
            "coverage": "Metres across the beam normal plane, clipped to range. Does not account for occlusion.",
        },
        "reflections": {
            "trial": {
                "op": "sequence.sample",
                "args": {
                    "at": 0,
                    "basis": "live",
                    "keys": [{"at": 0, "environment": {"reflections": 0.7}}],
                    "image": True,
                },
            },
            "compare": "Sample with reflections=0 at the same scene, ticks and generation. Compare result.png.",
            "runtime": "runtime.reflections reports the current frame. Read method, supported and enabled.",
            "methods": {
                "dxr": "Uses the stronger response after roughness filtering. Material mirrors persist at reflections=0, independent of mirrorScale.",
                "screen": "Uses reflectionThickness. A shared planar mirror takes precedence.",
            },
        },
        "diffuseGI": {
            "op": "lighting.sample",
            "args": {
                "environment": {
                    "diffuseGI": {
                        "grid": [8, 3, 7],
                        "spacing": [0.8, 0.9, 0.8],
                        "at": [-2.8, 0.5, -2.4],
                        "response": 0.18,
                    }
                },
                "image": True,
            },
            "compare": "DXR uses live GI before a baked field. Compare diffuseGI=false for baked only, irradianceBlend=0 for neither.",
            "scroll": "fixed (default), xz or xyz. Follow camera3d.target in whole cells. Keep at as the authored lattice origin.",
            "period": "1 to 8 renders per stationary probe update. New probes refresh immediately. A fresh trial uses two passes.",
            "lightingLayout": "Pass lightingLayout:true for an optional GPU readback. Live DXR irradiance.adjustments contains [index,dx,dy,dz,inactive] in metres from the current grid.",
            "fit": {
                "args": {"fit": {"ids": ["floor", "ceiling"], "mode": "room", "grid": [8, 3, 8]}},
                "mode": "room subdivides the world bounds. floor places points above the top, with optional height in metres.",
                "grid": "Omit grid to keep live, baked or default [8,3,8] point counts. Use fit or environment.diffuseGI.",
                "tracking": "Optional scroll and period override the current settings. Fit chooses the base lattice before tracking.",
            },
            "apply": "Read result.lighting.irradiance.origin and offset, then use edit with result.changes at the same revision. Check lighting.runtime.irradiance for live shift, retained, updated and rays.",
        },
        "samples": {"only": "irradiance", "file": "<path>", "layer": 0, "offset": 0, "limit": 24},
        "probeStatus": "Optional status=relocated or inactive filters baked points before pagination. nominal is the grid point. position includes the sample's offset in metres. Inactive points do not contribute.",
        "space": "world",
        "layerAxis": "y",
        "order": "x + nx * (y + ny * z)",
        "edit": "/environment/",
    }


def info(file, root):
    path = file.relative_to(root).as_posix()
    if (
        not path.startswith("assets/")
        or not path.endswith(FORMATS)
        or len(path.encode("utf-8")) > 240
        or any(p.startswith(".") or p.endswith((".", " ")) for p in path.split("/"))
    ):
        return {}
    try:
        if path.endswith(".irradiance"):
            return {"irradiance": inspect_field(file)}
        if path.endswith(".look"):
            metadata = inspect_look(file)
            return {"look": {k: metadata[k] for k in ("edge", "space", "minimum", "maximum")}}
        metadata = inspect_probe(file)
    except (ValueError, OSError):
        # The whole-project validator reports malformed inputs. Do not
        # advertise them as valid drag sources in an offline session.
        return {}
    return {"probe": {"size": metadata["size"], "levels": metadata["levels"]}}


def field_samples(session, name, layer, offset, limit, status=None):
    require(isinstance(name, str) and name.endswith(".irradiance"), "请选择 .irradiance 文件。")
    require(status in (None, "relocated", "inactive"), "采样点状态可选 relocated 或 inactive。")
    try:
        file, digest = mounted(session, name, limit=HEADER.size + STRIDE * LIMIT)
        key, data = getattr(session, "_field_samples", (None, None))
        if digest != key:
            # Keep one decoded field for paging. The digest is still checked
            # on each request so a stale mount cannot describe new pixels.
            data = inspect_field(file, detail=True)
            mounted(session, name, limit=HEADER.size + STRIDE * LIMIT)
            session._field_samples = (digest, data)
    except (OSError, ValueError) as exc:
        raise Problem("invalid_asset", "无法读取间接光场。", file=name, reason=str(exc)) from exc
    nx, ny, nz = data["grid"]
    require(layer is None or (type(layer) is int and 0 <= layer < ny), "请检查高度层从 0 开始的序号。", layers=ny)
    samples = data["samples"]
    indices = (
        range(data["points"]) if layer is None else [n % nx + nx * (layer + ny * (n // nx)) for n in range(nx * nz)]
    )
    if status == "inactive":
        indices = [i for i in indices if samples[i]["inactive"]]
    elif status == "relocated":
        indices = [i for i in indices if not samples[i]["inactive"] and any(samples[i]["offset"])]
    items = []
    for index in indices[offset : offset + limit]:
        xyz = [index % nx, (index // nx) % ny, index // (nx * ny)]
        nominal = [v + k * step for v, k, step in zip(data["origin"], xyz, data["spacing"])]
        row = samples[index]
        position = [a + b for a, b in zip(nominal, row["offset"])]
        items.append(dict(row, index=index, cell=xyz, nominal=nominal, position=position))
    return {
        "file": name,
        "irradiance": {k: v for k, v in data.items() if k != "samples"},
        "total": len(indices),
        "items": items,
    }


def listing(session, args):
    doc = session.doc
    require(doc.three, "请选择三维场景。")
    offset, limit, query = args.get("offset", 0), args.get("limit", 24), args.get("query", "")
    only = args.get("only", "lights")
    if only == "caustics":
        return caustics.plan(session, args)
    detail = only == "irradiance" and "file" in args
    maximum = LIMIT if detail else 100
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= maximum, "请检查分页范围。")
    require(isinstance(query, str), "请提供筛选关键字。")
    terms = query.casefold().split()
    require(only in ("lights", "looks", "irradiance"), "请选择灯光 lights、调色表 looks 或间接光场 irradiance。")
    require(detail or not ({"file", "layer", "status"} & args.keys()), "查看采样点请提供 only=irradiance 和 file。")
    env = doc.current["environment"]
    if only == "irradiance":
        result = {
            "revision": session.revision,
            "scene": doc.scene,
            "environment": {k: v for k, v in env.items() if k.startswith("irradiance") or k == "diffuseGI"},
        }
        if detail:
            require(not terms, "采样点请用 layer、offset 和 limit 筛选。")
            result.update(field_samples(session, args["file"], args.get("layer"), offset, limit, args.get("status")))
        else:
            fields = [
                row for row in session.files if "irradiance" in row and all(t in row["path"].casefold() for t in terms)
            ]
            result.update(total=len(fields), items=fields[offset : offset + limit])
        return result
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
            **{k: env[k] for k in SUN},
            "atmosphere": env["atmosphere"],
            **{k: env[k] for k in ("renderScale", "temporalAA", "temporalSharpness")},
            **{k: v for k, v in env.items() if k.startswith(("ibl", "mirror", "mist", "irradiance"))},
            **{k: env[k] for k in ("reflections", "reflectionDistance", "reflectionThickness", "reflectionRoughness")},
            "pointShadowLimit": env["pointShadowLimit"],
            "diffuseGI": env["diffuseGI"],
            "caustics": env["caustics"],
        },
    }
    frame = session.runtime
    if frame.get("scene") == doc.scene and frame.get("content") == doc.content:
        stage = frame.get("resources", {}).get("gpu", {}).get("stage", {})
        fields = (
            "localLights",
            "lights",
            "scatteringLights",
            "probes",
            "lightOverflow",
            "gridLights",
            "clusters",
            "lightUploadBytes",
            "indirectShadows",
            "indirectOverflow",
            "spotShadows",
            "shadowMethod",
            "shadowLights",
            "pointShadowSupported",
            "pointShadows",
            "pointShadowLimit",
            "pointShadowSize",
            "pointShadowOverflow",
            "projectors",
            "projectorOverflow",
            "volumeLights",
            "volumeOverflow",
            "probeVolumes",
            "reflectionDraws",
            "reflections",
            "targetBytes",
            "probeCount",
            "probeBytes",
            "color",
            "irradiance",
            "caustics",
            "atmosphere",
            "temporal",
        )
        result["runtime"] = {"frame": frame.get("frame"), **{k: stage[k] for k in fields if k in stage}}
    return result
