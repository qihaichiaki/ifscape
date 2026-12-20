"""Check a rack focus across equal angular-frequency targets and hard silhouettes."""
import argparse
import json
import math
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from toolchain.paths import TOOLS
from toolchain.projects.project import write_json

sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image
import numpy as np


def booth(folder):
    width,height=641,385
    write_json(folder/"game.json",dict(id="diopter",title="Diopter",width=width,height=height,
                                      scene="scenes/pinhole.json",script="assets/scripts/main.lua"))
    script=folder/"assets/scripts/main.lua"
    script.parent.mkdir(parents=True,exist_ok=True)
    script.write_text("return { update=function(c) end }\n",encoding="utf8")
    env=dict(sky="#000000",horizon="#000000",ground="#000000",ambient="#000000",intensity=0,
             shadows=False,bloom=0,ambientOcclusion=0,fxaa=False,vignette=0,fogStart=25,fogEnd=45)
    camera=dict(eye=[0,0,0],target=[0,0,-2],near=.1,far=50,height=2,fov=56)
    entries=[]
    def card(x,y,w,h,z,color):
        k=2*z*math.tan(math.radians(28))/height
        entries.append(dict(id=f"test{len(entries)}",scale=[k*w,k*h,.004],
                     position=[k*(x+.5*w-.5*width),k*(.5*height-y-.5*h),-z-.002],
                     mesh=dict(model="@cube",unlit=True,color=color)))
    for i,z in enumerate((1,2,6)):
        x=i*214
        for j in range(54):
            card(x+j*4,0,min(4,214-j*4),270,z,"#191919" if j%2==0 else "#bbbbbb")
        card(x,270,214,116,z,("#c60000","#00c600","#0000c6")[i])
    def scene(name):
        write_json(folder/f"scenes/{name}.json",dict(name=name,camera3d=camera,environment=env,entities=entries))
    scene("pinhole")
    for name,focus in (("near",1),("target",0),("far",6)):
        camera.update(aperture=132,focus=focus)
        scene(name)
    camera.update(focus=1.5,focusRadius=.53)
    scene("interval")
    camera.update(focus=6,focusRadius=0)
    camera["ortho"]=True
    scene("parallel")
    camera["aperture"]=0
    scene("parallelOff")
    # Silk, optically thin gauze, and focused silk *behind* a near wall.
    # Only the first surface should carry its own focal depth.
    camera.update(ortho=False,aperture=132,focus=2)
    entries.clear()
    for i,alpha in enumerate(("c0","30","ff")):
        for j in range(54):
            value="#191919" if j%2==0 else "#bbbbbb"
            card(214*i+j*4,0,min(4,214-j*4),270,1 if i==2 else 2,value+alpha)
    card(428,0,214,270,2,"#ff3300e0")
    scene("silk")
    camera["aperture"]=0
    scene("silkOff")


def run(work, reports, jobs, platforms, renderer=None):
    project=work/"diopter"
    reports.mkdir(parents=True,exist_ok=True)
    booth(project)
    results={}
    seen={}
    for platform in platforms:
        shots={}
        names = ["pinhole","near","target","far","parallel","parallelOff","silk","silkOff"]
        if renderer == "d3d12" and platform == "windows":
            names.append("interval")
        for name in names:
            target=reports/f"{platform}-{name}.png"
            report=target.with_suffix(".json")
            cli(
                "screenshot",
                project,
                "--scene",
                name,
                "--platform",
                platform,
                "--frames",
                2,
                "-o",
                target,
                "--report",
                report,
                "-j",
                jobs,
                *(("--renderer", renderer) if renderer and platform == "windows" else ()),
            )
            data=json.loads(report.read_text(encoding="utf-8"))
            assert not data["errors"] and data["released"]["gpuObjects"]==0
            with Image.open(target) as frame:
                image=np.asarray(frame.convert("RGB"),dtype=float)
            shots[name]=image
            contrast=[round(float(np.std(image[27:235,i*214+24:i*214+191])),3) for i in range(3)]
            result=dict(contrast=contrast)
            if name in seen:
                result["hostMean"]=float(np.abs(image-seen[name]).mean())
                assert result["hostMean"]<.3,(platform,name,result)
            seen[name]=image
            results[f"{platform}-{name}"]=result
            print(platform,name,result,flush=True)
            if name=="interval":
                assert min(contrast[:2])>70 and contrast[2]<16,(name,contrast)
            if name in ("near","target","far"):
                for i,value in enumerate(contrast):
                    if name==("near","target","far")[i]:
                        assert value>70,(name,i,contrast)
                    else:
                        assert value<16,(name,i,contrast)
        assert np.array_equal(shots["pinhole"][295:355,15:214],shots["near"][295:355,15:214])
        assert np.array_equal(shots["parallel"],shots["parallelOff"])
        assert np.array_equal(shots["silk"][27:235,24:191],shots["silkOff"][27:235,24:191])
        assert np.std(shots["silkOff"][27:235,238:405])>24
        assert np.std(shots["silk"][27:235,238:405])<12
        assert np.std(shots["silk"][27:235,452:619])<16
        # A foreground disc must cover neighbouring pixels and reveal
        # part of the other card as it loses focus. No dark gap allowed.
        strip=shots["target"][295:355,198:230]
        red=strip[...,0].mean(axis=0)
        assert red[0]>186 and red[-1]<3 and red[17]>66 and red[13]<193,red
        assert np.min(strip.sum(axis=2))>175
    write_json(reports/"lens.json",results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--reports",type=Path,required=True)
    parser.add_argument("--platform",choices=("windows","web","both"),default="both")
    parser.add_argument("--renderer", choices=("auto", "gl43", "d3d12"))
    parser.add_argument("--jobs","-j",type=int,default=5)
    args=parser.parse_args()
    run(
        args.work.resolve(),
        args.reports.resolve(),
        args.jobs,
        ("windows", "web") if args.platform == "both" else (args.platform,),
        args.renderer,
    )
