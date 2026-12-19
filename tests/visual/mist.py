"""Check height-dependent extinction against numerical ray integration on both hosts."""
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
    write_json(folder/"game.json",dict(id="valley",title="Valley",width=640,height=384,
                                      scene="scenes/front.json",script="assets/scripts/main.lua"))
    script=folder/"assets/scripts/main.lua"
    script.parent.mkdir(parents=True,exist_ok=True)
    script.write_text("return { update=function(c) end }\n",encoding="utf8")
    env=dict(sky="#000000",horizon="#000000",ground="#000000",ambient="#000000",intensity=0,shadows=False,
             bloom=0,ambientOcclusion=0,fxaa=False,vignette=0,samples=1,fogStart=30,fogEnd=55,
             mistHeight=.5,mistHalfHeight=1.45,mistDensity=.082,mistSun=0,mistColor="#b07549")
    camera=dict(eye=[0,1.65,8],target=[0,1.65,0],near=.1,far=67,ortho=False,height=10,fov=62)
    black=dict(model="@cube",color="#000000",unlit=True)
    box=dict(id="paper",position=[0,0,-.1],scale=[33,22,.2],mesh=black)
    def scene(name,entities):
        write_json(folder/f"scenes/{name}.json",dict(name=name,camera3d=camera,environment=env,entities=entities))
    scene("front",[box])
    camera["ortho"]=True
    scene("parallel",[box])
    camera["ortho"]=False
    # Height fog alone must activate the sky, even with no geometry.
    scene("sky",[])
    camera.update(eye=[0,1.65,5])
    env.update(mirrorPoint=[0,0,0],mirrorNormal=[0,0,1],mirrorScale=.625)
    mirror=dict(box,mesh=dict(model="@cube",color="#ffffff",metallic=1,roughness=.08,materials={"*":dict(mirror=1)}))
    scene("mirror",[mirror,dict(box,id="behind",position=[0,0,8.1])])


def reference(name):
    # Independent midpoint quadrature. The renderer uses a closed form.
    rgb=np.array([176,117,73])/255
    linear=((rgb+.055)/1.055)**2.4
    rows=np.asarray([4,44,118,189,190,191,192,193,194,222,273,321,378])
    cols=np.asarray([15,71,225,319,320,407,559,631])
    x,y=np.meshgrid((cols+.5-320)/192,(192-rows-.5)/192)
    slope=math.tan(math.radians(31))
    norm=np.sqrt(1+(x*x+y*y)*slope*slope)
    def visibility(low,high,span):
        depth=sum(.082*np.exp2((.5-(low+(high-low)*(i+.5)/512))/1.45) for i in range(512))
        return np.exp(-span*depth/512)
    if name=="parallel":
        fraction=1-visibility(1.65+5*y,1.65+5*y,8)
    elif name=="mirror":
        plane=1.65+5*slope*y
        direct=visibility(1.65,plane,norm*5)
        bounce=visibility(plane,1.65+13*slope*y,norm*8)
        fraction=(1-direct)+direct*(1-bounce)*(1-.67*.08)
    else:
        span=55 if name=="sky" else norm*8
        fraction=1-visibility(1.65,1.65+span*slope*y/norm,span)
    c=linear*fraction[...,None]
    return rows,cols,np.where(c<=.0031308,c*12.92,1.055*c**(1/2.4)-.055)*255


def run(work,reports,jobs):
    project=work/"valley"
    reports.mkdir(parents=True,exist_ok=True)
    booth(project)
    measurements={}
    seen={}
    for platform in ("windows","web"):
        for name in ("front","parallel","sky","mirror"):
            target=reports/f"{platform}-{name}.png"
            report=target.with_suffix(".json")
            cli("screenshot",project,"--scene",name,"--platform",platform,"--frames",1,"-o",target,
                "--report",report,"-j",jobs)
            data=json.loads(report.read_text(encoding="utf-8"))
            assert not data["errors"] and data["released"]["gpuObjects"]==0
            with Image.open(target) as frame:
                image=np.asarray(frame.convert("RGB"),dtype=float)
            rows,cols,expected=reference(name)
            samples=image[np.ix_(rows,cols)]
            error=np.abs(samples-expected)
            result=dict(max=float(error.max()),mean=float(error.mean()),channels=error.size)
            if name in seen:
                result["hostMean"]=float(np.abs(image-seen[name]).mean())
                assert result["hostMean"]<.15,(platform,name,result)
            seen[name]=image
            measurements[f"{platform}-{name}"]=result
            print(platform,name,result,flush=True)
            # Include color-buffer and PNG quantization and the 1 cm mirror bias.
            assert error.max()<2.25 and error.mean()<.68,(name,samples[:,3],expected[:,3])
    write_json(reports/"mist.json",measurements)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--reports",type=Path,required=True)
    parser.add_argument("--jobs","-j",type=int,default=5)
    args=parser.parse_args()
    run(args.work.resolve(),args.reports.resolve(),args.jobs)
