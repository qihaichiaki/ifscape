"""Repeat startup, recording, two-process live control and normal player exit on Windows."""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.package_support import VERSION, GAMES, now
from toolchain.sessions.live import alive
from toolchain.projects.project import read_object, scratch_dir, write_json


def request(name, build, *options):
    call = [sys.executable, str(ROOT / "ifscape.py"), "live", name, "--json", "--build-dir", str(build),
            "--select", "/frame", "--select", "/state/phase", *map(str, options)]
    result = subprocess.run(call, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
    require(result.returncode == 0, result.stdout + result.stderr)
    value = json.loads(result.stdout)
    require(value["ok"], value)
    return value


def exercise(name, folder, temp, repeats):
    results = []
    for i in range(repeats):
        path = temp / f"{name}-{i}.json"
        opening = request(name, folder, "--start", "--hidden", "--paused", "--record", path, "--no-build")
        require(opening["selected"] == {"/frame": 0, "/state/phase": "menu"}, opening)
        steps = i + 2
        response = request(name, folder, "--op", '{"op":"tap","key":"ENTER"}',
                           "--op", json.dumps({"op": "step", "frames": i}), "--close")
        require(response["session"] == opening["session"] and response["pid"] == opening["pid"], response)
        require(response["selected"] == {"/frame": steps, "/state/phase": "playing"}, response)
        host.released(response["released"])
        require(not alive(response["pid"]), "Child still running when --close returned")
        recorded = read_object(path)
        require(recorded["recordedTicks"] == steps and recorded["recordedWith"] == VERSION, recorded)
        results.append({"ticks": recorded["recordedTicks"], "exitObserved": not alive(response["pid"]),
                        "released": response["released"]})
    return results


def delayed_request(player, release):
    """Allow rename but hold the read side of this test player's own request."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    token = uuid.uuid4().hex
    path = player.folder / (token + ".writing")
    claimed, response = path.with_suffix(".processing"), path.with_suffix(".response")
    write_json(path, {"steps": [{"op": "step", "frames": 1}]})
    # GENERIC_READ, FILE_SHARE_DELETE, OPEN_EXISTING.
    handle = kernel.CreateFileW(str(path), 0x80000000, 4, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        path.replace(path.with_suffix(".request"))
        deadline = time.monotonic() + 5
        while not claimed.exists() and not response.exists() and time.monotonic() < deadline:
            time.sleep(.001)
        require(claimed.exists() and not response.exists(), "Player did not retain a busy request")
        if release:
            time.sleep(.075)
            require(not response.exists(), "Busy request failed prematurely")
        else:
            while not response.exists() and time.monotonic() < deadline:
                time.sleep(.01)
            require(response.exists(), "A locked request stalled the mailbox")
    finally:
        kernel.CloseHandle(handle)
    return player.wait(response.name)


def check_mailbox(exe):
    with host.native(exe) as player:
        ok = delayed_request(player, True)
        require(ok["ok"] and ok["final"]["frame"] == 1, "Recovered request must execute once")
        failed = delayed_request(player, False)
        require(not failed["ok"] and failed["errors"], "Expected a read timeout")
        next_step = player.send({"op": "step", "frames": 1})
        require(next_step["ok"] and next_step["final"]["frame"] == 2,
                "Request applied twice or mailbox failed to recover")
    return {"shortLockFrame": 1, "longLockRejected": True, "nextFrame": 2, "released": player.released}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / ".local/build", help="existing root with <game>/windows")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    args = parser.parse_args()
    require(args.repeats > 0, "Expected a positive repeat count")
    result = {"version": VERSION, "startedUtc": now(), "games": {}}
    with tempfile.TemporaryDirectory(prefix="live-cycle-", dir=scratch_dir()) as folder:
        for name in GAMES:
            record = exercise(name, (args.build / name / "windows").resolve(), Path(folder), args.repeats)
            result["games"][name] = record
            result.setdefault("mailbox", {})[name] = check_mailbox(args.build / name / "windows/bin" / (name + ".exe"))
            print(name, len(record), "recorded clean exits", flush=True)
    result.update(ok=True, finishedUtc=now())
    write_json(args.reports / "live-cycles.json", result)


if __name__ == "__main__":
    main()
