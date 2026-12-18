"""Use only disposable trusted game copies and simulated feedback. The separate proposal worker gets no UI state."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from browser import browser, cli, server, require, page_for, shot, write_json, ROOT
from editing import command, change, save, press
from fixtures import arguments, copy_game
from interval import mark, rewind_gui, route, select_range
from toolchain.build.identity import identify, fingerprint
from toolchain.projects.project import read_object, VERSION


def author(page, r, flat, out):
    if flat:
        page.locator('[data-node="wind2"]').click()
        change(page, "/entities/wind2/position", 758)
    else:
        change(page, "/config/ringCm", 1705)
    human = save(page, r)["lastSave"]
    require(len(human["changes"]) == 1, human)
    shot(page, out/"human.png")
    command(page, r, "drive", {"steps":route(flat)})
    command(page, r, "view", {"mode":"game"})
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    page.wait_for_timeout(300)
    start, focus, end = (55,71,115) if flat else (395,441,475)
    select_range(page,start,end,focus)
    rewind_gui(page,r,focus)
    mark(page, "arrow", [190,250] if flat else [905,275], [341,365] if flat else [714,365])
    mark(page, "rect", [215,282] if flat else [610,306], [430,432] if flat else [822,410])
    chosen = "wind1" if flat else "eyes"
    page.locator("select[data-candidate]").select_option(chosen)
    press(page,"review:event")
    page.locator("#eventName").fill("首环入口" if flat else "眼缝停顿")
    page.locator("#eventName").press("Enter")
    note = ("只把首个风环的第一阵顺风缩短到 18 步，让首封信变成普通投递。保留我挪过的第二环和其他顺风。" if flat else
            "只让眼缝多停 5 步，完全睁开的时刻别变。保留我调的敲钟距离、原来的镜头和声音，后面眨眼和再次靠近也别动。")
    page.locator("#note").fill("模拟意见　"+note)
    page.wait_for_timeout(300)
    shot(page, out/"intent.png")
    press(page,"review:save")
    page.wait_for_selector(".receipt",timeout=30000)
    identifier = page.locator(".receipt button").inner_text()
    require(identifier.startswith("fb-"),"No feedback identifier")
    return identifier, human["after"]


def prepare(args, web, name):
    root = (args.work/name).resolve()
    out = (args.reports/name).resolve()
    game = copy_game(getattr(args,name), root/"original")
    home = root/"local"
    home.mkdir()
    result = {"project": game.id, "version": VERSION, "browser": web.version, "simulated":True}
    with server(game.path, home) as r:
        result["coldBuildAndServerMs"] = r.info["startupMs"]
        result["freshBuildDirectory"] = True
        page, errors = page_for(web,r,(1920,1080))
        try:
            identifier, stamp = author(page, r, name=="skyway", out)
            result.update(id=identifier, stamp=stamp)
            require(stamp==fingerprint(identify(game)),"Saved version mismatch")
        except Exception:
            print(errors, page.locator("body").inner_text()[-560:], flush=True)
            shot(page, out/"failed.png")
            raise
        require(not errors, errors)
        page.close()
    write_json(out/"author.json", result)
    print(name, "saved", identifier, flush=True)
    return result


def worker(args, name):
    root = (args.work/name).resolve()
    out = (args.reports/name).resolve()
    data = read_object(out/"author.json")
    home = root/"local"
    env = {**os.environ, "IFSCAPE_HOME": str(home), "PYTHONUTF8":"1"}
    cmd = [sys.executable, "-B", str(Path(__file__).with_name("proposal.py")), str(root/"original"),
           data["stamp"], data["id"], "--dest", str(root/"proposal"), "--reports", str(out)]
    if args.reuse:
        cmd.append("--reuse")
    subprocess.run(cmd, cwd=ROOT, env=env, timeout=2400, check=True)
    for side in ("original", "proposal"):
        t = perf_counter()
        cli("build", root/side, "--dev", "-p", "web", "-j", 10, env=env)
        print(name,side,"Web host", round(perf_counter()-t, 3), flush=True)


if __name__=="__main__":
    p=arguments(__doc__)
    p.add_argument("--game",choices=["skyway","ash"])
    p.add_argument("--author-only",action="store_true")
    args=p.parse_args()
    for name in ([args.game] if args.game else ["skyway","ash"]):
        if not args.reuse:
            with browser() as web:
                prepare(args,web,name)
        if not args.author_only:
            worker(args,name)
