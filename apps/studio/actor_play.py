"""Run locomotion against a private copy of the exact held scene and assets."""

from __future__ import annotations

import math
import secrets
from types import SimpleNamespace

from toolchain.build.font_atlas import bake
from toolchain.projects.project import Problem
from toolchain.workspace import locations

from . import actor_scene
from .document import require
from .native import NativeHost, checked


def close(session):
    trial = getattr(session, "actor_trial", None)
    if trial:
        session.actor_trial = None
        trial.host.close()


def summary(reply):
    state = reply["final"]["state"]
    actor = state.get("actor", {})
    return {
        "ticks": (reply.get("session") or reply["final"]["playtest"])["ticks"],
        "feet": actor.get("feet"),
        "ground": actor.get("floorId", ""),
        "wall": actor.get("wallId", ""),
        "ceiling": actor.get("ceilingId", ""),
        "stuck": actor.get("stuck", False),
        "velocity": actor.get("velocity"),
        "grounded": actor.get("grounded", False),
        "speed": state.get("speed", 0),
        "motion": state.get("motion"),
        "camera": reply["final"].get("camera3d"),
    }


class Trial:
    def __init__(self, session, pack):
        require(session.native, "需要 Windows 原生开发播放器。", "unsupported_host")
        self.session = session
        self.pack = pack
        self.client = session.client
        self.token = secrets.token_hex(16)
        self.host = NativeHost(session, session.native.driver)
        try:
            self.prepare()
            self.host.player = self.host.launch()
            self.spawn = self.probe()
        except Exception:
            self.host.close()
            raise

    def prepare(self):
        host = self.host
        # Prepare a fresh private archive, never the live player's mount.
        host.prepare(self.session)
        root = host.binary.parent
        paths = {key: str(root / key) for key in ("data", "saves", "feedback")}
        locations.atomic_json(root / locations.SETTINGS, {"schema": locations.SCHEMA, "paths": paths})
        for name, data in self.pack.files.items():
            dest = host.data / name
            require(dest.resolve() == dest and dest.is_relative_to(host.data), "试跑目录已变化。", "protected_path")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                output.write(data)
        staged = self.pack.versions(self.session)
        host.stage(SimpleNamespace(versions=staged), {"game.json": self.pack.manifest})
        # The source level may never have used the movement HUD's glyphs.
        files = {name: host.data / name for group in ("resources", "scripts") for name in staged[group]}
        bake(host.data, host.data / "engine", root / ".ifscape-glyphs", files, {})

    def probe(self):
        player = self.host.player
        # The step already returned a complete frame. Retain only a small
        # movement sample and avoid further full-world reads for this pose.
        self.pose = current = summary(checked(player.request({"steps": [{"op": "step", "frames": 6}]})))
        point = self.pack.report["at"]
        ground = current["grounded"] and not current["stuck"]
        surface = self.pack.report["surface"]
        if surface and ground and surface != current["ground"]:
            return {**current, "ok": False, "issue": "角色站在其他碰撞体上，请重新选择可站立的地面。"}
        close_to_spawn = current["feet"] and math.dist(point, current["feet"]) <= 0.35
        return {
            **current,
            "ok": bool(ground and close_to_spawn),
            "issue": ""
            if ground and close_to_spawn
            else (
                "出生点与其他碰撞体重叠或过于靠近台阶，请选宽敞的地面。"
                if ground
                else "角色没有站稳。请点选可站立的地面，并检查下方碰撞体和分类。"
            ),
        }

    def restart(self, steps):
        recording = {"steps": steps}
        self.host.validate(recording)
        return checked(self.host.player.session("seek", recording=recording))

    def snapshot(self, reply, image):
        report = {**self.pack.report, "spawn": self.spawn, "sample": summary(reply) if reply else self.pose}
        if image:
            report["png"] = self.host.game_frame(self.host.player)["image"]
            game = self.session.doc.docs["game.json"]
            report.update(imageWidth=game["width"], imageHeight=game["height"])
        return report

    def control(self, action):
        player = self.host.player
        if action == "status":
            return self.host.status()
        if action == "hold":
            return self.snapshot(checked(player.session("hold", closePanel=True)), True)
        if action not in ("start", "resume"):
            raise Problem("bad_request", "请指定试跑操作。")
        require(self.spawn["ok"], self.spawn["issue"], "actor_spawn")
        if action == "start":
            self.restart([])
        return checked(
            player.session("resume", releaseInput=True, show=not getattr(self.session.args, "hidden", False))
        )["session"]


def run(session, request, ui):
    args = request.copy()
    action = args.pop("action", "sample")
    if action not in ("sample", "plan"):
        require(ui, "请在工作台内控制角色试跑。", "local_only")
        if action != "open":
            trial = getattr(session, "actor_trial", None)
            if not trial and action == "close":
                return {"closed": True}
            require(
                trial and trial.client == session.client and args == {"token": trial.token},
                "试跑已结束，请重新选点。",
                "stopped",
            )
            if action == "close":
                close(session)
                return {"closed": True}
            require(trial.pack.report["revision"] == session.revision, "场景已更新，请重新选点。", "stale_revision")
            return trial.control(action)
    use_probe = "steps" not in args
    steps = args.pop("steps", [])
    image = args.pop("image", False)
    require(type(image) is bool and isinstance(steps, list), "steps 需要一组输入，image 需要布尔值。")
    pack = actor_scene.plan(session, args)
    if action == "plan":
        require(not steps and not image, "只做计划时不传输入或图片。")
        return pack.report
    if action == "open":
        require(use_probe, "选择出生点后再控制试跑窗口。")
        close(session)
    trial = Trial(session, pack)
    try:
        if action == "open":
            result = trial.snapshot(None, True)
            session.actor_trial = trial
            return {**result, "token": trial.token}
        pose = None if use_probe else trial.restart(steps)
        return trial.snapshot(pose, image)
    finally:
        if getattr(session, "actor_trial", None) is not trial:
            trial.host.close()
