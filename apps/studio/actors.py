"""Fit the mounted GLB and hand the reviewed bytes to Studio's private trial player."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
import secrets
from types import SimpleNamespace

from toolchain.assets import actor
from toolchain.assets.relocate_paths import Inputs
from toolchain.assets.relocate_store import history
from toolchain.projects.project import Problem
from toolchain.workspace import locations
from . import asset_desk, writeback
from .document import require


def describe():
    return {
        "op": "resources.actor",
        "args": {"file": "assets/models/actor.glb"},
        "fit": {"idle": "Idle_Loop", "clip": ["Walk", "Jog"], "jump": "Jump_Loop", "out": "assets/actors/hero"},
        "write": "Studio confirmation or asset actor --out",
        "preview": {"op": "resources.actor", "args": {"entry": "assets/actors/hero/actor.prefab.json"}},
        "draft": {"op": "actor.use", "args": {"entry": "<entry>", "planHash": "<planHash>"}},
        "run": {
            "op": "actor.run",
            "args": {
                "entry": "assets/actors/hero/actor.prefab.json",
                "at": [0, 0, 2],
                "surface": "ground",
                "solids": ["cube"],
                "image": True,
                "steps": [{"op": "key", "key": "W", "down": True}, {"op": "advance", "frames": 18}],
            },
            "usage": "Windows 隔离试跑。传 action:plan 仅规划。默认启动临时播放器，检查 spawn，重演输入后返回 sample 和可选 png。"
            "不运行原脚本、不改原场景。生成新入口须在工作台内确认。",
        },
    }


@dataclass(frozen=True)
class Review:
    client: str
    copy: str
    revision: int
    stamp: str
    draft: actor.Draft
    nonce: str


def settings(file, clips, values):
    require(
        isinstance(values, dict)
        and {"idle", "jump", "clip", "out"}
        <= values.keys()
        <= {"idle", "jump", "clip", "out", "jab", "jabRoot", "rise", "hide", "map", "axis", "clearance"},
        "请设置站姿、空中姿态、移动循环和新目录。",
        "actor_option",
    )
    fields = {"jab": None, "rise": [], "hide": [], "map": [], "axis": [], "clearance": 0.011, **values}
    root = fields.pop("jabRoot", None)
    args = SimpleNamespace(**fields, model=file, jab_root=root)
    require(
        isinstance(args.out, str)
        and (root is None or isinstance(root, str) and bool(root))
        and type(args.clearance) in (int, float)
        and all(
            isinstance(items, list) and len(items) <= 128 and all(isinstance(v, str) for v in items)
            for items in (args.clip, args.rise, args.hide, args.map, args.axis)
        ),
        "请检查角色参数格式。",
        "actor_option",
    )
    names = [args.idle, args.jump, *args.clip, *args.rise]
    if args.jab is not None:
        names.append(args.jab)
    for name in names:
        require(isinstance(name, str) and name and name in clips, "请从该模型选择动作。", "actor_clip", clip=name)
    require(len(set(names)) == len(names), "每个动作只能使用一次。", "actor_clip")
    return args


def review(session, args, *, ui=False):
    if ui:
        session.actor_review = None
    file = args.get("file")
    require(
        session.doc.three and args.keys() <= {"file", "fit"} and isinstance(file, str) and file.endswith(".glb"),
        "请选择 3D 工程中的 GLB 角色。",
        "actor_source",
    )
    item = next((row for row in session.files if row["path"] == file), {})
    clips = item.get("clips", [])
    require(item.get("geometry", {}).get("joints") and clips, "模型需要蒙皮骨架与内嵌动作。", "actor_source", file=file)
    result = dict(file=file, revision=session.revision, clips=clips, joints=item["geometry"]["joints"])
    if "fit" not in args:
        result["out"] = "assets/actors/" + PurePosixPath(file).stem
        return result
    options = settings(file, clips, args["fit"])
    draft = actor.prepare(asset_desk.current(session), options)
    require(
        draft.report["sourceSha256"] == session.versions["resources"][file],
        "角色模型已变化，请刷新工程资源。",
        "source_conflict",
    )
    result["fit"] = draft.report
    if ui:
        session.actor_review = Review(
            session.client, session.project.copy_id, session.revision, session.stamp, draft, secrets.token_hex(16)
        )
        result["ticket"] = session.actor_review.nonce
    return result


class Create(asset_desk.Proposal):
    reset = ()

    def __init__(self, session, args):
        review = session.actor_review
        session.actor_review = None
        require(
            review
            and args == {"ticket": review.nonce}
            and session.client == review.client
            and session.project.copy_id == review.copy
            and session.revision == review.revision
            and session.stamp == review.stamp,
            "工作台已经变化，请重新试算角色。",
            "stale_plan",
        )
        self.stamp = review.stamp
        self.draft = review.draft
        self.draft.check()
        self.inputs = Inputs(session.project)
        folder = PurePosixPath(self.draft.report["entry"]).parent
        self.contents = {str(folder / name): value for name, value in self.draft.contents.items()}
        self.hashes = {name: sha256(data).hexdigest() for name, data in self.contents.items()}

    def snapshot(self, root):
        super().snapshot(root)
        for name, data in self.contents.items():
            self.inputs.checked(name, absent=True)
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                output.write(data)

    def prepare(self, session):
        pending = super().prepare(session)
        resources = {**session.versions["resources"], **self.hashes}
        if pending.versions != {**session.versions, "resources": resources}:
            pending.work.cleanup()
            raise Problem("source_conflict", "工程已发生变化，请先检查资源更新。")
        pending.preload = [self.draft.report["source"]]
        return pending

    def publish(self, session, target):
        lock = self.inputs.rules.guard(history(self.inputs) / "write.lock")
        with locations.lock(lock):
            writeback.check_version(session.project, self.stamp)
            result = self.draft.publish()
        return dict(
            kind="actor",
            count=len(self.contents),
            files=result["files"],
            stamp=target,
            model=result["source"],
            entry=result["entry"],
        )
