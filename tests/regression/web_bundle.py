"""Exercise streamed Web startup, bounded browser checks and transactional refresh."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, browser_path, released, require, serve
from toolchain.build.build import stage
from toolchain.projects.project import Project, build, write_json

AUDIT = """(() => {
    const tally=window.tally={copies:0,count:0,active:0,max:0,bytes:0,peak:0,steps:[]};
    const response=Response.prototype.arrayBuffer;
    Response.prototype.arrayBuffer=function(...args) {
      if(this.url.endsWith('/game.data')) ++tally.copies;
      return response.apply(this,args);
    };
    const digest=crypto.subtle.digest.bind(crypto.subtle);
    crypto.subtle.digest=async (method,data)=>{
      ++tally.count;
      tally.max=Math.max(tally.max,++tally.active);
      tally.bytes+=data.byteLength;
      tally.peak=Math.max(tally.peak,tally.bytes);
      try { return await digest(method,data); }
      finally { --tally.active; tally.bytes-=data.byteLength; }
    };
    const progress=Object.getOwnPropertyDescriptor(HTMLProgressElement.prototype,'value');
    Object.defineProperty(HTMLProgressElement.prototype,'value',{...progress,
      set(value){tally.steps.push(value);progress.set.call(this,value)}
    });
})()"""
INSPECT = """() => {
    const entries=Module.FS.readdir('/data/assets').filter(x=>x.endsWith('.bin'));
    const files=entries.map(name=>Module.FS.lookupPath('/data/assets/'+name).node);
    return {...tally,entries:files.length,game:window.ifscape.inspect().generation,
            independent:files.every(f=>f.contents.buffer.byteLength===f.usedBytes)};
}"""


def archive(entries, body=b""):
    index = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode()
    return b"IFSRES1\n" + struct.pack("<I", len(index)) + index + body


def exercise(game, binary, reports):
    from playwright.sync_api import sync_playwright

    with serve(binary) as url, sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser_path(), headless=True)
        errors = []
        try:
            page = app.new_page(viewport={"width": 800, "height": 450})
            page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
            page.add_init_script(AUDIT)
            page.goto(url + "?paused=1", wait_until="domcontentloaded")
            ready = page.wait_for_function("window.ifscapeError || !!window.ifscape").json_value()
            require(ready is True, ready)
            audit = page.evaluate(INSPECT)
            require(audit["entries"] == 21 and audit["independent"] and audit["copies"] == 0, audit)
            require(audit["count"] > 21 and 0 < audit["max"] <= 8 and audit["peak"] <= 17 * 1024 * 1024, audit)
            require(audit["steps"][-1] == 100 and len(set(audit["steps"])) >= 3, audit)
            write_json(reports / "startup.json", audit)
            print("Stream metrics", {k: v for k, v in audit.items() if k != "steps"}, flush=True)
            manifest = (game.path / "game.json").read_bytes()
            row = ["game.json", len(manifest), hashlib.sha256(manifest).hexdigest()]
            cases = {
                "bad header": b"wrong magic!",
                "large index": b"IFSRES1\n" + struct.pack("<I", 640000000),
                "duplicate": archive([row, row], manifest * 2),
                "bad path": archive([row, ["assets/../file", 0, row[2]]], manifest),
                "truncated": archive([row], manifest[:-1]),
                "extra": archive([row], manifest + b"x"),
                "bad hash": archive([row], b"x" * len(manifest)),
            }
            for name, payload in cases.items():
                page.route("**/game.data", lambda route: route.fulfill(status=200, body=payload), times=1)
                result = page.evaluate("ifscape.refresh().then(()=>false,e=>String(e))")
                require(result and "error" in result.lower(), (name, result))
                require(page.evaluate(INSPECT)["game"] == audit["game"], name)
            # A valid transport can still contain an invalid game. A rejected
            # reload must keep the old contents (and screenshot preference).
            scene = game.path / "scenes/main.json"
            original = scene.read_bytes()
            scene.write_text('{"name":"broken","entities":[{"id":"x"},{"id":"x"}]}', encoding="utf-8")
            stage(game, binary.parent, "web", dev=True)
            failed = page.evaluate("ifscape.refresh()")
            require(not failed["ok"] and page.evaluate(INSPECT)["game"] == audit["game"], failed.get("errors"))
            saved = page.evaluate("Module.FS.readFile('/data/scenes/main.json',{encoding:'utf8'})")
            require(saved.encode() == original, "Changed files survived rollback")
            scene.write_bytes(original)
            stage(game, binary.parent, "web", dev=True)
            last = page.evaluate("""async () => {
              const old=ifscape.refresh().then(()=>false,e=>String(e));
              const current=await ifscape.refresh();
              return {old:await old,ok:current.ok};
            }""")
            require(last["old"] and last["ok"] and page.evaluate(INSPECT)["game"] > audit["game"], last)
            released(page.evaluate("ifscape.stop()"))
            require(not errors, errors)
            print("Malformed streams, rollback and supersession passed", flush=True)
        finally:
            app.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    folder = args.work.absolute()
    shutil.copytree(ROOT / "templates/2d", folder / "game")
    game = Project.load(str(folder / "game"))
    for i in range(20):
        (game.path / f"assets/小块 {i}.bin").write_bytes(bytes([i]) * (256 * 1024 + i))
    (game.path / "assets/large.bin").write_bytes(bytes(17 * 1024 * 1024))
    binary = build(game, "web", folder / "web", clean=False, no_build=False, quiet=True, dev=True, jobs=args.jobs)
    exercise(game, binary, args.reports.absolute())


if __name__ == "__main__":
    main()
