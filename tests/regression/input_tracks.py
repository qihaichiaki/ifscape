"""Exercise a virtual controller and a real input stream in the same Lua session."""
import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from toolchain.projects.project import write_json


def booth(path):
    script=path/"assets/scripts/duet.lua"
    script.parent.mkdir(parents=True,exist_ok=True)
    write_json(path/"game.json",dict(id="duet",title="Duet",width=640,height=360,
                                     scene="scenes/stage.json",script="assets/scripts/duet.lua"))
    write_json(path/"scenes/stage.json",dict(name="stage",entities=[]))
    steps = [
        dict(op="key", key="W", down=True),
        dict(op="pad", buttons=["B"], left=[0.33, -0.15]),
        dict(op="mouse", button="LEFT", down=True, x=2, y=73),
        dict(op="mouse", x=11, y=75, wheel=-1.25),
        dict(op="tap", key="E"),
        dict(op="pad", player=2, rt=0.3),
        dict(op="advance", frames=6),
        dict(op="clear"),
        dict(op="advance", frames=2),
    ]
    initial = [
        dict(op="key", key="H", down=True),
        dict(op="mouse", x=1, y=71, button="RIGHT", down=True),
        dict(op="pad", player=2, rt=1),
        dict(op="pad", player=2, rt=0.5),
    ]
    write_json(path/"assets/lead.json",dict(initial=initial,steps=steps))
    script.write_text(
        """return {
    start=function(c)
        c.state.duration=c.inputTrack("lead",c.readJson("assets/lead.json"))
        c.inputTrack("echo",{{op="tap",key="S"}})
    end,
    update=function(c)
        local f=c.playInput("lead")
        local s=c.state
        s.step=f.frame
        s.move=f.held.W or false
        s.player=c.held("S")
        s.echo=c.playInput("echo").held.S or false
        s.length=(s.length or 0)+(f.held.W and 1 or 0)
        s.down=f.pressed.E or false
        s.up=f.released.E or false
        s.held=c.held("E") or c.held("W") or c.mouseHeld("LEFT") or c.held("PAD:B")
        s.stopped=f.cancelled
        s.ended=f.ended
        if f.frame==1 then
            s.prepared=f.held.H and f.held["PAD2:RT"] and not f.pressed.H and not f.pressed["PAD2:RT"] and f.delta[1]==10
            s.carried=f.held["MOUSE:RIGHT"] and not f.pressed["MOUSE:RIGHT"] and f.drag.RIGHT[1]==10 and f.drag.RIGHT[2]==4
            s.delta=f.drag.LEFT[1]
            s.stick=f.gamepads["1"].left[1]
            s.wheel=f.wheel
        elseif f.frame==3 then
            s.triggerUp=f.released["PAD2:RT"] and not f.held["PAD2:RT"]
        elseif f.ended then
            local z=c.playInput("lead",0)
            s.primed=z.held.H and z.held["PAD2:RT"] and not z.pressed.H and z.mouse[1]==1 and z.delta[1]==0
            local a=c.playInput("lead",1)
            s.restart=a.pressed.E and a.held["PAD:B"] and a.held["MOUSE:LEFT"]
        end
    end
}""",
        encoding="utf-8",
    )
    replay=[]
    def sample(frames,**expected):
        replay.append(dict(op="advance",frames=frames))
        replay.extend(dict(op="assert",path="/state/"+key,eq=value) for key,value in expected.items())

    sample(
        1,
        step=1,
        duration=10,
        move=True,
        held=False,
        down=True,
        player=False,
        echo=True,
        delta=9,
        wheel=-1.25,
        prepared=True,
        carried=True,
    )
    replay.append(dict(op="assert",path="/state/stick",near=.33,tolerance=.001))
    replay.append(dict(op="key",key="S",down=True))
    sample(1,down=False,up=True,player=True,echo=False,held=False)
    sample(6, step=8, length=8, move=True, up=False, triggerUp=True)
    sample(1,step=9,length=8,move=False,stopped=True)
    sample(1,step=10,stopped=False,ended=False)
    sample(1,step=10,restart=True,ended=True,primed=True)
    sample(1,step=2,up=True,echo=False,player=True)
    write_json(path/"tests/duet.json",dict(steps=replay))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--jobs","-j",type=int,default=5)
    args=parser.parse_args()
    path=args.work.resolve()/"duet"
    booth(path)
    for platform in ("windows","web"):
        result=cli("test",path,"--platform",platform,"--headless","-j",args.jobs)
        print(platform,result["passed"],flush=True)
