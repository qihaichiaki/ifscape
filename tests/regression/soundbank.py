"""Exercise authoring diagnostics, deterministic sound cues, layer transitions and reload rollback."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.regression.data_reload import patch
from tests.support.host import browser, native, released, require
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute


FILE = "assets/hall.sound.json"
BANK = {
    "version": 1,
    "events": {
        "step": {"files": ["assets/stone1.wav", "assets/stone2.wav", "assets/stone3.wav"],
                 "surfaces": {"grate": {"files": ["assets/grate1.wav", "assets/grate2.wav"],
                                        "mode": "sequence", "send": .25}},
                 "gain": [.25, .45], "rate": [.94, 1.06], "cooldown": 2},
        "guide": {"files": "assets/glass.wav", "gain": .5, "range": 10, "panScale": .5,
                  "bus": "dialogue", "send": .25},
    },
    "scenes": {
        "hall": {"fade": 0, "layers": {
            "score": {"file": "assets/air.ogg", "slot": 2, "gain": [.25, .125]},
            "beat": {"file": "assets/drums.wav", "slot": 4, "gain": [0, .25]},
        }},
        "tower": {"fade": .05, "layers": {
            "score": {"file": "assets/air.ogg", "slot": 2, "gain": .25, "restart": True},
        }},
    },
}

GAME = """return {
    start=function(c)
        c.soundBank('assets/hall.sound.json')
        c.state.bank=c.soundInfo()
    end,
    update=function(c)
        if c.pressed('P') then c.prepareSoundScene('hall') end
        if c.pressed('H') then c.soundScene('hall') end
        if c.pressed('T') then
            assert(c.cue('step',{floor='bridge',emitter='hero'}))
            assert(not c.cue('step',{floor='bridge',emitter='hero'}))
        end
        if c.pressed('S') then assert(c.cue('step',{surface='stone'})) end
        if c.pressed('G') then
            assert(not c.cue('guide',{position={x=13,y=0,z=0}}))
            assert(not c.cue('guide',{gain=0}))
            assert(c.cue('guide',{position={5,0,0},occlusion=.5}))
        end
        if c.pressed('C') then c.soundScene('hall',1,.2) end
        if c.pressed('D') then c.soundLayer('beat',.125,.1) end
        if c.pressed('R') then c.soundScene('tower') end
        if c.pressed('Q') then c.stopSoundScene(0) end
        c.state.bank=c.soundInfo()
    end
}
"""


def fixture(folder):
    assets = folder / "assets"
    (assets / "scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id": "bank_test", "title": "Bank test", "width": 320,
                                     "height": 180, "scene": "scenes/main.json", "seed": 345,
                                     "script": "assets/scripts/main.lua", "preload": [FILE]})
    write_json(folder / "scenes/main.json", {"name": "hall", "camera3d": {"eye": [0, 0, 0], "target": [0, 0, -1]},
                                            "entities": [{"id": "bridge", "properties": {"surface": "grate"}}]})
    shutil.copyfile(ROOT / "tests/fixtures/media/pair.ogg", assets / "air.ogg")
    for name in ["stone1", "stone2", "stone3", "grate1", "grate2", "glass", "drums", "spare"]:
        with wave.open(str(assets / (name + ".wav")), "wb") as stream:
            stream.setparams((1, 2, 22050 if name == "glass" else 16000, 0, "NONE", "NONE"))
            stream.writeframes(struct.pack("<h", 8192) * (8 * 16000 if name == "drums" else 1200))
    (assets / "scripts/main.lua").write_text(GAME, encoding="utf8")
    write_json(folder / FILE, BANK)
    project = Project.load(str(folder))
    result = validate(project)
    require(result["ok"], result["issues"])
    summary = result["soundBanks"][0]
    meta = summary["media"]
    require(len(meta) == 8 and meta["assets/air.ogg"]["paged"] and
            meta["assets/glass.wav"]["webBufferBytes"] == 2613*8 and
            meta["assets/drums.wav"]["webBufferBytes"] == 16000*8*8 and
            summary["scenes"]["hall"]["prepareBytes"] == 16000*8*8 + meta["assets/air.ogg"]["webBufferBytes"] and
            summary["events"]["step"]["surfaces"] == {"grate": 2}, summary)
    try:
        for raw, expected in malformed():
            (folder / FILE).write_bytes(raw)
            report = validate(project)
            require(not report["ok"] and expected in str(report["issues"]), (expected, report["issues"]))
    finally:
        write_json(folder / FILE, BANK)
    return project


def malformed():
    yield b'{"version":1,"version":1}', "duplicate"
    for file in ("assets/../game.wav", "assets//a.wav", "assets/.hidden/a.wav", "assets/__pycache__/a.wav",
                 "assets/miss.wav", "assets/stone1.wav:stream.wav", "assets/stone1.wav/.", "C:/outside.wav",
                 "assets/stone2.wav", "assets/air.png"):
        bad = deepcopy(BANK)
        bad["events"]["step"]["files"][0] = file
        yield json.dumps(bad).encode(), "/events/step/files/0" if file != "assets/stone2.wav" else "/events/step/files/1"
    for field, invalid in [("mode", "loop"), ("rate", [1, .5]), ("cooldown", True), ("gian", .25)]:
        bad = deepcopy(BANK)
        bad["events"]["step"][field] = invalid
        yield json.dumps(bad).encode(), "/events/step/" + field
    bad = deepcopy(BANK)
    bad["scenes"]["hall"]["layers"]["score"]["slot"] = 4
    yield json.dumps(bad).encode(), "/scenes/hall/layers/score/slot"


def test_player(project, platform, binary, folder):
    steps = [{"op": "tap", "key": key} for key in "PHTTSGSSSSSCDRQ"]
    record = {"steps": steps, "trackAudio": True}
    if platform == "windows":
        record["mixAudio"] = True
    report = execute(project, platform, binary, record, folder / "trace", render=False, timeout=60)
    require(report["ok"], report.get("errors"))
    released(report["released"])
    if platform == "windows":
        require(not report["audioMix"]["clippedSamples"] and min(report["audioMix"]["channelPeaks"]) > .05,
                report["audioMix"])
    events = report["audioEvents"]
    require(events[0]["kind"] == "reset" and "soundBank" not in events[0] and
            all(e.get("soundBank") == FILE for e in events[1:]), events)
    plays = [e for e in events if e["kind"] == "play"]
    require([p["file"] for p in plays[:2]] == ["assets/grate1.wav", "assets/grate2.wav"] and
            all(p["surface"] == "grate" and p["emitter"] == "hero" and p["send"] == .25 for p in plays[:2]), plays)
    guide = next(p for p in plays if p["cue"] == "guide")
    require(guide["gain"] == .25 and guide["bus"] == "dialogue" and guide["occlusion"] == guide["pan"] == .5, guide)
    order = [p["variant"] for p in plays if p.get("fallback")]
    require(len(order) == 6 and len(set(order[:3])) == len(set(order[3:])) == 3 and order[2] != order[3], order)
    commands = [e["kind"] for e in events if "soundLayer" in e]
    require(commands == ["prepare", "prepare", "loop", "loop", "loop", "loop", "loop",
                         "stopLoop", "stopLoop", "loop", "stopLoop"], commands)
    state = report["final"]["state"]["bank"]
    # 5 short 16 kHz effects, a fractional 22.05 kHz resample and 2 page caches.
    audio = report["final"]["audio"]
    require(audio["decodedBytes"] == (5*3600 + 2613)*8 + 2*65536, audio)
    require(state["scene"] == "" and state["played"] == 9 and state["fallbacks"] == 6 and
            state["skipped"] == {"distance": 1, "muted": 1, "cooldown": 2, "capacity": 0}, state)
    context = native(binary / (project.id + ".exe")) if platform == "windows" else browser(binary)
    with context as host:
        reloads = updates(host)
    return {"cues": events, "info": state, "reload": reloads}


def updates(host):
    before = host.send({"op": "pause", "value": True}, {"op": "reset"}, {"op": "tap", "key": "H"})["final"]
    require(before["audio"]["clips"] == 8 and before["state"]["bank"]["scene"] == "hall", before["audio"])
    rejected = 0
    for raw, expected in malformed():
        reply = patch(host, {FILE: raw})
        require(not reply["ok"] and expected in str(reply["errors"]), (expected, reply.get("errors")))
        rejected += 1
    retained = host.send({"op": "step", "frames": 1})["final"]
    require(before["generation"] == retained["generation"] and retained["state"]["bank"]["scene"] == "hall" and
            before["resources"]["bytes"] == retained["resources"]["bytes"], "rejected edit disturbed the old bank")
    change = deepcopy(BANK)
    change["events"]["guide"]["gain"] = .25
    edit = patch(host, {FILE: json.dumps(change).encode()})
    require(edit["ok"] and edit["reload"]["mode"] == "data" and edit["reload"]["reusedClips"] == 8,
            (edit.get("reload"), edit.get("errors")))
    change["events"]["guide"]["files"] = "assets/spare.wav"
    swap = patch(host, {FILE: json.dumps(change).encode()})
    require(swap["ok"] and swap["reload"]["mode"] == "full" and swap["reload"]["preloadChanged"],
            (swap.get("reload"), swap.get("errors")))
    end = host.send({"op": "tap", "key": "G"})["final"]
    require(end["state"]["bank"]["last"]["file"] == "assets/spare.wav" and
            "assets/glass.wav" not in end["resources"]["files"], end["state"])
    return {"rejected": rejected, "reusedClips": edit["reload"]["reusedClips"], "swap": swap["reload"]["mode"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    project = fixture(args.work / "project")
    report = {"version": VERSION}
    for platform in ("windows", "web"):
        binary = build(project, platform, args.work.resolve() / platform, clean=False,
                       no_build=False, quiet=True, jobs=args.jobs)
        report[platform] = test_player(project, platform, binary, args.reports / platform)
    require(report["windows"] == report["web"], "sound bank replay or edit results diverged")
    write_json(args.reports / "soundbank.json", report)
    print("Verified sound bank validation, material variation, scene mixing and reload rollback")


if __name__ == "__main__":
    main()
