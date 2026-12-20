"""Compare lighting or resolution on one held output."""

from toolchain.projects.validate import Check

from .document import check_value, require
from .image_pair import FORMATS, Pair
from .lighting import SUN
from .paused_view import FRAME_ARGS, prepare


def describe():
    return {
        "op": "lighting.compare",
        "args": {"view": "game", "environment": {"renderScale": 0.75}, "point": [320, 180], "image": "pair"},
        "image": list(FORMATS),
        "reference": "D3D12 静帧。左侧只把 renderScale 设为 1。返回 before、after 实际尺寸，difference 按输出像素统计。",
        "atmosphere": {
            "args": {
                "view": "game",
                "environment": {"atmosphere": {"scale": 28, "skyLight": 2}, "sun": "#ffffff", "intensity": 9},
                "image": "pair",
            },
            "reference": "改传 atmosphere 时左侧为当前画面，右侧以草稿大气为基准叠加参数。false 关闭。"
            "before、after 返回实际大气统计。可带日光参数，不能同时改变渲染比例。",
            "sun": list(SUN),
        },
        "detail": "point 选最终输出坐标，size 默认 [160,96]。靠边时取样框内移，差异坐标相对裁片。省略 point 比全图。",
        "offline": "studio project --op lighting.compare 可带 recording 运行到指定时刻。--out 另存新 PNG。",
        "guard": ["stamp", "content", "scene", "generation", "frame", "ticks"],
    }


def rectangle(args, size):
    point, extent = args.get("point"), args.get("size", [160, 96])
    if "point" not in args:
        require("size" not in args, "请同时指定裁片中心 point 和尺寸 size。")
        return None
    require(
        isinstance(point, list) and len(point) == 2 and all(type(p) is int and 0 <= p < d for p, d in zip(point, size)),
        "point 需要画面内的整数像素位置。",
    )
    require(
        isinstance(extent, list) and len(extent) == 2 and all(type(n) is int and n > 0 for n in extent),
        "size 需要正整数像素宽高。",
    )
    w, h = [min(n, d) for n, d in zip(extent, size)]
    x = min(max(0, point[0] - w // 2), size[0] - w)
    y = min(max(0, point[1] - h // 2), size[1] - h)
    return [x, y, w, h]


def trial(session, env):
    require(isinstance(env, dict), "请提供 environment 的大气或渲染比例参数。")
    if "atmosphere" in env:
        require(env.keys() <= {"atmosphere", *SUN}, "大气对照只接受 atmosphere 和日光参数。")
        current = session.doc.current["environment"]
        for key, value in env.items():
            check_value(f"/environment/{key}", value, current[key])
        if isinstance(env["atmosphere"], dict):
            env = {**env, "atmosphere": {**(current["atmosphere"] or {}), **env["atmosphere"]}}
        check = Check(session.project)
        check.file = session.doc.scene
        check.view({"environment": env})
        require(not check.issues, "大气或日光参数无效。", issues=check.issues)
        return "atmosphere", {}, env
    require(
        env.keys() <= {"renderScale", "temporalAA", "temporalSharpness"},
        "请为 environment 指定 renderScale，可附 temporalAA 和 temporalSharpness。",
    )
    scale = env.get("renderScale")
    require(type(scale) in (int, float) and 0.5 <= scale <= 1, "渲染比例须为 0.5 到 1 之间的数值。")
    require(type(env.get("temporalAA", False)) is bool, "temporalAA 须为布尔值。")
    sharpness = env.get("temporalSharpness", 0)
    require(type(sharpness) in (int, float) and 0 <= sharpness <= 1, "时序锐化须为 0 到 1 之间的数值。")
    return "temporal", {**env, "renderScale": 1}, env


def sample(session, args):
    require(args.keys() <= FRAME_ARGS | {"environment", "point", "size"}, "光照对照含有未知参数。")
    mode = args.get("image", "none")
    require(mode in FORMATS, "请指定有效的输出图。")
    kind, reference, env = trial(session, args.get("environment"))
    frame = prepare(session, args)
    rect = rectangle(args, frame.size)
    changes = [
        {"path": f"/environment/{key}", "value": value}
        for key, value in env.items()
        if value != session.doc.current["environment"][key]
    ]

    def draw(settings):
        capture = frame.draw({**frame.query, "lightingStats": True, "environment": settings})
        lighting = capture.get("lighting", {})
        stats = lighting.get("temporal", {})
        require(
            stats.get("inputSize") and stats.get("outputSize"),
            "光照对照需要支持时序重建的 D3D12 播放器。",
            "unsupported_host",
        )
        require(stats.get("samples", 0) <= 1, "试算画面意外保留了时序历史，请重新取样。", "stale_frame")
        require(kind in lighting, "当前播放器没有大气散射统计。", "unsupported_host")
        return capture, lighting[kind]

    left, before = draw(reference)
    right, after = draw(env)
    report = {**frame.report, "kind": kind, "changes": changes, "before": before, "after": after}
    if "cells" in right:
        report["cells"] = right["cells"]
    if rect:
        report.update(point=args["point"], rect=rect)
    return Pair(frame.size, left, right, mode, report, rect=rect)
