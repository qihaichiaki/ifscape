"""Select a Lua-drawn player in an empty scene, save a note and replay on both platforms."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from browser import ROOT, browser, cli, server, require, page_for, shot, write_json
from editing import command, inspect
from interval import frames, mark
from toolchain.projects.project import read_object, scratch_dir


def capture(web, home, project, build, out, reuse, jobs):
    with server(project, home, build_dir=build, use_build=reuse, jobs=jobs) as r:
        page, errors = page_for(web, r, (1600, 1020), 1.25)
        try:
            command(page, r, "drive", {"steps":[frames(2)]})
            command(page, r, "view", {"mode":"game"})
            state = inspect(r)["runtime"]
            require(not state["entities"] and state["regions"]["hero"]["bounds"] == [24,48,8,12], state)
            require(page.locator("#game .surface").evaluate("el=>getComputedStyle(el).imageRendering")=="pixelated",
                    "Studio smoothed the pixel-art player")
            page.keyboard.press("F8")
            page.wait_for_selector("#note")
            page.wait_for_timeout(360)
            # interval.mark accepts coordinates on a 1280 x 720 reference surface.
            mark(page, "point", (28*4,54*4))
            command(page, r, "mark", {"origin":"game","kind":"arrow","from":[154,33],"to":[188,60]})
            command(page, r, "mark", {"origin":"game","kind":"rect","from":[208,80],"to":[144,48]})
            page.locator("select[data-candidate]").select_option("green")
            page.wait_for_timeout(320)
            command(page, r, "view", {"mode":"split"})
            command(page, r, "mark", {"origin":"scene","kind":"point","from":[28,54]})
            shot(page, out / "marked.png")
            saved = command(page, r, "feedback.save", {"note":"核实脚本角色及重叠的前景色块。"})
            file = Path(saved["result"]["file"])
            packet = read_object(file)
            markers = packet["interval"]["markers"]
            hero, arrow, area, scene = markers
            require(hero["hit"]["id"] == "hero" and hero["hit"]["region"]["layer"] == 5, hero)
            require(arrow["hit"]["id"] == "green" and arrow["hit"]["surface"] is None, arrow)
            require(area["candidates"] == [] and area["choice"] == "green" and
                    [(v["id"],v["area"]) for v in area["regions"]] == [("strip",2048),("green",1024)], area)
            require(not scene["hit"], scene)
            selected = packet["selection"]
            require(selected["kind"] == "region" and selected["entity"] is None and
                    selected["state"] == state["state"]["entities"]["hero"], selected)
            command(page, r, "feedback.open", {"ref":packet["id"]})
            require(inspect(r)["interval"]["verified"], "Reopen failed")
            require(not errors, errors)
            return file, packet
        except Exception:
            print(errors, page.locator("body").inner_text()[-720:], flush=True)
            shot(page, out / "failed.png")
            raise
        finally:
            page.close()


def run(args):
    project = ROOT / "tests/fixtures/platform2d"
    out = args.reports
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="regions-", dir=scratch_dir()) as profile:
        with browser() as web:
            file, packet = capture(web, Path(profile), project, args.work / "web-dev", out,
                                   args.reuse, args.jobs)
        result = {"selection":packet["selection"], "markers":packet["interval"]["markers"], "checks":{}}
        for platform in ("windows","web"):
            verified = cli("feedback", "replay", packet["id"], "--store", file.parent, "--project", project,
                           "-p", platform, "--build-dir", args.work / platform,
                           *(["--no-build"] if args.reuse else ["-j",args.jobs]),
                           "--tick", 2, "--select", "/regions/hero", "--select", "/state/entities/hero")
            actual = verified["sample"]["selected"]
            require(verified["originalVerified"] and actual["/regions/hero"]["bounds"] == [24,48,8,12] and
                    actual["/state/entities/hero"] == packet["selection"]["state"], actual)
            result["checks"][platform] = verified["interval"]["checks"]
    write_json(out / "regions.json", result)
    print("Studio and both feedback replays verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="isolated build parent")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--reuse", action="store_true")
    run(parser.parse_args())
