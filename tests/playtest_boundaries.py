"""Extra playtest UI checks on actual development players, including a fractional DPI scale."""
from __future__ import annotations

import argparse
from copy import deepcopy
import io
from pathlib import Path
import shutil
import tempfile

from PIL import Image

import host
from host import require
from package_support import VERSION, PLATFORMS, extract, now
from playtest import CASES, picture, probe
from playtest_driver import Driver
from tools.cli.feedback import _fit
from tools.cli.project import read_object, scratch_dir, write_json


def sample(name, platform, binary, tmp):
    game = CASES[name]
    web = platform == "web"
    session = (host.browser(binary, test=False, route="?paused=1", size=(1600,840), dpr=1.5) if web else
               host.native(binary / (name+".exe")))
    result = {}
    with session as player:
        d = Driver(player, tmp)
        d.tap("F3")
        paused = probe(d,game["steps"],game["key"])
        if web:
            require(paused["performance"]["viewport"] == [2400,1260], "Fractional DPI not in effect")
        d.click(*game["point"])
        selected = d.state()
        require(selected["playtest"]["selected"] == game["entity"], "Unexpected pick")
        # Some texels inside the enclosing rectangle do not cover the foreground object.
        # Test several corners because flower petal edges meet subpixels differently on WebGL.
        points = [(424,313), (582,405), (581,314)] if name=="skyway" else [(618,150), (662,150), (618,200)]
        other = []
        for x,y in points:
            d.click(x,y)
            other.append(d.state()["playtest"]["selected"])
        d.click(*game["point"])
        require(d.state()["playtest"]["selected"] == game["entity"], "Re-selection failed")
        d.button("换边")
        d.button("收起")
        require(d.state()["playtest"]["folded"], "Card did not collapse")
        d.button("展开")
        d.button("换边")
        saved = d.save()
        doc = read_object(saved)
        require(not doc["note"] and not doc["marks"] and doc["selection"]["id"] == game["entity"],
                "Selection-only feedback lost")
        a = doc["anchor"]
        require(a["fit"] == _fit(a["viewport"],a["design"]), "Misaligned viewport")
        with Image.open(io.BytesIO(picture(doc))) as view:
            require(list(view.size) == a["viewport"], "Exported PNG size mismatch")
        bx,by,bw,bh = doc["selection"]["bounds"]
        hits = [[x,y,label] for (x,y),label in zip(points,other)
                if bx <= x <= bx+bw and by <= y <= by+bh and label != game["entity"]]
        require(hits, ("Pick used only object bounds", [bx,by,bw,bh], other))
        result.update(bounds=[bx,by,bw,bh], corners=hits, size=a["viewport"], fit=a["fit"],
                      selectionOnly=True, debugKey=any(s.get("key")=="F3" for s in doc["recording"]["steps"]))
        # Advancing through the control API while a card is open must clear old marks.
        d.tap("F8")
        d.button("画框")
        d.drag(400,230,520,380)
        require(d.state()["playtest"]["marks"]==1, "Annotation missing")
        old=d.state()
        step=player.send({"op":"step","frames":1})["final"]
        require(step["frame"]==old["frame"]+1 and not step["playtest"]["marks"] and step["paused"],
                "A stale annotation survived an external step")
        resumed=player.send({"op":"pause","value":False})["final"]
        require(not resumed["playtest"]["open"] and not resumed["paused"], "External resume left a modal open")
    require(result["debugKey"], "Gameplay debug input was not recorded")
    reopen = (host.browser(binary,test=False,route="?paused=1",size=(1280,720)) if web else
              host.native(binary / (name+".exe"),feedback=saved))
    with reopen as player:
        d = Driver(player,tmp)
        if web:
            d.open(saved)
        before=d.wait(lambda s:s["playtest"]["review"])
        d.button("从开局重玩")
        replayed=d.state()
        require(replayed["playtest"]["verified"] and replayed["state"] == doc["snapshot"]["state"] and
                replayed["generation"]==a["generation"] and replayed["playtest"]["ticks"]==a["ticks"],
                ("Original reopened feedback did not reproduce",replayed["playtest"]["status"]))
        require(before["resources"]["gpu"]["textures"]==replayed["resources"]["gpu"]["textures"]+1,
                "Original texture not returned")
        result["originalVerified"]=True
        if web:
            d.button("回看反馈")
            d.wait(lambda s:s["playtest"]["review"])
            # Reset and close before the next requestAnimationFrame. Check that
            # the review slots were released even when the renderer was reused.
            info=player.page.evaluate("""() => {
                window.ifscape.control({op:"reset"});
                for (const type of ["keydown","keyup"]) window.dispatchEvent(
                    new KeyboardEvent(type,{code:"F8",key:"F8",bubbles:true,cancelable:true}));
                return window.ifscape.inspect();
            }""")
            require(not info["playtest"]["review"] and
                    info["resources"]["gpu"]["textures"] == replayed["resources"]["gpu"]["textures"],
                    "Reset retained review textures")
            result["resetReturnedTextures"]=True
    # An edited state association must be rejected even if the simulation matches.
    bad = deepcopy(doc)
    bad["selection"]["state"] = {"wrongObject": True}
    corrupted = tmp / "mismatch.iffeedback.json"
    write_json(corrupted,bad)
    reopen = (host.browser(binary,test=False,route="?paused=1") if web else
              host.native(binary / (name+".exe"),feedback=corrupted))
    with reopen as player:
        d = Driver(player,tmp)
        if web: d.open(corrupted)
        before=d.wait(lambda s:s["playtest"]["review"])
        d.button("从开局重玩")
        after=d.state()
        require(after["playtest"]["review"] and not after["playtest"]["verified"]
                and before["state"] == after["state"], "Mismatched object appeared verified")
        result["invalidSelectionRejected"]=True
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--work",type=Path,help="Project builds from tests/playtest.py")
    group.add_argument("--dist",type=Path)
    parser.add_argument("--reports",required=True,type=Path)
    args=parser.parse_args()
    report={"version":VERSION,"startedUtc":now(),"players":{}}
    for name in CASES:
        for platform in PLATFORMS:
            key=f"{name}-dev-{platform}"
            with tempfile.TemporaryDirectory(prefix="boundary-",dir=scratch_dir()) as scratch:
                tmp=Path(scratch)
                binary=tmp/"game"
                archive=None
                if args.dist:
                    archive=extract(args.dist,key,binary)
                else:
                    shutil.copytree(args.work/name/(platform+"-dev")/"bin",binary)
                facts=sample(name,platform,binary,tmp)
                if archive:
                    facts["archive"]=archive
                report["players"][key]=facts
                print(key, facts["bounds"], facts["fit"], flush=True)
                write_json(args.reports/"boundaries.json",report)
    report.update(finishedUtc=now(), ok=True)
    write_json(args.reports/"boundaries.json", report)


if __name__=="__main__":
    main()
