"""One exact native entity baseline, shared with the browser's last inspected sample."""

import re
import secrets

from .document import require


def token(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def prepare(session, args):
    if args.get("kind") != "mount" or "entityBase" not in args:
        return args
    request = {k: v for k, v in args.items() if k != "entityBase"}
    if args.get("reference") is True and isinstance(args["entityBase"], str):
        previous = session.native_sample
        # A new draft can reuse a prior sample within this client, copy,
        # scene, resource epoch and stamp. No other boundary may be crossed.
        same = (
            previous
            and token(previous[0])
            and previous[0] == args["entityBase"]
            and previous[1][:-1] == session.sample_scope()[:-1]
        )
        request["entityBase"] = previous[0] if same else ""
    return request


def expand(session, request, reply):
    frame = reply.pop("entityFrame")
    final = reply["final"]
    entities = final.get("entities")
    if (
        isinstance(frame, dict)
        and token(frame.get("id"))
        and type(frame.get("count")) is int
        and isinstance(entities, dict)
    ):
        count = frame["count"]
        if "base" not in frame and len(entities) == count:
            return frame["id"], final
        previous = session.native_sample
        if (
            previous
            and token(frame.get("base"))
            and frame["base"] == previous[0] == request.get("entityBase")
            and frame["id"] != frame["base"]
        ):
            baseline = previous[3]["entities"]
            if len(baseline) == count and all(
                key in baseline and isinstance(row, dict) and row.get("id") == key for key, row in entities.items()
            ):
                reply["entityPatch"] = {"base": frame["base"], "count": count}
                return frame["id"], {**final, "entities": {**baseline, **entities}}
    reply["final"] = session.native.full_snapshot(reply["session"])
    return secrets.token_hex(12), reply["final"]


def remember(session, request, reply):
    if "entityFrame" in reply:
        key, world = expand(session, request, reply)
    else:
        key, world = secrets.token_hex(12), reply["final"]
    reply["runtimeRef"] = key
    session.native_sample = key, session.sample_scope(), reply["session"]["ticks"], world


def snapshot(session, args):
    previous = session.native_sample
    require(
        previous and args.get("id") == previous[0] and previous[1] == session.sample_scope(),
        "预览帧已改变，请重新获取现场。",
        "stale_frame",
    )
    return {"final": previous[3]}
