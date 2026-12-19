"""Launch the independently installed component with only the restored project tools."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from browser import ROOT, browser, cli, page_for, require, server
from toolchain.build.package import sha256
from toolchain.projects.project import VERSION


def smoke():
    require(sys.flags.no_site and not (ROOT/".git").exists() and (ROOT/"Studio.json").is_file()
            and Path(os.environ["IFSCAPE_HOME"]).resolve() == ROOT, "Use tests/e2e/offline.py")
    receipt = json.loads((ROOT/"Studio.json").read_text(encoding="utf8"))
    require(receipt["version"] == VERSION and all(sha256(ROOT/key) == digest
            for key, digest in receipt["files"].items()), "Studio component differs from the delivery")
    with browser() as web, server(ROOT / "tests/fixtures/motion", ROOT, use_build=True) as running:
        page, errors = page_for(web, running)
        require(running.state()["frame"] == 0, "Expected a fresh session")
        running.op("edit", {"path": "/config/speed", "value": 265})
        page.wait_for_function("""document.querySelector('[data-path="/config/speed"]').value==='265'""")
        page.locator('[data-action="undo"]').first.click()
        page.wait_for_function("""document.querySelector('[data-path="/config/speed"]').value==='240'""")
        reply = running.op("step", {"frames": 7})
        require(reply["result"]["frame"] == 7 and not running.state()["dirty"] and not errors, errors)
        capture = running.cli("capture", "--out", ROOT/"frame.png")
        require((capture["width"], capture["height"]) == (1280, 720), "Expected a real Web player")
        result = {"version": VERSION, "browser": web.version, "cliFrame": 7, "editAndUndo": True,
                  "screenshot": sha256(ROOT/"frame.png"), "files": len(receipt["files"])}
    require(not cli("studio", "sessions")["sessions"], "Studio leaked the session")
    print(json.dumps({**result, "closed": True}))


if __name__ == "__main__":
    smoke()
