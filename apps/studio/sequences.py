"""Sequence3D assets may also be generated from read-only Path3D data."""

import json

from . import track_assets
from .document import CAMERAS, ENVIRONMENT, OCEAN, require

LIMIT = track_assets.LIMIT
budget = track_assets.budget
FIELDS = {"camera3d": CAMERAS["camera3d"], "environment": ENVIRONMENT, "ocean": OCEAN}
READ_ONLY = "此 JSON 不是可编辑的标准序列，原件已保留。请另存为新文件。"


def checked(session, keys):
    # New fields unknown to this editor and non-standard wrappers are read-only.
    # The native decoder also checks both versions before the browser accepts.
    require(isinstance(keys, list) and keys, READ_ONLY, "unsupported_sequence")
    require(len(keys) <= 512 and budget(keys) <= 24000, "序列最多 512 键、24000 个值。", "sequence_limit")
    have_camera = False
    for key in keys:
        require(
            isinstance(key, dict)
            and key.keys() <= FIELDS.keys() | {"at", "ease", "cutFrom"}
            and key.keys() & FIELDS.keys()
            and type(key.get("at")) in (float, int)
            and abs(key["at"]) <= 86400,
            READ_ONLY,
            "unsupported_sequence",
        )
        for k in key.keys() & FIELDS.keys():
            require(isinstance(key[k], dict) and key[k].keys() <= FIELDS[k].keys(), READ_ONLY, "unsupported_sequence")
        if "cutFrom" in key:
            require(
                isinstance(key["cutFrom"], dict) and key["cutFrom"].keys() <= FIELDS["camera3d"].keys(),
                READ_ONLY,
                "unsupported_sequence",
            )
            require(have_camera and "camera3d" in key, "硬切需要同刻新镜头和更早的镜头键。", "invalid_sequence")
        have_camera |= "camera3d" in key
        for field, label in (("ibl", "环境图"), ("look", "查色表")):
            path = key.get("environment", {}).get(field, "")
            require(
                isinstance(path, str)
                and (
                    not path
                    or path.startswith("assets/")
                    and path.lower().endswith("." + field)
                    and path in session.versions["resources"]
                ),
                f"{label}必须使用已载入的 .{field} 路径。",
                "invalid_sequence",
            )
    raw = ("[\n  " + ",\n  ".join(json.dumps(k, ensure_ascii=False, allow_nan=False) for k in keys) + "\n]\n").encode()
    require(len(raw) <= LIMIT, "序列不得超过 512 KiB。", "sequence_limit")
    return raw


def read(session, args):
    require(args.get("kind", "sequence") in ("sequence", "path"), "请选择 sequence 或 path。", "invalid_sequence")
    path_mode = args.get("kind") == "path"
    meta, data = track_assets.read(session, args, "sequence", path_mode=path_mode)
    if "file" not in meta:
        return meta
    if path_mode:
        points = data.get("points") if isinstance(data, dict) else data
        require(
            isinstance(points, list) and 2 <= len(points) <= 128 and budget(data) <= 2048,
            "请选择含 2 到 128 个点的路径。",
            "invalid_sequence_path",
        )
    else:
        checked(session, data)
    return {**meta, "path" if path_mode else "keys": data}


def sample(session, args):
    data = dict(args)
    if "file" in data:
        require("path" not in data and "keys" not in data, "请选择文件或直接传入数据。")
        key = "path" if data.get("kind") == "path" else "keys"
        data[key] = read(session, data)[key]
        data.pop("kind", None)
        data.pop("file")
    if "keys" in data:
        checked(session, data["keys"])
    other = {k: v for k, v in data.items() if k != "keys"}
    require(budget(other) <= 4096, "序列采样参数过大。", "sequence_limit")
    return data


def draft(session, args, actor):
    return track_assets.Draft(session, args, actor, "sequence", "keys", checked)
