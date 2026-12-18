"""Reproduce Skyway's gain-only proposal through F8, both CLI players and Studio."""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import time

from browser import ROOT, browser, cli, page_for, require, server, shot, write_json
from editing import change, command, press, save
from fixtures import copy_game
from interval import frames, key, wait_tick
from toolchain.inspection.feedback import SUFFIX
from toolchain.build.package import sha256
from toolchain.projects.project import VERSION, read_object


ROUTE = [frames(3), key("RIGHT", True), frames(57), key("RIGHT", False), frames(32)]
GUST = "assets/audio/gust.wav"
GOLD = "assets/audio/gold.wav"
SCRIPT = "assets/scripts/main.lua"


def check_range(iv):
    bounds = (iv["start"], iv["focus"], iv["end"])
    require(bounds == (26, 29, 49), ("Feedback range changed", bounds))
    require([m["tick"] for m in iv["markers"]] == [29], "Focus mark lost")


def edit_during_freeze(page):
    # Delay the local layout acknowledgement until someone has started
    # typing. A provisional layout must never remove this active input.
    held = []
    def hold_layout(route):
        if route.request.post_data_json.get("op") == "layout" and not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/ui", hold_layout)
    try:
        with page.expect_request("**/ui"):
            page.keyboard.press("F8")
        page.wait_for_selector("#note")
        start = page.locator('[data-range="start"]')
        start.click()
        start.press("Control+a")
        page.keyboard.type("26")
        require(held and start.input_value() == "26", "Expected pending layout while typing")
    finally:
        if held:
            held[0].continue_()
        page.unroute("**/ui", hold_layout)
    layout = held[0].request.response().json()
    page.wait_for_function("n=>Number(document.querySelector('.revision').textContent.slice(1))>=n",
                           arg=layout["revision"])
    require(start.evaluate("el=>el===el.ownerDocument.activeElement && el.value==='26'"),
            ("Lost range edit while showing feedback", layout["layout"]["tabs"]))
    end = page.locator('[data-range="end"]')
    end.click()
    require(end.evaluate("el=>el===el.ownerDocument.activeElement"), "Lost next field on start change")
    end.fill("49")
    end.press("Enter")
    focus = page.locator('[data-range="focus"]')
    focus.fill("29")
    focus.press("Enter")
    require(start.input_value() == "26", "Lost start after editing the end")


def record(original, home, jobs):
    copy_game(ROOT / "examples/skyway", original)
    with browser() as web, server(original, home, jobs=jobs) as running:
        page, errors = page_for(web, running)
        change(page, "/config/speed", 271)
        page.locator('[data-node="wind2"]').click()
        change(page, "/entities/wind2/position", 783)
        save(page, running)
        state = command(page, running, "drive", {"steps": ROUTE})
        require(state["ticks"] == 92, state["ticks"])
        command(page, running, "view", {"mode": "game"})
        edit_during_freeze(page)
        command(page, running, "mark", {"origin": "game", "kind": "point", "from": [344, 360], "tick": 29})
        page.locator("#note").fill("模拟意见　把第一环穿环声调轻，保持其他声音、飞行和投递不变。")
        press(page, "review:save")
        page.wait_for_selector(".receipt", timeout=30000)
        ref = page.locator(".receipt button").inner_text()
        require(ref.startswith("fb-") and not errors, (ref, errors))
        page.close()
    packet = read_object(home / "userdata/feedback" / (ref + SUFFIX))
    require(packet["recording"]["steps"] == ROUTE, packet["recording"])
    check_range(packet["interval"])
    edits = {e["path"]: e["value"] for e in packet["interval"]["edits"]}
    require(edits == {"/config/speed": 271, "/entities/wind2/position": [783, 200, 0]}, edits)
    return ref


def propose(original, proposal, ref, env, jobs):
    copy_game(original, proposal)
    script = proposal / SCRIPT
    raw = script.read_bytes()
    call = b'ctx.play("assets/audio/gust.wav", 0.6)'
    require(raw.count(call) == 1, "Expected one gust call in Skyway")
    script.write_bytes(raw.replace(call, b'ctx.play("assets/audio/gust.wav", id == "wind1" and 0.35 or 0.6)'))
    result = cli("feedback", "propose", ref, "--project", proposal, "--note", "仅调低第一环的穿环声。",
                 "-j", jobs, env=env)
    require(result["status"] == "proposed", result)


def compare(original, proposal, ref, env, jobs, out, platform):
    report = cli("feedback", "compare", ref, "--project", original, "--proposal", proposal, "-p", platform,
                 "--at", 35, "--at", 58, "--select", "/state/gold", "--select", "/state/entities/wind1/uses",
                 "--select", "/entities/wind2/position/0", "--select", "/config/speed", "-j", jobs, env=env)
    write_json(out / f"{platform}.json", report)
    require(report["originalVerified"] and report["proposalVerified"] and report["recordedTicks"] == 92,
            report["verified"])
    require(report["files"] == [{"kind": "scripts", "path": SCRIPT, "change": "changed"}], report["files"])
    window = report["window"]
    require((window["start"], window["end"], window["samples"], window["changedTicks"]) == (26, 49, 24, 0)
            and window["sameAtEnd"] and report["last"]["ok"], window)
    moments = {m["tick"]: m["selected"] for m in report["moments"] if m["comparison"]["ok"]}
    require(moments[29]["/config/speed"] == [271, 271] and moments[29]["/entities/wind2/position/0"] == [783, 783]
            and moments[35]["/state/entities/wind1/uses"] == [1, 1] and moments[58]["/state/gold"] == [1, 1], moments)
    audio = report["audio"]
    a, b = audio["original"], audio["proposal"]
    require(not audio["partialEvents"] and audio["counts"] == [3, 3] and a[0] == b[0] and a[2] == b[2]
            and (a[2]["tick"], a[2]["file"]) == (58, GOLD), audio)
    require((a[1]["kind"], a[1]["tick"], a[1]["file"]) == ("play", 35, GUST)
            and b[1] == {**a[1], "gain": b[1]["gain"]} and math.isclose(a[1]["gain"], .60, abs_tol=1e-6)
            and math.isclose(b[1]["gain"], .35, abs_tol=1e-6), audio)
    row = {"change": "modified", "fields": ["gain"], "original": a[1], "proposal": b[1]}
    require(audio["changes"] == {"total": 1, "within": 1, "truncated": False, "rows": [row]}, audio)
    return audio["changes"]


def located(page, running):
    wait_tick(page, 35)
    iv = running.state()["interval"]
    comp = iv["compare"]
    check_range(iv)
    require(not iv["playing"] and comp["alignment"] is None and comp["delta"] == 0
            and comp["original"]["tick"] == comp["proposal"]["tick"] == 35, comp)


def listen(page, running, choice, side):
    press(page, "compare:details")
    press(page, "compare:listen" + choice + ":0")
    wait_tick(page, 23)
    deadline = time.monotonic() + 16
    heard = None
    while time.monotonic() < deadline:
        iv = running.state()["interval"]
        check_range(iv)
        sound = iv["compare"]["sound"]
        if iv["playing"]:
            require(sound["side"] == sound["playing"] == side, sound)
            if 35 <= iv["tick"] < 58 and sound["peak"] > 0:
                require(sound["state"] == "running" and any(v["file"] == GUST and v["tick"] == 35
                                                          for v in sound["voices"]), sound)
                heard = {"tick": iv["tick"], "signal": sound}
        elif iv["tick"] == 65:
            require(heard and sound["playing"] is None and not sound["voices"], (heard, sound))
            return {"start": 23, "sample": heard, "stop": iv["tick"], "stopped": sound}
        page.wait_for_timeout(75)
    raise AssertionError(("Preview did not stop on its own", side, iv["tick"], sound))


def review(original, proposal, ref, home, expected, out):
    with browser() as web, server(original, home, feedback=ref, proposal=proposal, use_build=True) as running:
        page, errors = page_for(web, running)
        page.wait_for_selector(".comparing #candidate", timeout=35000)
        page.wait_for_function("document.querySelector('#candidateLabel').textContent.includes('步')")
        iv = running.state()["interval"]
        check_range(iv)
        comp = iv["compare"]
        require(iv["verified"] and comp["verified"] and iv["tick"] == 29 and iv["status"] == "proposed", comp)
        info = comp["measurement"]
        require(not info["audioSame"] and info["audioChanges"] == expected and info["sameAtEnd"]
                and not info["ranges"] and not info["paths"], info)
        for cues in (info["originalCues"], info["proposalCues"]):
            require([(cue["tick"], cue["file"]) for cue in cues] == [(35, GUST), (58, GOLD)], cues)
        alignment = {"original": 29, "proposal": 34}
        require(command(page, running, "compare.align", alignment)["result"]["delta"] == 5, "Alignment missing")
        press(page, "compare:details")
        row = page.locator("#modal .cue-row")
        row.first.wait_for()
        require(row.count() == 1, "Expected one changed sound")
        text = row.inner_text()
        require(all(value in text for value in ("第 35 步", GUST, "增益 0.6 → 0.35")) and GOLD not in text, text)
        shot(page, out / "details.png")
        press(page, "compare:cue:0")
        located(page, running)
        command(page, running, "compare.align", alignment)
        rail = page.locator("#rail")
        x = 12 + (rail.bounding_box()["width"] - 24) * 35 / iv["limit"]
        rail.hover(position={"x": x, "y": 75})
        require(GUST in rail.get_attribute("title"), "No change marker on timeline")
        rail.click(position={"x": x, "y": 75})
        located(page, running)
        shot(page, out / "located.png")
        press(page, "compare:focus")
        wait_tick(page, 29)
        page.locator("#rate").select_option("0.125")
        previews = {side: listen(page, running, key, side) for key, side in (("A", "original"), ("B", "proposal"))}
        require(not errors, errors)
        write_json(out / "studio.json", {"version": VERSION, "browser": web.version, "id": ref, "text": text,
                    "measurement": info, "verified": True, "located": 35, "rail": 35, "previews": previews,
                    "range": [iv["start"], iv["end"]], "focus": iv["focus"]})
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New isolated scratch directory")
    parser.add_argument("--reports", type=Path, required=True, help="New evidence directory")
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    work, out = args.work.resolve(), args.reports.resolve()
    require(not work.exists() and not out.exists() and not work.is_relative_to(out)
            and not out.is_relative_to(work), "Choose separate new work and report directories")
    original, proposal, home = work / "original", work / "proposal", work / "home"
    home.mkdir(parents=True)
    out.mkdir(parents=True)
    env = {**os.environ, "IFSCAPE_HOME": str(home)}
    ref = record(original, home, args.jobs)
    propose(original, proposal, ref, env, args.jobs)
    store = home / "userdata/feedback"
    packets = {p: sha256(p) for p in store.glob("*" + SUFFIX)}
    require(len(packets) == 2, "Expected original and proposal only")
    results = [compare(original, proposal, ref, env, args.jobs, out, p) for p in ("windows", "web")]
    require(results[0] == results[1], results)
    for project in (original, proposal):
        cli("build", project, "--dev", "-p", "web", "-j", args.jobs, env=env)
    review(original, proposal, ref, home, results[0], out)
    require({p: sha256(p) for p in store.glob("*" + SUFFIX)} == packets, "Review modified feedback")
    print("Skyway gain change verified at tick 35 on both CLI players and in Studio")


if __name__ == "__main__":
    main()
