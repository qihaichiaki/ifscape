"""Play extracted release builds with ordinary Windows messages and browser input only.

Uses the test host separately as a visual reference. Never sends global input, reads
a user's saves, changes system audio or calls a game automation API on a release.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import io
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require, browser_path, native, serve
from tests.support import isolated_desktop
from tests.e2e import vale_route
from tests.support.package_support import VERSION, extract, run, now, entrypoints
from tests.support.playtest_driver import _KEYS, _pixel
from tests.support.windows_capture import Windows
from toolchain.build.package import sha256
from toolchain.projects.project import Project, read_object, scratch_dir, write_json

from PIL import Image
import numpy as np

ROUTES = {"lumenrelay": "journey", "tidal": "win", "skyway": "win", "tide": "win", "vale": "journey"}
OPTIONS = ("--control-dir", "--record", "--feedback", "--script", "--report", "--out",
           "--engine", "--project", "--paused", "--hidden", "--headless")
DEBUG = ("ifscape_control", "ifscape_inspect", "ifscape_stop", "ifscape_run", "ifscape_recording",
         "ifscape-command", "reloadData", "ifscape-replay", "ifscape-live", "playtest.json",
         "ifscape.feedback", "iffeedback.json", "recording not enabled", "fps    %zu entities")
SHORTCUTS = ("F3", "F5", "F6", "F7", "F8", "F9")


def check_program(blob, file):
    """Reject developer-only interfaces and source paths in each shipped program."""
    for pattern in (
        *OPTIONS,
        *DEBUG,
        "Module.ccall",
        "Module.FS",
        "window.ifscape",
        "apps/studio/frontend",
        r"apps\studio\frontend",
        "studio/web",
        r"studio\web",
    ):
        require(all(pattern.encode(enc) not in blob for enc in ("utf8", "utf-16-le")), f"{pattern} in {file}")
    require(not re.search(rb"[a-zA-Z]:[\\/][\x20-\x7e]{10,}", blob), f"Local path in {file}")


def check_bytes(folder, project, platform):
    """Inspect the deployed payload, including the Web archive index and PE imports."""
    files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    require("LICENSES/glm.txt" in files and "README.md" in files, "Missing notices")
    extra = {"README.md", "NOTICE.txt", "LICENSE", "LICENSE.md", "LICENSE.txt"}
    targets = {name for name in files if not name.startswith("LICENSES/") and name not in extra}
    if platform == "web":
        require(targets == {"index.html", "game.js", "game.data", "game.wasm"}, targets)
        page = (folder / "index.html").read_text(encoding="utf8")
        require("type=\"module\"" in page and not any(k in page for k in
                ("location.search", "window.ifscape", "recording", ".ccall", "Module", "patchFiles")), "Host HTML")
        bundle = (folder / "game.data").read_bytes()
        require(bundle[:8] == b"IFSRES1\n", "Unknown Web archive")
        entries = json.loads(bundle[12:12 + int.from_bytes(bundle[8:12], "little")])
        data = [key for key, _, _ in entries]
        programs = ["game.wasm", "game.js"]
        result = {"staticWeb": True}
    else:
        exe = project.id + ".exe"
        require({name for name in targets if not name.startswith("data/")} == {exe}, targets)
        data = [name[5:] for name in targets if name.startswith("data/")]
        programs = [exe]
        result = {"directDLLs": entrypoints(folder / exe)}
    expected = {"game.json", "engine/font.json", "engine/font.png"}
    for base, prefix in [(project.path / "assets", "assets"), (project.path / "scenes", "scenes"),
                         (ROOT / "engine/shaders", "engine/shaders")]:
        for path in base.rglob("*"):
            if path.is_file() and not any(k.startswith(".") for k in path.relative_to(base).parts):
                expected.add(prefix + "/" + path.relative_to(base).as_posix())
    require(len(data) == len(expected) and set(data) == expected, sorted(set(data) ^ expected))
    for file in programs:
        check_program((folder / file).read_bytes(), file)
    return {**result, "resources": len(data), "files": len(files),
            "programBytes": {k: (folder / k).stat().st_size for k in programs}}


class Desktop:
    def __init__(self, project, folder, user, record):
        self.id, self.title = project.id, project.game["title"]
        self.dir, self.user, self.record = folder, user, record
        self.exe = folder / (self.id + ".exe")
        self.api = Windows()
        self.env = os.environ.copy()
        # A scratch directory can be nested under a real checkout. Without an explicit
        # home the Windows player searches its ancestors and can write to that checkout.
        from toolchain.workspace.locations import linked

        root = folder.resolve()
        require(root != user.resolve() and root.is_relative_to(user.resolve()), "Expected a disposable player copy")
        settings = root / ".ifscape.local.json"
        require(
            not (settings.exists() or linked(settings))
            and not any(
                linked(p)
                for p in (folder, root / "userdata", root / "userdata/saves", root / "userdata/saves" / self.id)
            ),
            "Refusing redirected test storage",
        )
        self.env["IFSCAPE_HOME"] = str(root)
        system = Path(os.environ["SystemRoot"])
        self.env.update(PATH=os.pathsep.join(map(str, (system / "System32", system))),
                        LOCALAPPDATA=str(user / "private"))
        self.saves = folder / "userdata/saves" / self.id

    def start(self):
        begin = time.perf_counter()
        self.proc = subprocess.Popen([str(self.exe)], cwd=self.user, env=self.env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.window, self.pid, self.handle = self.api.lookup("GLFW30", self.title, self.exe, self.proc.pid)
        self.record.setdefault("openMs", []).append(round((time.perf_counter() - begin) * 1000, 2))
        area = wt.RECT()
        require(self.api.client(self.window, ct.byref(area)), "Missing game surface")
        self.size = area.right, area.bottom
        self.record["size"] = list(self.size)
        self.wait(.35)

    def close(self):
        if self.proc.poll() is None:
            self.api.message(self.window, self.pid, 0x0010)
        require(self.proc.wait(timeout=15) == 0, "Nonzero exit")
        self.api.close(self.handle)

    def check_options(self):
        for key in OPTIONS:
            flags = [] if key in ("--paused", "--hidden", "--headless") else [str(self.user / "unused")]
            result = subprocess.run([str(self.exe), key, *flags], cwd=self.user, env=self.env, timeout=10)
            require(result.returncode == 2 and not (self.user / "unused").exists(), key)
        self.record["rejectedOptions"] = list(OPTIONS)

    def send(self, msg, arg, bits):
        require(self.api.pid(self.window) == self.proc.pid and self.proc.poll() is None, "Player closed")
        require(self.api.post(self.window, msg, arg, bits), "Window event failed")

    def key(self, name, down):
        _, vk, scan = _KEYS[name]
        self.send(0x100 if down else 0x101, vk, 1 | (scan << 16) | (0 if down else 0xC0000000))

    def mouse(self, x, y, down):
        px, py = _pixel(x, y, *self.size)
        point = int(round(px)) | (int(round(py)) << 16)
        self.send(0x200, 0, point)
        self.send(0x201 if down else 0x202, int(down), point)

    def image(self):
        return self.api.capture(self.window, self.proc.pid).convert("RGB")

    def read(self):
        return {path.stem[5:]: json.loads(path.read_text(encoding="utf8")) for path in self.saves.glob("save-*.json")}

    def wait(self, seconds):
        time.sleep(seconds)


@contextmanager
def desktop(project, folder, user, record, *, audit=True):
    switch = ct.windll.user32.SetThreadDpiAwarenessContext
    switch.restype, switch.argtypes = ct.c_void_p, [ct.c_void_p]
    previous = switch(-4)
    require(previous, "Cannot use player pixel coordinates")
    player = Desktop(project, folder, user, record)
    try:
        if audit:
            player.check_options()
        player.start()
        yield player
        player.close()
        require(not (user / "private/Ifscape").exists(), "Unexpected legacy data")
    finally:
        if hasattr(player, "proc") and player.proc.poll() is None:
            player.proc.terminate()
            player.proc.wait(timeout=10)
        switch(previous)


class Browser:
    def __init__(self, project, page, url, record):
        self.id, self.page, self.url, self.record = project.id, page, url, record

    def start(self):
        begin = time.perf_counter()
        self.page.goto(self.url + "?record=1&test=1&paused=1")
        self.page.wait_for_selector("#loader[hidden]", state="attached", timeout=20000)
        self.record.setdefault("openMs", []).append(round((time.perf_counter() - begin) * 1000, 2))
        found = self.page.evaluate("""async () => ({
          globals:['Module','ifscape','ccall','FS','ifscapeError','bindPlayer','createPlayer']
              .filter(name=>name in window),
          exports:WebAssembly.Module.exports(await WebAssembly.compileStreaming(fetch('game.wasm'))),
          loaded:performance.getEntriesByType('navigation').length
        })""")
        require(not found["globals"] and not any("ifscape" in f["name"].lower() for f in found["exports"]), found)
        self.record.update(found)
        self.wait(.35)

    def close(self):
        self.page.goto("about:blank")

    def key(self, name, down):
        (self.page.keyboard.down if down else self.page.keyboard.up)(_KEYS[name][0])

    def mouse(self, x, y, down):
        self.page.mouse.move(x, y)
        (self.page.mouse.down if down else self.page.mouse.up)()

    def image(self):
        return Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")

    def read(self):
        return self.page.evaluate("""id=>Object.fromEntries(Object.entries(localStorage)
            .filter(([k])=>k.startsWith('ifscape:'+id+':')).map(([k,v])=>[k.split(':')[2],JSON.parse(v)]))""", self.id)

    def wait(self, seconds):
        self.page.wait_for_timeout(1000 * seconds)


@contextmanager
def browser(project, folder, user, record):
    from playwright.sync_api import sync_playwright
    with serve(folder) as url, sync_playwright() as pw:
        chrome = pw.chromium.launch(headless=True, executable_path=browser_path())
        try:
            page = chrome.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
            record.update(browser=chrome.version, pageErrors=[], downloads=[], outside=[], navigations=[])
            page.on("pageerror", lambda error: record["pageErrors"].append(str(error)))
            page.on("request", lambda req: record["outside"].append(req.url)
                    if not req.url.startswith((url, "blob:", "data:")) else None)
            page.on("download", lambda item: record["downloads"].append(item.suggested_filename))
            page.on("framenavigated", lambda frame: record["navigations"].append(frame.url.removeprefix(url)))
            player = Browser(project, page, url, record)
            player.start()
            yield player
            require(not (record["pageErrors"] or record["downloads"] or record["outside"]), record)
            require(len(record["navigations"]) == len(record["openMs"]) * 2 - 1, "F5 reloaded the game")
        finally:
            chrome.close()


def tide_route():
    """An ordinary keyboard route with space for small variations in key timing."""
    # Keep win.json as the exact simulation test. Here events arrive on a live
    # clock. Swim above the sixth jelly, then descend to the pearl after passing
    # it. In the last chapter start the dash later to clear the pair.
    events = [
        (0, "+ENTER"), (2, "+D", "-ENTER"),
        (83, "+W"), (125, "-W"), (177, "+SPACE"), (193, "-SPACE"),
        (240, "+S"), (330, "-S", "+SPACE"), (345, "-SPACE"), (385, "+W"), (430, "-W"),
        (455, "+SPACE"), (470, "-SPACE"),
        (498, "+S"), (548, "-S"), (604, "+W"), (643, "+SPACE"), (658, "-SPACE"), (679, "-W"),
        (743, "+S"), (808, "-S", "+SPACE"), (827, "-SPACE"), (855, "+S"), (866, "-S"),
        (894, "+W"), (914, "-W"), (948, "+SPACE"), (963, "-SPACE"),
        (978, "+W"), (1033, "-W"), (1051, "+SPACE"), (1066, "-SPACE"),
        (1084, "+S"), (1156, "-S", "+SPACE"), (1171, "-SPACE"),
        (1226, "+S", "-D"), (1257, "-S", "+D"), (1305, "+W"),
        (1335, "+SPACE"), (1346, "-SPACE"), (1377, "-W"), (1424, "+S"), (1472, "-S"),
        (1484, "+SPACE"), (1499, "-SPACE"), (1587, "-D"),
    ]
    steps = []
    previous = 0
    for tick, *keys in events:
        if tick > previous:
            steps.append({"op": "advance", "frames": tick - previous})
        steps.extend({"op": "key", "key": key[1:], "down": key[0] == "+"} for key in keys)
        previous = tick
    return steps


def check_tide_timing(exe, steps, runs=96):
    """Additional deterministic checks in the separate test host, never in a release."""
    ticks, hits = [], []
    with native(exe) as host:
        for seed in range(runs):
            rng = random.Random(seed)
            commands = [{"op": "reset"}]
            planned = actual = 0
            for step in steps:
                if step["op"] == "advance":
                    planned += step["frames"]
                    at = planned + rng.choice((-1, 0, 1))
                    require(at > actual, "Overlapping input groups")
                    commands.append({"op": "step", "frames": at - actual})
                    actual = at
                else:
                    if commands[-1]["op"] == "key" and rng.random() < .1:
                        commands.append({"op": "step", "frames": 1})
                        actual += 1
                    commands.append(step)
            result = host.send(*commands, {"op": "step", "frames": 24})
            state = result["final"]["state"]
            require(result["ok"] and state["phase"] == "won" and state["pearls"] == 9,
                    ("Real-time route failed under jitter", seed, state))
            ticks.append(state["ticks"])
            hits.append(state["hits"])
    return {"host": "test", "runs": runs, "won": len(ticks), "minTicks": min(ticks),
            "maxTicks": max(ticks), "maxHits": max(hits)}


def victory(project):
    game = project.id
    if game == "tide":
        return tide_route()
    if game == "vale":
        return vale_route.route()
    if game == "skyway":
        # Three real navigation clicks leave free-running timing tolerance.
        return [{"op": "mouse", "button": "LEFT", "x": x, "y": y, "down": down}
                if down is not None else {"op": "advance", "frames": frames}
                for x, y, frames in ((560, 360, 102), (1040, 200, 151), (1040, 520, 105))
                for down in (True, False, None)]
    steps = read_object(project.path / "tests" / (ROUTES[game] + ".json"))["steps"]
    for i, step in enumerate(steps):
        if game == "lumenrelay" and step.get("path") == "/state/complete":
            steps = steps[:i + 1]
            break
    return steps


def tap(player, name, seconds=.055):
    player.key(name, True)
    player.wait(seconds)
    player.key(name, False)
    player.wait(seconds)


def play(player, steps):
    """Send just the documented keys and pointer positions against a running clock."""
    events = []
    started = time.perf_counter()
    ticks = 0
    for step in steps:
        op = step["op"]
        if op == "advance":
            ticks += step["frames"]
            continue
        if op not in ("key", "mouse", "tap"):
            continue
        delay = started + ticks / 60 - time.perf_counter()
        if delay > 0:
            player.wait(delay)
        events.append({"tick": ticks, "actualMs": round((time.perf_counter() - started) * 1000, 2), **step})
        if op == "key":
            player.key(step["key"], step["down"])
        elif op == "mouse":
            player.mouse(step["x"], step["y"], step["down"])
        else:
            player.key(step["key"], True)
            player.wait(.019)
            player.key(step["key"], False)
            ticks += 2
    player.wait(max(.1, started + ticks / 60 - time.perf_counter()))
    return events


def capture(player, out, name):
    frame = player.image()
    require(frame.width > 480 and min(np.array(frame).std(axis=(0, 1))) > 6, (name, frame.size, "empty"))
    path = out / (name + ".png")
    frame.save(path)
    player.record.setdefault("captures", {})[path.name] = sha256(path)
    return np.array(frame.resize((1280, 720)), dtype=np.int16)


def check_frames(player, out, opening, trial):
    if trial:
        trial.mark("won", "image")
    before = capture(player, out, "victory")
    if trial:
        trial.victory(before)
        trial.mark("after-keys", "image")
    for name in SHORTCUTS:
        tap(player, name, .033)
    player.wait(.2)
    after = capture(player, out, "after-keys")
    player.record["shortcuts"] = list(SHORTCUTS)
    change = lambda a, b: round(float(np.abs(a - b).mean()), 4)
    player.record.update(fromOpening=change(opening, before), shortcutDelta=change(after, before),
                         overlayDelta=change(after[8:46, 8:768], before[8:46, 8:768]))


def observe(player, steps, out, trial=None):
    images = not trial or trial.visual
    if trial:
        trial.mark("opening", "save")
    require(player.read() == {}, "Existing save in isolated player")
    if images:
        if trial:
            trial.mark("opening", "image")
        opening = capture(player, out, "opening")
    if player.id in ("tide", "vale"):
        if trial:
            trial.mark("mute", "input")
        tap(player, "M")
    if trial:
        trial.mark("mute", "save")
        require(player.read().get("journey", {}).get("muted") is True, "Mute preference was not saved")
        trial.play(steps)
    else:
        player.record["events"] = play(player, steps)
    player.wait(.3)
    if images:
        check_frames(player, out, opening, trial)
    if trial:
        trial.mark("won", "save" if images else "unconfirmed")
    progress = player.record["saved"] = player.read()
    if trial:
        require(progress.get("journey", {}).get("best", 0) > 0, "No completed journey in the save")
        trial.mark("reopen", "startup")
    if player.id in ("skyway", "tidal"):
        require(progress == {}, progress)
        return
    player.close()
    player.start()
    if images:
        if trial:
            trial.mark("reopen", "image")
        capture(player, out, "reopened")
    if trial:
        trial.mark("reopen", "save")
    require(player.read() == progress, "Save not retained")
    if player.id in ("tide", "vale"):
        tap(player, "M")
        switched = player.record["afterToggle"] = player.read()
        if player.id == "tide":
            require(progress.get("muted") is True and switched.get("muted") is False, switched)
            require(progress.get("best", 0) > 0 and progress["best"] == switched.get("best"), progress)
        else:
            require(progress["journey"]["muted"] is True and switched["journey"]["muted"] is False, switched)
            require(progress["journey"]["best"] > 0 and
                    progress["journey"]["best"] == switched["journey"]["best"], progress)
    else:
        require(progress.get("best") == [2, 4, 4, 5, 8, 9], progress)


def visual_reference(project, platform, root, out, steps, result):
    script = {"steps": steps + [{"op": "advance", "frames": 24}, {"op": "capture", "name": "reference"}]}
    ref = run(project, platform, root, script, out)
    state = ref["final"]["state"]
    require(state.get("complete") or state.get("phase") in ("won", "complete"), "Reference must finish")
    with Image.open(out / "reference.png") as image:
        target = np.array(image.convert("RGB").resize((1280, 720)), dtype=np.int16)
    errors = {}
    if project.id == "vale":
        result["referenceStages"] = vale_route.references(out, state)
    input_only = result.get("coverage") == "inputAndSaveOnly"
    for name in (() if input_only else ("opening", "victory", "after-keys")):
        with Image.open(out / (name + ".png")) as image:
            observed = np.array(image.convert("RGB").resize((1280, 720)), dtype=np.int16)
        errors[name] = round(float(np.abs(observed - target).mean()), 4)
    result["reference"] = {"frame": ref["final"]["frame"], "phase": state.get("phase", "complete"),
                           "meanRGB": errors, "sha256": sha256(out / "reference.png")}
    if input_only:
        return  # A separate diagnostic. Never eligible for full release evidence.
    if project.id == "vale":
        result["checking"] = {"stage": "comparison", "kind": "image"}
    # Time, particles, rotations and the displayed player score vary in free-running builds.
    require(max(errors["victory"], errors["after-keys"]) < min(28, errors["opening"] * .75), errors)
    require(result["overlayDelta"] < 18 and result["shortcutDelta"] < 12, result["overlayDelta"])


def exercise(args, project, platform):
    stem = project.id + "-" + platform
    print("Playing", stem, flush=True)
    out = args.reports / "retail" / stem
    out.mkdir(parents=True, exist_ok=True)
    manifest = read_object(args.dist / (stem + ".manifest.json"))
    host = read_object(args.hosts / (stem + ".manifest.json"))
    require(manifest["profile"] == "release" and host["profile"] == "test" and manifest["identity"] == host["identity"]
            and manifest["version"] == host["version"] == VERSION, f"Wrong profile {stem}")
    result = {"version": VERSION, "identity": manifest["identity"], "hostSha256": host["sha256"]}
    with tempfile.TemporaryDirectory(prefix="retail-", dir=scratch_dir()) as temp:
        root = Path(temp).resolve()
        game = root / "独立 游戏" / stem
        result.update(extract(args.dist, stem, game))
        result.update(check_bytes(game, project, platform))
        if args.previous:
            previous = read_object(args.previous / (stem + ".manifest.json"))
            result.update(previousSha256=previous["sha256"], previousBytes=previous["bytes"],
                          deltaBytes=result["zipBytes"] - previous["bytes"])
        steps = victory(project)
        input_only = getattr(args, "input_only", False)
        trial = None
        if project.id == "vale":
            result["checking"] = {"stage": "open", "kind": "startup"}
        try:
            session = (browser(project, game, root, result) if platform == "web" else
                       desktop(project, game, root, result, audit=not input_only))
            with session as player:
                if project.id == "vale":
                    trial = vale_route.Trial(player, out, capture, input_only)
                observe(player, steps, out, trial)
                if trial:
                    trial.mark("close", "exit")
            if trial:
                trial.mark("reference", "reference")
            reference = root / "host"
            extract(args.hosts, stem, reference)
            visual_reference(project, platform, reference, out, steps, result)
            if stem == "tide-windows":
                result["timing"] = check_tide_timing(reference / "tide.exe", steps)
            if stem == "vale-windows" and not input_only:
                from tests.e2e.vale_evidence import check_vale_timing
                trial.mark("timing", "route")
                baseline = project.path/"tests/journey.json"
                result["timing"] = {**vale_route.check_timing(reference/"vale.exe", baseline),
                                    "hostSha256": host["sha256"]}
                check_vale_timing(result["timing"], sha256(baseline), host["sha256"])
            result.pop("checking", None)
            result["ok"] = True
        except Exception as exc:
            if project.id == "vale":
                result["ok"] = False
                if trial:
                    trial.failed(exc)
                else:
                    result["failure"] = {**result.pop("checking"), "error": type(exc).__name__}
            raise
        finally:
            write_json(out / "play.json", result)
        detail = "input and save only" if input_only else result["reference"]["meanRGB"]
        print(stem, "passed", detail, result["saved"], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--projects", type=Path, help="Parent containing all five matching sources")
    source.add_argument("--lumen", type=Path, help="External copy when using the four bundled sources")
    for key in ("dist", "hosts", "reports"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--platform", action="append", choices=("windows", "web"))
    parser.add_argument("--game", action="append", choices=ROUTES)
    parser.add_argument("--input-only", action="store_true",
                        help="Windows Vale only: ordinary input/save diagnostic on an isolated desktop, no release screenshots")
    args = parser.parse_args()
    if args.input_only:
        if sys.platform != "win32" or args.platform != ["windows"] or args.game != ["vale"]:
            parser.error("--input-only is for --game vale --platform windows on Windows")
        api = isolated_desktop.Windows()
        if api.name(api.current(api.thread())) == api.input_name():
            raise SystemExit(isolated_desktop.run(api, sys.argv, 0))
    result = {"version": VERSION, "startedUtc": now(), "packages": {}}
    for game in args.game or ROUTES:
        source = args.projects / game if args.projects else (args.lumen if game == "lumenrelay" else ROOT / "examples"/game)
        project = Project.load(str(source))
        require(project.id == game, "Wrong project for " + game)
        for platform in args.platform or ["windows", "web"]:
            result["packages"][game + "-" + platform] = exercise(args, project, platform)
    result.update(ok=True, finishedUtc=now())
    if not args.game and not args.platform:
        write_json(args.reports / "retail.json", result)


if __name__ == "__main__":
    main()
