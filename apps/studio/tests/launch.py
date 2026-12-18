"""Launch the actual Windows shortcuts in the staged local playgrounds and in the Source tree."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
from time import perf_counter

from browser import ROOT, browser, cli, page_for, require, shot, write_json
from toolchain.projects.project import VERSION, Project
from toolchain.build.package import sha256
from toolchain.build.identity import identify, fingerprint
from toolchain.workspace.installation import studio_launcher


@contextmanager
def launched(entry, home, cwd):
    env = dict(os.environ, IFSCAPE_HOME=str(home), PYTHONUTF8="1")
    process = subprocess.Popen([str(entry), "--no-open", "--json", "--collaborate", "--serve-seconds", "150"],
                               env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8")
    info = None
    try:
        line = process.stdout.readline()
        require(line, "No startup response")
        info = json.loads(line)
        require(info["ok"] and info["version"] == VERSION, info.get("error"))
        yield SimpleNamespace(info=info, url=info["url"], env=env, proc=process)
    finally:
        if process.poll() is None and info and info.get("session"):
            try:
                cli("studio", "close", "--session", info["session"], env=env, wait=10)
            except Exception:
                pass
        process.wait(timeout=160)
        errors = process.stderr.read()
        require(process.returncode == 0 and not errors, errors[-500:])


def run(web, root, out, name, compare=False):
    engine = name == "Studio"
    label = ("Compare-" if compare else "") + name
    entry = studio_launcher(ROOT) if engine else root / (label + ".cmd")
    home = root/name/"demo" if compare else Path(os.environ["IFSCAPE_HOME"]).resolve()
    source = ROOT/"examples/skyway" if engine else root/name/("original" if compare else "edit")
    project = Project.load(str(source))
    before = fingerprint(identify(project))
    started = perf_counter()
    with launched(entry, home, root) as r:
        page, errors = page_for(web, r, (1600, 1000))
        require(r.info["stamp"] == before and r.info["copy"] == project.copy_id, "Wrong copy opened")
        if compare:
            page.wait_for_function("document.querySelector('#candidateLabel')?.textContent.includes('步')",
                                   timeout=240000)
            page.wait_for_timeout(500)
        state = cli("studio", "state", "--session", r.info["session"], "--copy", project.copy_id, env=r.env)
        require(state["connected"] and not state["dirty"] and not errors, errors)
        result = {"launcher": sha256(entry), "project": project.id, "stamp": before,
                  "firstViewMs": round((perf_counter()-started)*1000, 1), "frame": state["frame"]}
        if compare:
            review = state["interval"]
            pair = review["compare"]
            require(review["verified"] and review["status"] == "proposed" and pair["verified"]
                    and pair["original"] == pair["proposal"] and pair["original"]["tick"] == review["focus"],
                    "Expected the verified original and pending simulated proposal")
            result.update(pending=True, tick=review["focus"], proposal=pair["stamp"])
            shot(page, out/"launch"/(label + ".png"))
        else:
            require(state["frame"] == 0, "Expected a fresh, editable project")
        page.locator("#menu button").filter(has_text="文件").click()
        page.get_by_role("menuitem", name="关闭工作台").click()
        require(r.proc.wait(timeout=15) == 0 and not errors, errors)
        page.close()
    require(before == fingerprint(identify(project)), "Opening the editor changed the game")
    require(not cli("studio", "sessions", env=r.env)["sessions"], "Unexpected remaining session")
    print(label, project.id, "closed", flush=True)
    return {**result, "closed": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--examples", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.examples.resolve(), args.reports.resolve()
    require(os.environ.get("IFSCAPE_HOME") and (root/"README.md").is_file(), "Use a separate local test root")
    with browser() as web:
        data = {label: run(web, root, out, label) for label in ("Studio", "Skyway", "Dragon")}
        for name in ("Skyway", "Dragon"):
            data["Compare-"+name] = run(web, root, out, name, True)
        write_json(out/"launch.json", {"ok": True, "version": VERSION, "browser": web.version, "entries": data})
