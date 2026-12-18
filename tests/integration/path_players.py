"""A disposable Windows association, a different cwd, F8 and an immutable synthetic old library."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.playtest_driver import Driver
from tests.support.package_support import extract, now, sha256
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.sessions.live import alive


def cli(*args, expect=None, cwd=None):
    proc = subprocess.run([sys.executable, "-B", str(ROOT / "ifscape.py"), *map(str, args), "--json"],
                          cwd=cwd or ROOT, capture_output=True, encoding="utf-8", timeout=1200)
    data = json.loads(proc.stdout)
    require(proc.returncode == (1 if expect else 0) and data.get("error", {}).get("code") == expect,
            (args, data.get("error"), proc.stderr[-900:]))
    return data


def capture(player, directory, note, *, fail=False):
    with host.native(player, associated=True) as game:
        driver = Driver(game, directory)
        driver.key("RIGHT", True)
        game.send({"op": "step", "frames": 62})
        driver.tap("F8")
        driver.key("RIGHT", False)
        driver.note(note)
        driver.button("保存反馈")
        panel = driver.state()["playtest"]
        if fail:
            require(panel["open"] and driver.read(0) == note and not panel["lastSaved"], panel)
            return
        require(not panel["open"] and panel["lastSaved"], panel)
        file = directory / panel["lastSaved"]
        packet = read_object(file)
        require(packet["note"] == note and packet["anchor"]["ticks"] == 62, "Wrong packet")
        return file


def root_switch(player, home, target):
    """Keep a real player's F8 draft open through a failed and a successful switch."""
    old = home / "userdata/feedback"
    settings = home / ".ifscape.local.json"
    before = settings.read_bytes()
    note = "模拟·切换前未保存"
    with host.native(player, associated=True) as game:
        driver = Driver(game, old)
        game.send({"op": "step", "frames": 7})
        driver.tap("F8")
        driver.note(note)
        op = ("paths", "set", "data", target)
        preview = cli(*op, "--preview")
        require(preview["canApply"], "Unexpected conflict on initial preview")
        target.mkdir()
        marker = target / "saves"
        marker.write_bytes(b"occupied")
        failure = cli(*op, "--revision", preview["revision"], expect="not_writable")
        require(failure["error"]["key"] == "saves" and settings.read_bytes() == before
                and marker.read_bytes() == b"occupied" and driver.read(0) == note, "Failed apply changed state")
        marker.unlink()
        cli(*op, "--revision", preview["revision"])
        new_file = capture(player, target / "feedback", "模拟·新玩家")
        driver.button("保存反馈")
        old_file = old / driver.state()["playtest"]["lastSaved"]
        require(read_object(old_file)["note"] == note, "Running player switched stores")
    old_id, new_id = read_object(old_file)["id"], read_object(new_file)["id"]
    require(cli("feedback", "show", old_id, "--store", old)["note"] == note
            and cli("feedback", "show", new_id)["note"] == "模拟·新玩家", "ID lookup after switch")
    cli("feedback", "show", old_id, expect="feedback_not_found")
    cli("paths", "reset", "data")
    require(cli("feedback", "show", old_id)["note"] == note, "Restore lost player feedback")
    cli("feedback", "show", new_id, expect="feedback_not_found")


def live_check(project, binary, cwd, folder):
    """Start via CLI and address only that hidden window. A second CLI resolves the same ID."""
    options = ("live", project, "--dev", "--build-dir", binary.parent)
    started = cli(*options, "--start", "--paused", "--hidden", "--no-build", cwd=cwd)
    try:
        pid = started["pid"]
        proc = SimpleNamespace(pid=pid, poll=lambda: None if alive(pid) else 0, args=["--hidden"])
        def send(*steps):
            return cli(*options, *(s for step in steps for s in ("--op", json.dumps(step))), cwd=cwd)
        driver = Driver(SimpleNamespace(proc=proc, send=send), folder)
        driver.tap("F8")
        driver.note("模拟·后台接手")
        driver.button("保存反馈")
        identifier = driver.state()["playtest"]["lastSaved"].split(".")[0]
        require(cli("feedback", "show", identifier, cwd=cwd)["note"] == "模拟·后台接手", "Wrong live file")
    finally:
        host.released(cli(*options, "--close", cwd=cwd)["released"])


def exercise(args, temp):
    result = {"started": now(), "simulatedOnly": True}
    exe = temp / "玩家 standalone" / "skyway.exe"
    shutil.copytree(args.bin, exe.parent)
    home = temp / "独立目录"
    home.mkdir()
    work = temp / "其他工作目录"
    work.mkdir()
    # A marker beside the EXE is a local preference and must not come from the build.
    require(not (exe.parent / ".ifscape-engine.json").exists(), "Unexpected in-package association")
    with patch.dict(os.environ, IFSCAPE_HOME=str(home)):
        cli("paths", "associate", exe, cwd=work)
        default = home / "userdata/feedback"
        original = capture(exe, default, "模拟·默认位置")
        original_hash = sha256(original)
        result["zeroConfig"] = cli("feedback", "show", read_object(original)["id"], cwd=work)["note"]
        custom = temp / "单设 反馈"
        cli("paths", "set", "feedback", custom)
        other = capture(exe, custom, "模拟·单独设置")
        identifier = read_object(other)["id"]
        other_hash = sha256(other)
        root = temp / "新根"
        result["rootChanged"] = list(cli("paths", "set", "data", root)["changes"])
        require(cli("feedback", "show", identifier, cwd=work)["note"] == "模拟·单独设置", "Lost explicit override")
        result["idAfterRestart"] = True
        cli("paths", "reset", "feedback")
        require(cli("feedback", "list")["count"] == 0, "Unexpected copy")
        capture(exe, root / "feedback", "模拟·跟随数据根")
        cli("paths", "reset", "data")
        require(cli("feedback", "show", read_object(original)["id"])["note"] == result["zeroConfig"], "Reset failed")
        root_switch(exe, home, temp / "待切换 数据")
        result["concurrentPlayers"] = True
        disconnected = temp / "不可用"
        cli("paths", "set", "feedback", disconnected)
        disconnected.write_bytes(b"disconnected volume")
        capture(exe, disconnected, "模拟·断开后保留文字", fail=True)
        require(sha256(other) == other_hash and sha256(original) == original_hash, "Original changed")
        result.update(originalIntact=True, draftRetained=True)
        cli("paths", "reset", "feedback")
        if args.old:
            legacy = temp / "old"
            extract(args.old, "skyway-dev-windows", legacy)
            with host.native(legacy / "skyway.exe") as game:
                driver = Driver(game, temp)
                driver.tap("F8")
                driver.note("模拟·旧版意见")
                driver.button("保存反馈")
                folder = game.folder / "local/Ifscape/feedback"
                saved = next(folder.glob("*.iffeedback.json"))
                digest = sha256(saved)
                command = ("paths", "migrate", "feedback", "--from", folder)
                require(cli(*command)["copied"] == 0 and cli(*command, "--copy")["copied"] == 1
                        and cli(*command, "--copy")["copied"] == 0 and cli(*command, "--verify")["ok"], "Migration")
                require(sha256(saved) == digest, "Migration wrote to source")
                ref = read_object(saved)["id"]
                require(cli("feedback", "show", ref)["engine"] == "0.2.0", "Wrong legacy version")
                cli("feedback", "replay", ref, "--project", "skyway", "--no-build", expect="version_mismatch")
                result.update(legacyRead=True, missingVersionRejected=True, retryDeduplicated=True)
        if args.project:
            live_check(args.project.resolve(), args.bin.resolve(), work, default)
            result["backgroundCli"] = True
        if args.web:
            with host.browser(args.web, test=False) as game:
                driver = Driver(game, temp)
                driver.key("RIGHT", True)
                driver.tap("F8")
                frame = driver.wait(lambda s: s["playtest"]["open"])["frame"]
                driver.note("模拟·浏览器下载")
                driver.key("RIGHT", False)
                driver.tap("F7")
                focused = driver.state()
                require(game.page.evaluate("document.activeElement.id") == "ifscape-note"
                        and not focused["input"]["keys"] and not focused["input"]["buttons"]
                        and focused["frame"] == frame and driver.read(0) == "模拟·浏览器下载",
                        "Typing in the feedback field leaked player input")
                driver.tap("ESCAPE")
                require(game.page.evaluate("document.activeElement.id") == "canvas"
                        and driver.state()["playtest"]["open"], "Escape did not return to the canvas")
                result["webInputFocus"] = True
                web = driver.save()
            imported = cli("feedback", "import", web, cwd=work)
            require(sha256(Path(imported["importedFile"])) == sha256(web), "Web bytes changed")
            with host.native(exe, feedback=web) as game:
                require("模拟·浏览器下载" in Driver(game, temp).read(1), "Native import failed")
            result["browserImport"] = True
    return {**result, "ok": True, "finished": now()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True, help="skyway Windows --dev binary directory")
    parser.add_argument("--web", type=Path, help="skyway Web --dev directory")
    parser.add_argument("--old", type=Path, help="v0.2.0 distribution")
    parser.add_argument("--project", type=Path, help="matching source for CLI live test with a build tree")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="associated-") as tmp:
        result = exercise(args, Path(tmp))
    write_json(args.report, result)
    print(result)


if __name__ == "__main__":
    main()
