"""Local Windows player transport shared by Live and Studio.

Only the process owner can terminate a launch that failed to start or
close. Existing Live connections use the folder protocol exclusively.
"""

from __future__ import annotations

import ctypes
from pathlib import Path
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


def wait_for(folder: Path, path: Path, deadline: float, pid: int):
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
        time.sleep(0.02)


class WindowsPlayer:
    """One control directory and process, with no dependency on any editor."""

    def __init__(self, folder: Path, pid: int, process=None):
        self.folder = folder
        self.pid = pid
        self._process = process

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
        key = uuid.uuid4().hex
        pending = self.folder / (key + ".writing")
        write_json(pending, command)
        pending.replace(self.folder / (key + ".request"))
        response = self.folder / (key + ".response")
        result = wait_for(self.folder, response, deadline or time.monotonic() + 30, self.pid)
        response.unlink()
        return result

    def session(self, action, **params):
        return self.request({"op": "session", "action": action, **params})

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
                self.request({"op": "quit"}, deadline)
            if (self.folder / "stopped.json").exists() or self.running():
                return self.released(deadline)
        finally:
            if self.running():
                self._process.terminate()
                self._process.wait(timeout=5)
