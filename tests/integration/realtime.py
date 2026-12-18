"""Exercise real-time loops, keyboard/pointer controls, save persistence and audio signals."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import host
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, GAMES, VERSION, extract, now
from toolchain.projects.project import read_object, write_json, scratch_dir

ANALYSE = """async () => {
    const context = Module.audioContext;
    const gain = Module.mixers.values().next().value.gain;
    const meter = context.createAnalyser();
    gain.connect(meter);
    const samples = new Float32Array(meter.fftSize);
    let peak = 0, transitionPeak = 0, windows = 0;
    const start = context.currentTime;
    // Include the previous render quantum and the analyser history in a separate metric.
    const settle = 2 * meter.fftSize / context.sampleRate + .02;
    for (let i = 0; i < 400 && context.currentTime - start < settle + .3; ++i) {
        await new Promise(resolve => requestAnimationFrame(resolve));
        meter.getFloatTimeDomainData(samples);
        let current=0;
        for (const n of samples) current=Math.max(current,Math.abs(n));
        if (context.currentTime-start < settle) transitionPeak=Math.max(transitionPeak,current);
        else { peak=Math.max(peak,current); ++windows; }
    }
    gain.disconnect(meter);
    return {peak, transitionPeak, settle, windows, gain:gain.gain.value,
            elapsed: context.currentTime - start, sampleRate:context.sampleRate, state:context.state};
}"""


def native_session(name, exe):
    with host.native(exe) as player:
        initial = player.send({"op": "inspect"})["final"]
        require(initial["frame"] == 0 and initial["state"]["phase"] == "menu", "Paused at launch")
        key = "D" if name == "tide" else "W"
        moved = player.send({"op": "tap", "key": "ENTER"},
                            {"op": "key", "key": key, "down": True},
                            {"op": "step", "frames": 40},
                            {"op": "key", "key": key, "down": False})["final"]
        require(moved["frame"] == 42 and moved["state"]["phase"] == "playing", moved["state"])
        one = player.send({"op": "step", "frames": 1})["final"]
        require(one["frame"] == 43 and one["paused"], "Live single step")
        player.send({"op": "pause", "value": False})
        time.sleep(2.5)
        current = player.send({"op": "pause", "value": True})["final"]
        require(current["frame"] > 120 and current["performance"]["fps"] > 0, "No time progression")
        audio = current["audio"]
        require(audio["activated"] and audio["monitorMuted"] and audio["mixedFrames"] > 1000
                and audio["signalPeak"] > 0, "No signal from the real callback")
        batch = 25
        start = time.perf_counter()
        restarted = player.send(*[{"op": "reset"} for _ in range(batch)])["final"]
        duration = 1000 * (time.perf_counter() - start)
        require(restarted["frame"] == 0 and restarted["generation"] == initial["generation"] + batch,
                "Restart count")
        require(restarted["resources"]["gpu"]["objects"] == initial["resources"]["gpu"]["objects"],
                "GPU object count grew on restart")
        require(restarted["audio"]["decodedBytes"] == initial["audio"]["decodedBytes"], "PCM growth")
        time.sleep(.3)
        after = player.send({"op": "inspect"})["final"]
        require(after["audio"]["mixedFrames"] > 1000 and after["audio"]["signalPeak"] > 0, "Audio after restart")
        require(not after["errors"] and not after["warnings"], after["errors"] + after["warnings"])
    return {
        "startupMs": round(player.startup, 3), "singleStepFrames": [moved["frame"], one["frame"]],
        "frame": current["frame"], "performance": current["performance"], "audio": audio,
        "batchRestarts": batch, "restartRoundTripMs": round(duration, 3),
        "audioPeakAfterRestarts": after["audio"]["signalPeak"], "released": player.released,
    }


def web_session(name, folder, executable):
    with host.browser(folder, test=False, executable=str(executable)) as player:
        page = player.page
        page.set_default_timeout(15000)
        observations = {}

        def observe(label, condition):
            s = page.wait_for_function("""() => {
                if (!window.ifscape) return false;
                const x = ifscape.inspect(), s=x.state, p=x.entities.player.position;
                return (""" + condition + """) && {frame:x.frame, phase:s.phase, position:p,
                    hud:s.hud, muted:s.muted, viewport:x.performance.viewport, audio:x.audio.activated};
            }""").json_value()
            observations[label] = s
            return s

        def click(x, y):
            width, height = page.viewport_size["width"], page.viewport_size["height"]
            scale = min(width / 1280, height / 720)
            page.mouse.click((width - scale * 1280) * 0.5 + x * scale, (height - scale * 720) * 0.5 + y * scale)

        observe("menuBeforeGesture", "s.phase === 'menu' && !s.muted && !x.audio.activated")
        page.set_viewport_size({"width": 1040, "height": 810})
        observe("resize", "x.performance.viewport[0] === 1040 && x.performance.viewport[1] === 810")
        if name == "vale":
            click(238, 510)
            observe("guide", "s.phase==='guide' && x.audio.activated")
            click(630, 558)
            observe("return", "s.phase==='menu'")
            click(215, 441)
        else:
            click(324, 428)
        start = observe("start", "s.phase==='playing' && x.audio.activated")
        sound = page.evaluate(ANALYSE)
        require(sound["state"] == "running" and sound["elapsed"] > 0 and sound["peak"] > .00001, sound)
        key = "d" if name == "tide" else "w"
        dim = 0 if name == "tide" else 2
        page.keyboard.down(key)
        delta = 25 if name == "tide" else .5
        observe("movement", f"Math.abs(p[{dim}] - ({start['position'][dim]})) > {delta}")
        page.keyboard.down("Space")
        observe("ability", "s.cooldownFrames>0" if name == "tide" else "s.gliding")
        page.keyboard.up("Space")
        page.keyboard.up(key)
        if name == "vale":
            yaw = page.evaluate("ifscape.inspect().state.yaw")
            page.mouse.move(360, 300)
            page.mouse.down(button="right")
            page.mouse.move(540, 360, steps=5)
            page.mouse.up(button="right")
            observe("orbit", f"Math.abs(s.yaw - ({yaw})) > 1")
            page.mouse.wheel(0, -120)
            page.keyboard.press("c")
            observe("recenter", "Math.abs(s.yaw)<0.01")
        page.keyboard.press("Tab")
        observe("hide", "s.hud===false")
        page.keyboard.press("Tab")
        observe("show", "s.hud===true")
        click(1168, 45)
        paused = observe("pause", "s.phase==='paused' && x.frozen")
        hold = observe("pausedPhysics", f"x.frame >= {paused['frame'] + 8}")
        require(hold["position"] == paused["position"], "Position changed while paused")
        click(630, 428 if name == "tide" else 462)
        observe("resume", "s.phase==='playing' && !x.frozen")
        page.keyboard.press("m")
        observe("mute", "s.muted && x.audio.volume===0")
        muted = page.evaluate(ANALYSE)
        require(muted["peak"] == 0 and muted["gain"] == 0 and muted["windows"] > 0, muted)
        # A replay on the normal page cannot replace active play or write to player storage.
        isolated = page.evaluate("""() => {
          const prior=JSON.stringify(localStorage), a=ifscape.inspect();
          const report=ifscape.run({steps:[{op:'tap',key:'M'},{op:'tap',key:'M'}]});
          const b=ifscape.inspect();
          return {ok:report.ok, stable:prior===JSON.stringify(localStorage) &&
            a.frame===b.frame && a.generation===b.generation && JSON.stringify(a.state)===JSON.stringify(b.state),
            keys:Object.keys(localStorage)};
        }""")
        require(isolated["ok"] and isolated["stable"] and isolated["keys"], isolated)
        page.reload(wait_until="domcontentloaded")
        observe("persistentMute", "s.muted && !x.audio.activated && s.phase==='menu'")
        page.keyboard.press("m")
        observe("unmute", "!s.muted && x.audio.activated")
        page.keyboard.press("Enter")
        observe("restart", "s.phase==='playing'")
        page.set_viewport_size({"width": 1280, "height": 720})
        observe("nativeSize", "x.performance.viewport[0] === 1280 && x.performance.viewport[1] === 720")
        page.wait_for_timeout(1000)
        realtime = page.evaluate("""async () => {
            const start = ifscape.inspect(), times = [];
            let elapsed=0, previous=performance.now();
            while (elapsed<2200 && times.length<1200) {
                await new Promise(r=>requestAnimationFrame(r));
                const now=performance.now(), dt=now-previous;
                elapsed+=dt; times.push(dt); previous=now;
            }
            times.sort((a,b)=>a-b);
            const end=ifscape.inspect(), perf=end.performance;
            return {durationMs:elapsed, rafCount:times.length, fps:1000*times.length/elapsed,
                simulationHz:1000*(end.frame-start.frame)/elapsed, p95IntervalMs:times[Math.ceil(.95*times.length)-1],
                droppedSteps:perf.droppedSteps-start.performance.droppedSteps, performance:perf,
                gpu:end.resources.gpu, audio:end.audio, warnings:end.warnings, errors:end.errors};
        }""")
        require(realtime["fps"] > 0 and realtime["simulationHz"] > 0
                and not realtime["errors"] and not realtime["warnings"], realtime)
        page.keyboard.press("F5")
        observe("reload", "s.phase==='menu' && x.generation>1 && x.audio.activated")
        again = page.evaluate(ANALYSE)
        require(again["peak"] > 0, "Music after F5")
    return {"browser": player.version, "startupMs": round(player.startup, 3), "checks": observations,
            "output": sound, "muted": muted, "afterReload": again,
            "replayIsolation": isolated, "realtime": realtime, "released": player.released}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--browser", type=Path, action="append", help="browser executable, repeatable")
    args = parser.parse_args()
    browsers = args.browser or [
        p for p in (Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe",
                    Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe") if p.is_file()
    ]
    require(browsers, "Install a Chromium browser or pass --browser")
    evidence = {"version": VERSION, "startedUtc": now(), "packages": {}, "windows": {}, "web": {}}
    with tempfile.TemporaryDirectory(prefix="ifscape-interactive-", dir=scratch_dir()) as temp:
        root = Path(temp)
        for name in GAMES:
            folder = root / (name + "-windows")
            evidence["packages"][folder.name] = extract(args.dist, folder.name, folder)
            print("Windows", name, flush=True)
            evidence["windows"][name] = native_session(name, folder / (name + ".exe"))
            web = root / (name + "-web")
            evidence["packages"][web.name] = extract(args.dist, web.name, web)
            for browser in browsers:
                print(browser.name, name, flush=True)
                results = evidence["web"].setdefault(browser.stem, {})
                results[name] = web_session(name, web, browser)
                if name == "tide":
                    report = root / (browser.stem + "-pointer.json")
                    subprocess.run([sys.executable, str(ROOT / "examples/tide/tests/browser_input.py"), str(web),
                                    "--browser", str(browser), "--report", str(report)],
                                   check=True, stdout=subprocess.DEVNULL, timeout=90)
                    details = read_object(report)
                    require(details["ok"], details["errors"])
                    results[name]["pointerRegression"] = details["checks"]
    evidence.update(ok=True, finishedUtc=now())
    write_json(args.reports / "realtime.json", evidence)
    print("Native loops, browser interactions, saves, audio and cleanup passed.")


if __name__ == "__main__":
    main()
