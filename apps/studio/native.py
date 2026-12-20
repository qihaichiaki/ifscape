"""Private development sessions over a trusted process adapter."""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from toolchain.build.build import sha256
from toolchain.build.identity import digest
from toolchain.inspection.replay import validate_replay
from toolchain.projects.project import Problem, scratch_dir, write_json
from toolchain.workspace import locations
from .document import require


def checked(reply):
    if not reply.get("ok"):
        raise Problem("player_error", "\n".join(reply.get("errors", [])) or "独立播放器未能执行操作。")
    return reply


class NativeHost:
    """Serve asynchronous controls without accepting a path or program from the viewport.

    A draft gets a private archive. The official build, the project and the
    player's saves are never patched. Assets are copied once per resource epoch.
    """

    def __init__(self, session, driver):
        self.s = session
        self.driver = driver
        self.work = self.player = self.content = self.source = None
        self.entry = self.candidate = None
        self.epoch = 0
        self.shown = False
        self.held = False
        self.trials = {}

    def prepare(self, source):
        if self.work and self.source == source.binary:
            return
        self.close()
        self.work = tempfile.TemporaryDirectory(prefix="studio-player-", dir=scratch_dir(), ignore_cleanup_errors=True)
        root = Path(self.work.name).resolve()
        locations.protect_generated(root)
        require(not root.is_relative_to(source.project.path), "临时目录不能设在工程中。", "protected_path")
        self.binary = root / "bin"
        self.data = self.binary / "data"
        self.binary.mkdir()
        self.source = None
        # A copied executable must not infer a disposable feedback directory
        # from the sandbox. Freeze the same personal paths as this Studio
        # session, including when new paths were queued for the next launch.
        paths = {k: str(self.s.active_paths[k]) for k in ("data", "feedback", "saves")}
        write_json(root / locations.SETTINGS, {"schema": locations.SCHEMA, "paths": paths})

        def copy(origin, dest, expected=None):
            require(
                origin.is_file() and origin.resolve() == origin and not locations.linked(origin),
                "原生构建文件已变动，请重新构建。",
                "rebuild_required",
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origin, dest)
            require(not expected or sha256(dest) == expected, "原生构建内容已变动，请重新构建。", "rebuild_required")

        for name, expected in self.s.program.items():
            copy(source.binary / name, self.binary / name, expected)
        versions = source.versions
        for name, expected in {**versions["resources"], **versions["scripts"]}.items():
            if source is self.s and name in self.s.library.updated:
                copy(source.project.path / name, self.data / name, expected)
            else:
                copy(source.binary / "data" / name, self.data / name, expected)
        for name in ("engine/font.json", "engine/font.png", "engine/playtest/font.json", "engine/playtest/font.png"):
            copy(source.binary / "data" / name, self.data / name)
        self.source = source.binary

    def launch(self):
        self.epoch += 1
        folder = self.binary.parent / f"run-{self.epoch}"
        env = {**os.environ, "IFSCAPE_HOME": str(self.binary.parent)}
        player = self.driver.launch(self.binary, self.s.project, folder, env)
        try:
            player.ready()
            host = player.negotiate()
            if not host.get("legacy"):
                required = {"status", "hold", "seek", "resume", "observe"}
                require(
                    required.issubset(host["actions"]) and {"gameOnly", "point"}.issubset(host["observe"]),
                    "播放器缺少工作台所需的暂停、回放或画面观察功能。",
                    "unsupported_host",
                )
            return player
        except Problem as error:
            player.close()
            messages = error.details.get("errors")
            if messages:
                raise Problem(error.code, "\n".join(messages), **error.details) from error
            raise
        except Exception:
            player.close()
            raise

    def stop(self):
        for token in list(self.trials):
            try:
                self.trials.pop(token).close()
            except (OSError, Problem):
                pass
        process, self.player = self.player, None
        self.shown = False
        self.held = False
        if process:
            return process.close()

    def close(self):
        self.discard_candidate()
        try:
            self.stop()
        except (OSError, Problem):
            # Closing a tab must also free the archive after a player crash.
            pass
        finally:
            if self.work:
                self.work.cleanup()
            self.work = self.source = self.content = self.entry = None

    def can_remount(self, source, recording):
        # Never overwrite the archive of a visible game, replay, active trial
        # or pending resource update. The player rechecks its state at commit.
        if source is not self.s or recording is not None or self.shown or self.trials or self.content is None:
            return False
        # We own this hidden process. A successful hold/seek is authoritative
        # until a resume attempt. Avoid a second mailbox round trip per edit.
        return (
            self.held and self.player is not None and self.player.running() and self.player.supports_preview("remount")
        )

    def stage(self, source, preview):
        versions = deepcopy(source.versions)
        for name, raw in preview.items():
            (self.data / name).write_bytes(raw)
            versions["resources"][name] = digest(raw)
        # The embedded F8 panel must never claim that an unsaved draft has
        # the same source identity as the original scene on disk.
        write_json(self.data / "engine/playtest.json", versions)

    def session_frame(self, action, raw, **params):
        if raw and not self.shown:
            config = self.s.doc.docs["game.json"]
            return self.player.preview(action, (config["width"], config["height"]), **params)
        return self.player.session(action, **params)

    def remount(self, source, preview, raw):
        # Preserve both sides of the transaction. C++ owns the old world
        # while we own the bytes that future seeks and F8 must read.
        files = [self.data / name for name in (*preview, "engine/playtest.json")]
        before = {path: path.read_bytes() for path in files}
        try:
            self.stage(source, preview)
            try:
                reply = self.session_frame(
                    "remount", raw, scene=source.doc.scene, arrival=self.s.editor_arrival, image=True
                )
            except (OSError, Problem):
                # The request may have reached the live process. Retire it
                # before mounting the staged bytes in a fresh player.
                return None
            if reply.get("ok"):
                return {**reply, "pid": self.player.pid}
            if reply.get("reload", {}).get("accepted") is False:
                checked(reply)
            return None  # Older player or changed eligibility.
        except Exception:
            try:
                for path, raw in before.items():
                    path.write_bytes(raw)
            except OSError:
                # A partial archive cannot be used again, even after undo.
                self.close()
                raise
            raise

    def mount(self, source, recording=None, *, raw=False):
        self.prepare(source)
        doc = source.doc
        preview = doc.preview()
        if self.can_remount(source, recording):
            reply = self.remount(source, preview, raw)
            if reply is not None:
                self.content = doc.content
                self.entry = doc.scene, self.s.editor_arrival
                return reply
            try:
                self.stop()
            except (OSError, Problem):
                # Closing an owned launch also terminates an unresponsive child.
                pass
        else:
            self.stop()
            self.stage(source, preview)
        self.content = None
        self.player = self.launch()
        try:
            if recording is None and (doc.scene != source.project.game["scene"] or self.s.editor_arrival):
                recording = {
                    "scene": doc.scene,
                    "seed": doc.docs["game.json"].get("seed", 1),
                    "arrival": self.s.editor_arrival,
                    "steps": [],
                }
            reply = self.seek(recording) if recording is not None else self.hold()
            self.content = doc.content
            self.entry = doc.scene, self.s.editor_arrival
            return reply
        except Exception:
            self.stop()
            raise

    def status(self):
        if not self.player or not self.player.running():
            return {"running": False}
        return {"running": True, **checked(self.player.session("status"))["session"], "pid": self.player.pid}

    def inspect(self):
        """An explicit state read may sample a running game. Never invent intervening input."""
        if not self.player or not self.player.running() or self.content != self.s.doc.content:
            return self.s.runtime
        data = checked(self.player.request({"op": "inspect"}))["final"]
        return {**data, "content": self.content, "ticks": data["playtest"]["ticks"], "playing": not data["paused"]}

    def observe(self, query, *, raw=False):
        require(isinstance(query, dict), "缺少观察参数。")
        return checked(self.session_frame("observe", raw, query=query))

    @staticmethod
    def game_frame(player):
        # Use the game's complete draw pass including Lua UI, without the
        # developer panel. A camera observation deliberately omits both.
        return checked(player.session("observe", gameOnly=True, query={}))

    def picture(self, reply):
        state = reply["session"]
        self.held = state["paused"] and not state["opened"] and not state.get("primed")
        view = self.game_frame(self.player)
        require(
            view["session"]["ticks"] == reply["session"]["ticks"], "等待画面期间玩家已继续运行，请重试。", "wrong_tick"
        )
        return {**reply, "image": view["image"], "pid": self.player.pid}

    def hold(self, *, close_panel=False):
        return self.picture(checked(self.player.session("hold", closePanel=close_panel)))

    def validate(self, recording, *, samples=False):
        require(
            isinstance(recording, dict) and "initial" not in recording, "需要从开局录制的完整输入。", "invalid_script"
        )
        validate_replay(self.s.project, recording, "studio")
        steps = recording["steps"]
        allowed = {"key", "mouse", "pad", "advance", "clear", "step", "tap"}
        if samples:
            allowed.add("snapshot")
        require(
            len(steps) <= 250000
            and all(row["op"] in allowed for row in steps)
            and sum(row.get("frames", 0) for row in steps) <= 216000,
            "请检查输入内容与时长。",
            "invalid_script",
        )
        return {k: recording[k] for k in ("steps", "scene", "seed", "arrival") if k in recording}

    def seek(self, recording):
        return self.picture(checked(self.player.session("seek", recording=self.validate(recording))))

    def drive(self, rows):
        steps = self.validate({"steps": rows})["steps"]
        require(all(row["op"] not in ("tap", "step") for row in steps), "只能驱动输入。", "unsupported_input")
        return [{**row, "op": "step"} if row["op"] == "advance" else row for row in steps]

    def trial(self, request):
        """Allow only replay and observation on a separate, never shown player."""
        action = request.get("action")
        if action == "open":
            require(len(self.trials) < 2, "请先结束其他独立试播。", "viewport_busy")
            token = uuid.uuid4().hex
            self.trials[token] = self.launch()
            return {"token": token}
        token = request.get("token")
        require(isinstance(token, str) and token in self.trials, "独立试播已结束。", "stopped")
        player = self.trials[token]
        if action == "close":
            return {"released": self.trials.pop(token).close()}
        if action == "seek":
            replay = self.validate(request.get("recording"))
            return checked(player.session("seek", recording=replay))
        if action == "primeInput":
            recording = request.get("recording")
            require(
                isinstance(recording, dict) and isinstance(recording.get("initial"), list),
                "缺少片段初始控制。",
                "invalid_input",
            )
            require(player.supports_preview("primeInput"), "当前播放器不支持含初始按键的独立试播。", "unsupported_host")
            return checked(player.session("primeInput", recording=recording))
        if action == "observe":
            query = request.get("query")
            require(isinstance(query, dict), "缺少观察参数。")
            return checked(player.session("observe", query=query))
        if action == "move":
            steps = self.drive(request.get("steps"))
            result = checked(player.request({"steps": steps, "trackSessions": True}))
            if request.get("image"):
                result["image"] = self.game_frame(player)["image"]
            return result
        raise Problem("unknown_operation", "不支持的独立试播操作。")

    def rebuild(self, script):
        # Checkpoints are replayed separately. No scene, device, recording
        # cursor or live input is transferred back into the interactive host.
        replay = self.validate(script, samples=True)
        replay.update(trackSessions=True, trackAudio=True)
        with tempfile.TemporaryDirectory(prefix="review-", dir=self.binary.parent) as folder:
            return checked(self.driver.replay(self.binary, self.s.project, replay, Path(folder)))

    def discard_candidate(self):
        if self.candidate:
            self.candidate.close()
            self.candidate = None

    def preview_candidate(self, request):
        source = self.s.pending_resources
        require(
            source and source.key == request.get("key") and source.revision == self.s.revision,
            "候选资源已过期。",
            "stale_resources",
        )
        self.discard_candidate()
        host = NativeHost(self.s, self.driver)
        try:
            result = host.mount(source, request.get("recording"))
            require(
                result["session"]["ticks"] == request["recording"]["recordedTicks"],
                "更新后的试玩未能重播至原步数。",
                "replay_failed",
            )
            if source.candidate:
                require(
                    result["session"]["scene"] == source.doc.scene, "重播切换了场景，请回到开局再保存。", "wrong_scene"
                )
                track = source.candidate.command
                if source.candidate.kind == "input":
                    host.observe({"inputTrack": {"recording": track["recording"]}})
                else:
                    scene = source.doc.docs[source.doc.scene]
                    initial = {k: scene[k] for k in ("camera3d", "environment", "ocean") if k in scene}
                    host.observe({"sequence": {"initial": initial, "keys": track["keys"]}, "image": False})
        except Problem as error:
            host.close()
            if error.code in ("player_error", "stopped"):
                raise Problem("resource_preview_failed", str(error), **error.details) from error
            raise
        except Exception:
            host.close()
            raise
        self.candidate = host
        return {"session": result["session"]}

    def accept_candidate(self, key):
        pending = self.s.pending_resources
        require(
            self.candidate and self.candidate.source == pending.binary and self.candidate.player.running(),
            "原生候选玩家未就绪。",
            "stale_resources",
        )
        pending.accept(self.s, key)
        self.s.native, self.candidate = self.candidate, None
        self.close()

    def command(self, request):
        kind = request.get("kind")
        raw = request.get("previewFrame") == "rgba8"
        if kind == "status":
            return {"status": self.status()}
        if kind == "prepare":
            return self.preview_candidate(request)
        if kind == "mount":
            if (
                self.player
                and self.player.running()
                and self.content == self.s.doc.content
                and self.entry == (self.s.doc.scene, self.s.editor_arrival)
            ):
                return {**self.hold(), "attached": True}
            return self.mount(self.s, raw=raw)
        if kind == "stop":
            released = self.stop()
            return {"released": released}
        if not self.player or not self.player.running():
            require(kind in ("play", "step", "seek", "drive", "hold"), "独立播放器已结束，请重新开始。", "stopped")
            self.mount(self.s)
        require(self.content == self.s.doc.content, "玩家尚未载入当前草稿。", "preview_pending")
        if kind == "observe":
            if request.get("gameOnly") is True:
                require(not request.get("query"), "游戏原画面不接受观察镜头参数。")
                return self.game_frame(self.player)
            return self.observe(request.get("query"), raw=raw)
        if kind == "trial":
            return self.trial(request)
        if kind == "rebuild":
            return self.rebuild(request.get("script"))
        if kind == "play":
            show = not getattr(self.s.args, "hidden", False)
            self.held = False
            reply = checked(
                self.player.session(
                    "resume",
                    show=show,
                    releaseInput=bool(request.get("releaseInput")),
                )
            )
            self.shown |= show
            return reply
        if kind == "hold":
            return self.hold(close_panel=bool(request.get("closePanel")))
        if kind == "seek":
            return self.seek(request.get("recording"))
        if kind in ("drive", "step"):
            if kind == "step":
                frames = request.get("frames", 1)
                require(type(frames) is int and 1 <= frames <= 216000, "请检查步数。")
                steps = [{"op": "step", "frames": frames}]
            else:
                steps = self.drive(request.get("steps"))
            checked(self.player.session("hold", closePanel=True))
            checked(self.player.request({"steps": steps}))
            return self.hold()
        raise Problem("unknown_operation", "不支持的播放器操作。")
