"""Private development sessions over a trusted process adapter."""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import shutil
import stat
import tempfile
import uuid

from toolchain.build.content import ordered_map, sha256
from toolchain.build.identity import digest, encode
from toolchain.inspection.replay import validate_replay
from toolchain.projects.project import Problem, scratch_dir, write_json
from toolchain.workspace import locations
from toolchain.workspace.workspace import redirected
from .document import require


MAX_SPARE_BYTES = 256 * 1024**2
MAX_SPARE_ENTRIES = 16384


def retainable(data):
    """Bound the extra disk space for one retired preview in this session."""
    pending = [data]
    entries = size = 0
    while pending:
        path = pending.pop()
        info = path.lstat()
        if redirected(info):
            return False
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as children:
                for child in children:
                    entries += 1
                    if entries > MAX_SPARE_ENTRIES:
                        return False
                    pending.append(Path(child.path))
        elif stat.S_ISREG(info.st_mode):
            size += info.st_size
            if size > MAX_SPARE_BYTES:
                return False
        else:
            return False
    return entries >= 128 or size >= 8 * 1024**2


def checked(reply):
    if not reply.get("ok"):
        raise Problem("player_error", "\n".join(reply.get("errors", [])) or "独立播放器未能执行操作。")
    return reply


def check_file(path, *, writable=False, allow_missing=False):
    try:
        info = path.lstat()
        valid = stat.S_ISREG(info.st_mode) and not redirected(info) and (not writable or path.resolve() == path)
    except FileNotFoundError:
        valid = allow_missing and path.parent.resolve() == path.parent
    require(valid, "原生构建文件已变动，请重新构建。", "rebuild_required", file=str(path))


def prepare_files(items):
    # All destinations are either a new private directory or the very same
    # files in Pending's private snapshot. Never link to an editable build.
    for folder in {origin.parent for origin, _, _ in items}:
        require(folder.resolve() == folder, "原生构建目录已变动，请重新构建。", "rebuild_required", file=str(folder))
    for parent in {dest.parent for origin, dest, _ in items if origin != dest}:
        parent.mkdir(parents=True, exist_ok=True)

    def verify(item):
        origin, dest, expected = item
        check_file(origin)
        if origin != dest:
            shutil.copyfile(origin, dest)
        require(
            not expected or sha256(dest) == expected,
            "原生构建内容已变动，请重新构建。",
            "rebuild_required",
            file=str(origin),
        )

    ordered_map(verify, items)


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
        self.originals = None
        self.spare = False
        self.shown = False
        self.held = False
        self.trials = {}

    def prepare(self, source):
        if self.work and self.source == source.binary:
            return
        self.close()
        # Pending already packed into a new private directory. Check its
        # entire receipt before mounting, without duplicating every asset.
        pending = source is self.s.pending_resources
        require(pending or source is self.s, "候选资源已过期。", "stale_resources")
        if pending:
            self.work = source.work
            self.originals = {}
        else:
            self.work = tempfile.TemporaryDirectory(
                prefix="studio-player-", dir=scratch_dir(), ignore_cleanup_errors=True
            )
        root = Path(self.work.name).resolve()
        locations.protect_generated(root)
        require(not root.is_relative_to(source.project.path), "临时目录不能设在工程中。", "protected_path")
        self.binary = root / "bin"
        self.data = self.binary / "data"
        if pending:
            require(self.binary == source.binary, "临时播放器路径不匹配。", "protected_path")
        else:
            self.binary.mkdir()
        self.source = None
        # A copied executable must not infer a disposable feedback directory
        # from the sandbox. Freeze the same personal paths as this Studio
        # session, including when new paths were queued for the next launch.
        paths = {k: str(self.s.active_paths[k]) for k in ("data", "feedback", "saves")}
        locations.atomic_json(root / locations.SETTINGS, {"schema": locations.SCHEMA, "paths": paths})
        items = [(source.binary / name, self.binary / name, expected) for name, expected in self.s.program.items()]
        if pending:
            items.extend((self.data / name, self.data / name, expected) for name, _, expected in source.staged)
        else:
            versions = source.versions
            for name, expected in {**versions["resources"], **versions["scripts"]}.items():
                origin = source.project.path if name in self.s.library.updated else source.binary / "data"
                items.append((origin / name, self.data / name, expected))
            for name in (
                "engine/font.json",
                "engine/font.png",
                "engine/playtest/font.json",
                "engine/playtest/font.png",
            ):
                items.append((source.binary / "data" / name, self.data / name, None))
        prepare_files(items)
        self.source = source.binary

    def launch(self):
        folder = self.binary.parent / f"run-{uuid.uuid4().hex[:12]}"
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
                if "standby" in host["ownerPreview"]:
                    ready = player.session("standby", ownerPid=os.getpid())
                    require(ready.get("ok"), "无法进入按需预览。", "unsupported_host", errors=ready.get("errors"))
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

    def spare_path(self):
        if self.s.native is not self or not self.work or self.work is not self.s.bundle:
            raise ValueError("Not the active private bundle")
        root = Path(self.work.name)
        if root.parent != scratch_dir() or redirected(root.lstat()) or root.resolve() != root:
            raise ValueError("Not the active private bundle")
        return root / ".next-data"

    def retain(self, successor):
        # Keep only the retired data directory. Programs, settings, mailboxes
        # and feedback paths never enter the next stage.
        root = Path(self.work.name)
        dest = successor.spare_path()
        if (
            root.parent != dest.parent.parent
            or self.data != root / "bin/data"
            or any(redirected(p.lstat()) or not p.is_dir() for p in (root, self.binary, self.data))
            or os.path.lexists(dest)
        ):
            return
        locations.protect_generated(root, dest)
        if retainable(self.data):
            self.data.rename(dest)
            successor.spare = True

    def seed(self, root):
        """Move the spare once into a fresh workspace. stage rechecks all bytes."""
        self.spare = False
        origin = self.spare_path()
        if origin.parent.parent != root.parent or redirected(origin.lstat()) or not origin.is_dir():
            raise ValueError("Invalid retired preview")
        try:
            locations.protect_generated(origin)
        except Problem as error:
            raise ValueError("Retired preview is no longer available") from error
        (root / "bin").mkdir()
        origin.rename(root / "bin/data")

    def close(self, *, successor=None):
        self.discard_candidate()
        try:
            prior = self.player if not self.trials else None
            self.stop()
            if successor and prior and not prior.running() and self.work and self.work is not self.s.bundle:
                self.retain(successor)
        except (OSError, ValueError, Problem):
            # Closing a tab must also free the archive after a player crash.
            pass
        finally:
            if self.originals is not None and (
                self.work is self.s.bundle or self.work is getattr(self.s.pending_resources, "work", None)
            ):
                # A retry must see the original staged hashes, even after an
                # unsaved edit. The session still owns this resource bundle.
                for path, raw in self.originals.items():
                    try:
                        check_file(path, writable=True)
                        path.write_bytes(raw)
                    except (OSError, Problem):
                        # Do not follow a replaced path or prevent shutdown.
                        # The next prepare rechecks the retained receipt.
                        pass
            elif self.work:
                self.work.cleanup()
            self.originals = None
            self.spare = False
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
            path = self.data / name
            check_file(path, writable=True)
            versions["resources"][name] = digest(raw)
            if self.originals is not None and path not in self.originals:
                old = path.read_bytes()
                if old == raw:
                    continue
                self.originals[path] = old
            path.write_bytes(raw)
        # The embedded F8 panel must never claim that an unsaved draft has
        # the same source identity as the original scene on disk.
        stamp = self.data / "engine/playtest.json"
        check_file(stamp, writable=True, allow_missing=self.originals is None)
        if self.originals is not None and stamp not in self.originals:
            self.originals[stamp] = stamp.read_bytes()
        write_json(stamp, versions)

    def session_frame(self, action, raw, **params):
        if raw and not self.shown:
            config = self.s.doc.docs["game.json"]
            return self.player.preview(action, (config["width"], config["height"]), **params)
        return self.player.session(action, **params)

    def entities(self, base):
        if base is not None and not self.shown and self.player.supports_preview("entityDelta"):
            return {"entityBase": base}
        return {}

    def remount(self, source, preview, raw, entity_base=None):
        # Preserve both sides of the transaction. C++ owns the old world
        # while we own the bytes that future seeks and F8 must read.
        files = [self.data / name for name in (*preview, "engine/playtest.json")]
        before = {}
        for path in files:
            check_file(path, writable=True)
            before[path] = path.read_bytes()
        try:
            self.stage(source, preview)
            try:
                reply = self.session_frame(
                    "remount",
                    raw,
                    scene=source.doc.scene,
                    arrival=self.s.editor_arrival,
                    image=True,
                    **self.entities(entity_base),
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
                    check_file(path, writable=True)
                    path.write_bytes(raw)
            except (OSError, Problem):
                # A partial archive cannot be used again, even after undo.
                self.close()
                raise
            raise

    def mount(self, source, recording=None, *, raw=False, entity_base=None):
        self.prepare(source)
        doc = source.doc
        arrival = {} if source is not self.s and "fromScene" in source.command else self.s.editor_arrival
        preview = doc.preview()
        if self.can_remount(source, recording):
            reply = self.remount(source, preview, raw, entity_base)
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
            if recording is None and (doc.scene != source.project.game["scene"] or arrival):
                recording = {
                    "scene": doc.scene,
                    "seed": doc.docs["game.json"].get("seed", 1),
                    "arrival": arrival,
                    "steps": [],
                }
            # A candidate can change the canvas size. Negotiate its own
            # dimensions, not those of the still active scene.
            doc_for_frame = doc if raw else None
            reply = (
                self.seek(recording, preview=doc_for_frame)
                if recording is not None
                else self.hold(entity_base=entity_base, preview=doc_for_frame)
            )
            self.content = doc.content
            self.entry = doc.scene, arrival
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

    def observe_pixels(self, query, points, *, game):
        from .pixel import supported

        require(
            supported(self.player.descriptor), "当前播放器不支持表面取样，请使用 D3D12 开发构建。", "unsupported_host"
        )
        reply = checked(self.session_frame("observe", True, query=query, gameOnly=game, pixels=points))
        require(
            isinstance(reply.get("surfaces"), dict) and isinstance(reply["surfaces"].get("draws"), list),
            "播放器没有返回表面信息。",
            "bad_surfaces",
        )
        return reply

    @staticmethod
    def game_frame(player, preview=None):
        # Use the game's complete draw pass including Lua UI, without the
        # developer panel. A camera observation deliberately omits both.
        if preview is not None:
            config = preview.docs["game.json"]
            size = (config["width"], config["height"])
            return checked(player.preview("observe", size, gameOnly=True, query={}))
        return checked(player.session("observe", gameOnly=True, query={}))

    def picture(self, reply, *, preview=None):
        state = reply["session"]
        self.held = state["paused"] and not state["opened"] and not state.get("primed")
        view = self.game_frame(self.player, preview if self.held and not self.shown else None)
        require(
            view["session"]["ticks"] == reply["session"]["ticks"], "等待画面期间玩家已继续运行，请重试。", "wrong_tick"
        )
        if "previewFrame" in view:
            reply["previewFrame"] = view["previewFrame"]
        return {**reply, "image": view["image"], "pid": self.player.pid}

    def hold(self, *, close_panel=False, entity_base=None, preview=None):
        reply = checked(self.player.session("hold", closePanel=close_panel, **self.entities(entity_base)))
        return self.picture(reply, preview=preview)

    def full_snapshot(self, expected):
        """Recover a lost delta by inspecting the same paused world. Never repeat a mount."""
        frame = checked(self.player.request({"op": "inspect"}))["final"]
        require(
            frame.get("paused") is True and all(frame[k] == expected[k] for k in ("frame", "generation", "scene")),
            "预览帧已改变，请重新获取现场。",
            "stale_frame",
        )
        return frame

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

    def seek(self, recording, *, preview=None):
        reply = checked(self.player.session("seek", recording=self.validate(recording)))
        return self.picture(reply, preview=preview)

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
            action, params = "observe", dict(query=query)
            if "advance" in request:
                steps = self.drive(request["advance"])
                frames = sum(row["frames"] for row in steps if row["op"] == "step")
                require(1 <= frames <= 600, "录制预览每次需推进 1 至 600 步。", "interval_bounds")
                if player.supports_preview("advanceObserve"):
                    action, params["steps"] = "advanceObserve", steps
                else:
                    checked(player.request(dict(steps=steps, studioPlayback=True)))
            if request.get("previewFrame") == "rgba8":
                config = self.s.doc.docs["game.json"]
                return checked(player.preview(action, (config["width"], config["height"]), **params))
            return checked(player.session(action, **params))
        if action == "follow":
            # Only the private replay may advance. The browser supplies
            # controls and a single anchor, never a raw trace or JSON path.
            require(player.supports_preview("poseTrace"), "当前播放器不支持批量跟拍。", "unsupported_host")
            entity, node = request.get("id"), request.get("node")
            require(
                all(
                    isinstance(name, str) and 0 < len(name.encode("utf8")) <= 256 and "\0" not in name
                    for name in ([entity, node] if node is not None else [entity])
                ),
                "请输入对象和挂点名称。",
            )
            steps = self.drive(request.get("steps"))
            frames = sum(step["frames"] for step in steps if step["op"] == "step")
            require(1 <= frames <= 600, "跟拍区间需为 1 至 600 步。", "interval_bounds")
            pose = dict(entity=entity, joints=[node] if node else [], probes={})
            result = checked(
                player.request(dict(steps=steps, trace=dict(pose=pose, limit=frames), studioPlayback=True))
            )
            trace = result["trace"]
            require(
                not trace["truncated"] and len(trace["rows"]) == frames, "录制不完整，请缩短区间。", "replay_failed"
            )
            require("progress" in result, "录制中途换场或终止。", "wrong_generation")
            points = []
            for row in trace["rows"]:
                item = row["pose"]
                require("missing" not in item, f"片段第 {row['tick']} 步找不到 {entity}。", "missing_actor")
                point = item["joints"][node]["world"] if node else item["position"]
                points.append([row["frame"], item["instance"], item["model"], point])
            return dict(ok=True, progress=result["progress"], points=points)
        if action == "move":
            steps = self.drive(request.get("steps"))
            result = checked(
                player.request(
                    {"steps": steps, "trackSessions": True, "studioPlayback": request.get("progress") is True}
                )
            )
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

    def check_import(self, source):
        # The ordinary player has already loaded the real manifest and is
        # paused. A separate, disposable launch asks the same backend to
        # actually decode all new media, including clips still unused in-game.
        preview = source.doc.preview()
        manifest = source.doc.docs["game.json"]
        preload = list(dict.fromkeys([*manifest.get("preload", []), *source.preload]))
        self.stage(source, {**preview, "game.json": encode({**manifest, "preload": preload})})
        try:
            trial = self.launch()
            try:
                checked(trial.session("hold"))
            finally:
                trial.close()
        except Problem as exc:
            raise Problem("resource_preview_failed", f"原开局通过，新增资源试载未通过。{exc}") from exc
        finally:
            self.stage(source, preview)

    def fresh_opening(self, source, recording):
        # The new hidden player already loaded game.json and drew the opening.
        # A seek would build a second complete world. Keep real replays and
        # zero-tick tracks with button edges, arrival data or a custom seed.
        switching = "fromScene" in source.command
        if (
            source.candidate
            or (source.management and not switching)
            or source.preserve
            or source.command["replay"]
            or (self.s.editor_arrival and not switching)
            or source.doc.scene != source.project.game["scene"]
        ):
            return False
        opening = {
            "scene": source.doc.scene,
            "seed": source.doc.docs["game.json"].get("seed", 1),
            "arrival": {},
            "steps": [],
            "recordedTicks": 0,
        }
        if switching:
            # The new scene exists only in the private verified mount. Never
            # validate or seek this candidate against the old disk project.
            require(recording == opening, "切换入口时需要从新场景开局。", "invalid_script")
            return True
        if recording != opening:
            return False
        self.validate(recording)
        return True

    def preview_candidate(self, request):
        source = self.s.pending_resources
        require(
            source and source.key == request.get("key") and source.revision == self.s.revision,
            "候选资源已过期。",
            "stale_resources",
        )
        recording = request.get("recording")
        require(
            isinstance(recording, dict) and type(recording.get("recordedTicks")) is int,
            "候选资源缺少录制步数。",
            "invalid_script",
        )
        opening = self.fresh_opening(source, recording)
        self.discard_candidate()
        host = NativeHost(self.s, self.driver)
        try:
            result = host.mount(source, None if opening else recording, raw=True)
            if opening and any(
                result["session"].get(k) != v
                for k, v in (("ticks", 0), ("scene", recording["scene"]), ("seed", recording["seed"]), ("paused", True))
            ):
                require("fromScene" not in source.command, "新入口没有按预期启动。", "resource_preview_failed")
                result = host.seek(recording, preview=source.doc)
            require(
                result["session"]["ticks"] == recording["recordedTicks"],
                "更新后的试玩未能重播至原步数。",
                "replay_failed",
            )
            if source.preload:
                host.check_import(source)
            if source.candidate:
                require(
                    result["session"]["scene"] == source.doc.scene, "重播切换了场景，请回到开局再保存。", "wrong_scene"
                )
                track = source.candidate.command
                if source.candidate.kind == "instances":
                    entity = result["final"]["entities"].get(track["id"], {})
                    require(
                        (entity.get("mesh") or {}).get("instances") == track["file"],
                        "开局未找到散布组，已中止烘焙。",
                        "resource_preview_failed",
                    )
                elif source.candidate.kind == "material":
                    # A new library file may have no consumers in the opening.
                    # Resolve through the candidate mount, including its maps.
                    host.observe(
                        {
                            "isolated": True,
                            "camera3d": {"eye": [0, 0, 2], "target": [0, 0, 0], "up": [0, 1, 0]},
                            "additions": [
                                {
                                    "id": "surface_test",
                                    "mesh": {"model": "@sphere", "materials": {"*": {"source": track["file"]}}},
                                }
                            ],
                            "image": False,
                        }
                    )
                elif source.candidate.kind == "input":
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

    def held_frame(self):
        require(
            self.held and self.player and self.player.running(),
            "先暂停当前试玩，再核对要保留的字段。",
            "preview_pending",
        )
        reply = checked(self.player.session("hold"))
        state = reply["session"]
        require(
            state["paused"] and not state["opened"] and not state.get("primed"),
            "请先完成反馈或独立试播，再核对玩法状态。",
            "preview_pending",
        )
        return reply["final"]

    def accept_candidate(self, key):
        pending = self.s.pending_resources
        require(
            self.candidate and self.candidate.source == pending.binary and self.candidate.player.running(),
            "原生候选玩家未就绪。",
            "stale_resources",
        )
        if pending.preserve:
            require(
                pending.key == key and pending.revision == self.s.revision and self.content == self.s.doc.content,
                "当前草稿或候选资源已改变，请重新检查。",
                "stale_resources",
            )
            # Both processes are still owned and paused. Never use a browser
            # sample or the last published document as proof of live state.
            pending.check_state(self.held_frame(), self.candidate.held_frame())
        pending.accept(self.s, key)
        self.s.native, self.candidate = self.candidate, None
        self.close(successor=self.s.native)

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
                reply = self.hold(entity_base=request.get("entityBase"), preview=self.s.doc if raw else None)
                return {**reply, "attached": True}
            return self.mount(self.s, raw=raw, entity_base=request.get("entityBase"))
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
