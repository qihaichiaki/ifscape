"""Local Windows player transport shared by Live and Studio.

Only the process owner can terminate a launch that failed to start or
close. Existing Live connections use the folder protocol exclusively.
"""

from __future__ import annotations

import ctypes
import mmap
from pathlib import Path
import struct
import subprocess
import time
import uuid

from toolchain.projects.project import Problem, parse_object, write_json


def alive(pid):
    if not isinstance(pid, int) or not 0 < pid < 2**32:
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    process = kernel.OpenProcess(0x100000, False, pid)
    if not process:
        return False
    try:
        return kernel.WaitForSingleObject(ctypes.c_void_p(process), 0) == 258
    finally:
        kernel.CloseHandle(ctypes.c_void_p(process))


def read_reply(path: Path, deadline: float):
    # On NTFS a newly renamed answer may already be visible to directory scans
    # while its writer's rename handle still prevents the first open.
    while True:
        try:
            return parse_object(path.read_bytes(), str(path))
        except PermissionError as exc:
            if time.monotonic() >= deadline:
                raise Problem("live_busy", "Player reply was locked until timeout.", file=str(path)) from exc
            time.sleep(0.01)


def wait_for(folder: Path, path: Path, deadline: float, pid: int, *, interval=0.02):
    while True:
        if path.exists():
            return read_reply(path, deadline)
        failed = folder / "failed.json"
        if failed.is_file():
            # Startup failure is written directly just before the child exits.
            while alive(pid) and time.monotonic() < deadline:
                time.sleep(0.01)
            raise Problem("player_error", "The live player reported an error.", **read_reply(failed, deadline))
        if (folder / "stopped.json").exists() or not alive(pid):
            if path.exists():
                return read_reply(path, deadline)
            raise Problem("stopped", "Player exited before replying.", pid=pid)
        if time.monotonic() > deadline:
            raise Problem("live_timeout", "No reply before timeout. An accepted operation may still complete.", pid=pid)
        time.sleep(interval)


class WindowsPlayer:
    """One control directory and process, with no dependency on any editor."""

    def __init__(self, folder: Path, pid: int, process=None):
        self.folder = folder
        self.pid = pid
        self._process = process
        self.descriptor = None

    @classmethod
    def launch(
        cls,
        executable: Path,
        folder: Path,
        *,
        project=None,
        engine=None,
        paused=False,
        hidden=False,
        record=None,
        feedback=None,
        env=None,
    ):
        folder.mkdir(parents=True)
        command = [str(executable), "--control-dir", str(folder)]
        for flag, path in (
            ("--project", project),
            ("--engine", engine),
            ("--record", record),
            ("--feedback", feedback),
        ):
            if path is not None:
                command.extend([flag, str(path)])
        if paused:
            command.append("--paused")
        if hidden:
            command.append("--hidden")
        with (folder / "player.log").open("wb") as log:
            process = subprocess.Popen(
                command, cwd=executable.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env
            )
        return cls(folder, process.pid, process)

    def running(self):
        return self._process.poll() is None if self._process else alive(self.pid)

    def ready(self, deadline=None):
        return wait_for(self.folder, self.folder / "ready.json", deadline or time.monotonic() + 60, self.pid)

    def request(self, command, deadline=None):
        return self._request(command, uuid.uuid4().hex, deadline)

    def _request(self, command, key, deadline=None):
        pending = self.folder / (key + ".writing")
        write_json(pending, command)
        pending.replace(self.folder / (key + ".request"))
        response = self.folder / (key + ".response")
        interval = 0.003 if command.get("previewFrame") == "rgba8" or command.get("studioPlayback") else 0.02
        result = wait_for(self.folder, response, deadline or time.monotonic() + 30, self.pid, interval=interval)
        response.unlink()
        return result

    def session(self, action, **params):
        reply = self.request({"op": "session", "action": action, **params})
        if action == "resume" and params.get("show") and reply.get("ok") and self.descriptor:
            self.descriptor = {**self.descriptor, "ownerPreview": []}
        return reply

    def negotiate(self):
        """Discover the dev player's controls without holding it or changing its input."""
        self.descriptor = None
        reply = self.session("describe", versions=[1])
        if not reply.get("ok") and reply.get("errors") == ["unknown session action"]:
            # Earlier players have no discovery. Use only established controls
            # and PNG, never an optional operation with side effects.
            self.descriptor = {"legacy": True, "ownerPreview": [], "capture": "png"}
            return self.descriptor
        host = reply.get("host")
        valid = (
            reply.get("ok") is True
            and isinstance(host, dict)
            and host.get("protocol") == "ifscape.session"
            and type(host.get("version")) is int
            and host["version"] == 1
            and host.get("capture") == "png"
            and all(
                isinstance(host.get(field), list) and all(isinstance(v, str) for v in host[field])
                for field in ("actions", "observe", "ownerPreview")
            )
        )
        if not valid:
            raise Problem(
                "unsupported_host", "The player did not accept session protocol 1.", errors=reply.get("errors", [])
            )
        self.descriptor = host
        return host

    def supports_preview(self, feature):
        return self._process is not None and feature in (self.descriptor or self.negotiate())["ownerPreview"]

    def preview(self, action, size, **params):
        """Offer one private RGBA8 frame. Older hosts still return a PNG."""
        w, h = size
        if not (0 < w <= 4096 and 0 < h <= 4096) or not self.supports_preview("rgba8"):
            return self.session(action, **params)
        key = uuid.uuid4().hex
        name = f"Local\\Ifscape.Studio.Frame.{self.pid}.{key}"
        header = struct.pack("<8sII32s", b"IFSRGBA1", w, h, key.encode("ascii"))
        try:
            mapping = mmap.mmap(-1, len(header) + w * h * 4, tagname=name, access=mmap.ACCESS_WRITE)
        except (OSError, MemoryError, TypeError):
            return self.session(action, **params)
        with mapping:
            mapping[: len(header)] = header
            reply = self._request({"op": "session", "action": action, "previewFrame": "rgba8", **params}, key)
            if reply.get("ok") and "previewFrame" in reply:
                descriptor = {"format": "rgba8", "origin": "top-left", "width": w, "height": h}
                if reply["previewFrame"] != descriptor or mapping[: len(header)] != header:
                    raise Problem("player_error", "Invalid native preview dimensions or format.")
                reply["image"] = mapping[len(header) :]
            return reply

    def released(self, deadline):
        result = wait_for(self.folder, self.folder / "stopped.json", deadline, self.pid)
        # A following build may have to replace the executable immediately.
        while self.running():
            if time.monotonic() >= deadline:
                raise Problem("live_timeout", "Player released resources but has not exited yet.", pid=self.pid)
            time.sleep(0.01)
        return result

    def close(self, *, timeout=8):
        if self._process is None:
            raise ValueError("Only the launch owner may close the process directly")
        deadline = time.monotonic() + timeout
        try:
            if self.running() and not (self.folder / "stopped.json").exists():
                # Only a negotiated hidden preview may omit its last world.
                # The normal stopped.json and process-exit checks still apply.
                preview = "release" in (self.descriptor or {}).get("ownerPreview", ())
                if not preview or not self.request({"op": "session", "action": "release"}, deadline).get("ok"):
                    self.request({"op": "quit"}, deadline)
            if (self.folder / "stopped.json").exists() or self.running():
                return self.released(deadline)
        finally:
            if self.running():
                self._process.terminate()
                self._process.wait(timeout=5)
