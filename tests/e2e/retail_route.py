"""Exercise a trusted standalone ZIP with keyboard input and an isolated save.

Use tests/support/isolated_desktop.py on Windows. This test never requests a desktop
image. It samples the Web player only through its own headless browser page.
"""
import argparse
import json
from pathlib import Path
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from tests.support import isolated_desktop
from tests.e2e import retail
from tests.support.package_support import extract
from tests.support.playtest_driver import _KEYS
from toolchain.build.identity import fingerprint, identify
from toolchain.workspace.locations import protect_generated
from toolchain.build.package import sha256
from toolchain.projects.project import Project, VERSION, read_object, scratch_dir, write_json
from toolchain.inspection.replay import lookup, pointer, validate_replay


def watch_gesture(page):
    """DOM listeners only. No references to the game module or its state."""
    return page.evaluate_handle("""()=>{
        const result={};
        addEventListener('keydown',e=>{
            const start=performance.now();
            result.key=e.code;
            result.dispatchMs=start-e.timeStamp;
            requestAnimationFrame(()=>result.nextCallbackMs=performance.now()-start);
            result.start=start;
        },{once:true,capture:true});
        addEventListener('keydown',()=>{
            result.handlerMs=performance.now()-result.start;
            delete result.start;
        },{once:true});
        return result;
    }""")


def keyboard_prefix(script, ticks):
    """Retain wall-clock holds and stop before the next input. No simulated state edits."""
    steps, held = [], {}
    left = ticks
    for step in script["steps"]:
        if not left:
            break
        op = step["op"]
        if op in ("advance", "step"):
            count = min(left, step["frames"])
            steps.append({"op":"advance", "frames":count})
            left -= count
        elif op in ("tap", "key"):
            require(step["key"] in _KEYS, "Unsupported key in player route")
            if op == "tap":
                require(left>=2, "Do not end inside a tap")
                left -= 2
            held[step["key"]] = step.get("down", False)
            steps.append(step)
        else:
            require(op in ("assert","snapshot","capture"), f"Need a continuous keyboard route, got {op}")
    require(left==0 and ticks>0, "Expected a tick within the input route")
    steps.extend({"op":"key","key":key,"down":False} for key,down in held.items() if down)
    return steps


def expect(items):
    result = {}
    for item in items:
        field,sep,value = item.partition("=")
        require(sep and pointer(field) and field not in result, "Expected distinct /slot/field=JSON")
        result[field] = json.loads(value)
    return result


def confirm_save(values, expected):
    for key, value in expected.items():
        actual = lookup(values, key)
        require(type(actual) is type(value) and actual == value, f"Expected {key}={value}, got {actual}")


def run(args, project, record):
    platform = args.platform
    if platform=="windows":
        api = isolated_desktop.Windows()
        name = api.name(api.current(api.thread()))
        require(name.startswith("IfscapeQA-"), "Run via tests/support/isolated_desktop.py")
        isolated_desktop.probe(api,name)
    script = project.script(args.script)
    source = read_object(script)
    validate_replay(project,source,str(script))
    for field in ("scene","seed"):
        require(field not in source or source[field]==project.game.get(field), f"Non-default {field}")
    route = keyboard_prefix(source,args.until)
    expected = expect(args.expect)
    resumed = expect(args.resume_expect)
    require(not resumed or args.resume_key, "Use --resume-key with --resume-expect")
    stem = f"{project.id}-{platform}"
    manifest = read_object(args.dist / (stem+".manifest.json"))
    require((manifest["project"],manifest["profile"],manifest["platform"],manifest["version"])==
            (project.id,"release",platform,VERSION), "Wrong player identity or profile")
    require(manifest["identity"]==fingerprint(identify(project)), "Use matching engine and project sources")
    record.update(identity=manifest["identity"], script=script.name, scriptSha256=sha256(script),
                  until=args.until, expected=expected, imageSource="browser-page" if platform=="web" else None)
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="retail-route-") as scratch:
        tree = Path(scratch)
        folder = tree/stem
        record["archive"] = extract(args.dist,stem,folder)
        record["boundary"] = retail.check_bytes(folder,project,platform)
        context = retail.desktop if platform=="windows" else retail.browser
        with context(project,folder,tree,record) as player:
            require(not player.read(),"Expected fresh storage")
            if platform=="web":
                retail.capture(player,args.reports,"opening")
                first_key = watch_gesture(player.page)
            record["events"] = retail.play(player,route)
            player.wait(.3)
            if platform=="web":
                record["firstKey"] = first_key.json_value()
                first_key.dispose()
                retail.capture(player,args.reports,"checkpoint")
            first = player.read()
            record["saveKeys"] = sorted(first)
            confirm_save(first, expected)
            player.close()
            player.start()
            require(first==player.read(),"Freshly saved progress changed on reopen")
            record["persisted"] = True
            if platform=="web":
                retail.capture(player,args.reports,"reopened")
            if args.resume_key:
                retail.tap(player,args.resume_key)
                player.wait(.4)
                if platform=="web":
                    retail.capture(player,args.reports,"after-key")
                record["resumeKey"] = args.resume_key
                if resumed:
                    confirm_save(player.read(), resumed)
                    record["resumed"] = resumed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("-p","--platform",choices=("windows","web"),required=True)
    parser.add_argument("--dist",type=Path,required=True)
    parser.add_argument("--reports",type=Path,required=True,help="new evidence directory")
    parser.add_argument("--script",required=True)
    parser.add_argument("--until",type=int,required=True,help="duration in sixtieths of a second")
    parser.add_argument("--expect",action="append",required=True,metavar="/SLOT/FIELD=JSON")
    parser.add_argument("--resume-key",choices=_KEYS)
    parser.add_argument("--resume-expect", action="append", default=[], metavar="/SLOT/FIELD=JSON")
    args=parser.parse_args()
    project = Project.load(args.project)
    protect_generated(args.reports)
    args.reports.mkdir(parents=True,exist_ok=False)
    record={"ok":False,"version":VERSION,"project":project.id,"platform":args.platform}
    try:
        run(args,project,record)
        record["ok"]=True
    except Exception as exc:
        record["error"]=str(exc)
        raise
    finally:
        write_json(args.reports/"player.json",record)
    print(f"{project.id} {args.platform} ordinary ZIP, keyboard route, save and reopen verified")


if __name__=="__main__":
    main()
