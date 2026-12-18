"""Exercise the same GPU probe in a Windows process and in installed Chromium."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain.paths import TOOLS
from toolchain.build.toolchain import ROOT
from toolchain.sessions.web import serve,browser_path
from toolchain.workspace.locations import location

sys.path.insert(0,str(TOOLS / "python"))
from playwright.sync_api import sync_playwright


def run():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports",type=Path,default=location("reports")/"local/platform")
    args=parser.parse_args()
    probe = location("build")/"probe"
    native = json.loads(subprocess.check_output([str(probe/"windows/probe.exe")]))
    with serve(probe/"web") as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(),headless=True)
        try:
            page = browser.new_page()
            errors = []
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(url)
            web = page.wait_for_function("window.probeResult").json_value()
            web["browser"] = browser.version
            web["errors"] = errors
        finally:
            browser.close()
    if errors or not native["ok"] or not web["ok"] or native["x"]!=web["x"] or any(
        abs(a-b)>1 for a,b in zip(native["rgba"],web["rgba"])
    ):
        raise SystemExit(f"Platform mismatch {native} vs {web}")
    args.reports.mkdir(parents=True,exist_ok=True)
    for label,result in [("windows",native),("web",web)]:
        (args.reports/f"{label}.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps({"windows":native,"web":web}))


if __name__=="__main__":
    run()
