"""Check colored projectors, occlusion, budget priority and in-scattering on both hosts."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from toolchain.paths import TOOLS
from toolchain.projects.project import write_json

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image


def booth(project):
    write_json(
        project / "game.json",
        dict(
            id="lantern",
            title="Lantern",
            player=dict(windowsRenderer="gl43"),
            width=800,
            height=480,
            scene="scenes/lamp.json",
            script="assets/scripts/main.lua",
        ),
    )
    assets = project / "assets"
    (assets / "scripts").mkdir(parents=True,exist_ok=True)
    (assets / "scripts/main.lua").write_text("""
local tick=0
return { update=function(c)
    tick=tick+1
    local state = c.light3D("lamp",{shadows=tick>1,scatter=(tick>2 and .06 or 0)})
    c.state.shadow=state.shadows
    c.state.cookie=state.cookie
end }
""", encoding="utf-8")
    color = np.asarray([[[255,50,50,255],[50,255,50,255]],[[50,50,255,255],[255,255,255,120]]],np.uint8)
    Image.fromarray(color).resize((256,256),Image.Resampling.NEAREST).save(assets/"cross.png")
    env = dict(horizon="#000000",ground="#000000",ambient="#000000",intensity=0,shadows=False,bloom=0,
               ambientOcclusion=0,fxaa=False,vignette=0,samples=1,fogStart=30,fogEnd=55)
    camera = dict(eye=[0,0,8],target=[0,0,0],near=.1,far=35,ortho=True,height=6)
    entities = [
        dict(id="card",position=[0,0,-.1],scale=[12,8,.2],mesh=dict(model="@cube",roughness=.8)),
        dict(id="sphere",position=[0,.12,2],scale=[.5]*3,mesh=dict(model="@sphere")),
        dict(id="lamp",position=[-1,0,4],light=dict(intensity=36,cone=34,range=8,
             softness=.06,priority=10,cookie="assets/cross.png")),
    ]
    # Keep the hot light, even if all eight other projections would fit first by ID.
    for i in range(8):
        entities.append(dict(id=f"extra{i}",position=[0,9,3],
                             light=dict(intensity=.001,cone=10,range=3,cookie="assets/cross.png",priority=-1)))
    write_json(project/"scenes/lamp.json",dict(name="lantern",environment=env,camera3d=camera,entities=entities))
    # A capsule on the left of the cube isolates indirect visibility. There
    # are no direct lights and screen-space AO is explicitly switched off.
    env.update(ambient="#b7cce3",ground="#bdcfe3")
    volumes = [dict(a=[-1,-.6,-.58],b=[-1,.6,-.58],radius=.4,strength=1)]
    clock = dict(id="lamp",light=dict(cone=40,intensity=0,cookie="assets/cross.png"))
    solid = dict(id="counterweight",position=[3,0,1],mesh=dict(model="@cube",occluders=volumes))
    write_json(project/"scenes/shade.json",dict(name="shade",environment=env,camera3d=camera,
               entities=[entities[0],clock,solid]))
    # The colored lamps are behind the camera. A blue beam behind the
    # reflecting plane must be clipped even though it is near the virtual eye.
    env.update(ambient="#000000",ground="#000000",sky="#000000",mirrorPoint=[0,0,0],mirrorNormal=[0,0,1],mirrorScale=.625)
    camera.update(ortho=False,eye=[0,0,5],fov=60)
    objects = [
        dict(id="mirror",position=[0,0,-.1],scale=[11,7,.2],
             mesh=dict(model="@cube",metallic=1,roughness=.08,materials={"*":dict(mirror=1)})),
        dict(id="hidden",position=[0,0,-1],scale=[12,8,.25],mesh=dict(model="@cube",unlit=True,color="#1244ff")),
        clock,
    ]
    for i,(x,y,color) in enumerate(((-1.45,1,"#f71123"),(1.45,-1,"#21f824"))):
        objects.append(dict(id=f"lamp{i}",position=[x,y,7],mesh=dict(model="@cube",unlit=True,color=color)))
    write_json(project/"scenes/mirror.json",dict(name="mirror",environment=env,camera3d=camera,entities=objects))
    # The front faces are 2.5 units from the eye on the central axis. All
    # three meshes share geometry and material, but their fade radii differ.
    env.update(mirrorScale=0)
    panes = [dict(id=f"tile{i}",position=[i*1.05,0,2],mesh=dict(model="@cube",
                  nearFade=radius,unlit=True,color="#ff2200"))
             for i,radius in ((-1,6.5),(0,10/3),(1,0))]
    write_json(project/"scenes/near.json",dict(name="near",environment=env,camera3d=camera,entities=[clock,*panes]))
    # Keep 496 records in a corner. The centre has either a single light
    # or 16 equal shares. Its final light and occluder use ids 512 and 1024.
    env.update(ambient="#a4a4a4")
    camera.update(ortho=True,eye=[0,0,8])
    for packed in (False,True):
        group = [entities[0],clock]
        if packed:
            group.extend(dict(id=f"edge{i}",position=[-4.4,2.64,.04],light=dict(intensity=.01,range=.1,priority=5))
                         for i in range(496))
        n = 16 if packed else 1
        group.extend(dict(id=f"lit{i}",position=[0,0,3],light=dict(color="#fa3600",intensity=21/n,range=6))
                     for i in range(n))
        for i in range(8 if packed else 1):
            small = dict(a=[0,0,0],b=[0,0,0],radius=.024)
            volumes = [small]*64 if packed else [small]
            if i==(7 if packed else 0):
                volumes[-1]=dict(a=[5.4,-3.1,.27],b=[5.4,-2.10,.27],radius=.25,strength=1)
            group.append(dict(id=f"weight{i}",position=[-4.4,2.6,.04],
                         mesh=dict(model="@cube",occluders=volumes)))
        name = "packed" if packed else "reference"
        write_json(project/f"scenes/{name}.json",dict(name=name,environment=env,camera3d=camera,entities=group))


def run(work, reports, jobs):
    project = work / "lantern"
    reports.mkdir(parents=True,exist_ok=True)
    booth(project)
    images = {}
    results = {}
    for host in ("windows","web"):
        for frame in (1,2,3):
            path = reports / f"{host}{frame}.png"
            report = path.with_suffix(".json")
            cli("screenshot",project,"--platform",host,"--frames",frame,"-o",path,"--report",report,"-j",jobs)
            data = json.loads(report.read_text(encoding="utf-8"))
            assert data["released"]["gpuObjects"]==0 and not data["errors"]
            assert data["final"]["state"]=={"shadow":frame>1,"cookie":"assets/cross.png"}
            gpu = data["final"]["resources"]["gpu"]["stage"]
            assert gpu["spotShadows"]==int(frame>1) and gpu["volumeLights"]==int(frame>2)
            assert gpu["projectors"]==8 and gpu["projectorOverflow"]==1
            images[host,frame] = np.asarray(Image.open(path).convert("RGB"),dtype=float)
        flat,shadow,beam = (images[host,i] for i in (1,2,3))
        for i,(x,y) in enumerate(((240,160),(400,160),(240,320))):
            rgb = flat[y,x]
            assert rgb[i]>140 and np.delete(rgb,i).max()<80, (i,rgb)
        assert 90<flat[320,400].mean()<155
        assert flat[220,480,1]>100 and shadow[220,480].max()<5
        assert beam[220,480].max()<5 and beam[220,340,1]>shadow[220,340,1]+8
        assert abs(beam[:20]-shadow[:20]).mean()<1
        results[host]=dict(shadow=shadow[220,480].tolist(),scatter=beam[220,340].tolist())
        path = reports/f"{host}_indirect.png"
        report = path.with_suffix(".json")
        cli("screenshot",project,"--scene","shade","--platform",host,"--frames",1,
            "-o",path,"--report",report,"-j",jobs)
        data = json.loads(report.read_text(encoding="utf-8"))
        gpu = data["final"]["resources"]["gpu"]["stage"]
        assert gpu["localLights"]==0 and gpu["indirectShadows"]==1 and gpu["indirectOverflow"]==0
        shade = np.asarray(Image.open(path).convert("RGB"),dtype=float)
        assert shade[240,560].mean()<.5*shade[240,480].mean()
        assert shade[240,560].mean()<shade[240,536].mean()<shade[240,480].mean()
        images[host,4] = shade
        path = reports/f"{host}_mirror.png"
        report = path.with_suffix(".json")
        cli("screenshot",project,"--scene","mirror","--platform",host,"--frames",1,
            "-o",path,"--report",report,"-j",jobs)
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["final"]["resources"]["gpu"]["stage"]["reflectionDraws"]>=1
        mirror = np.asarray(Image.open(path).convert("RGB"),dtype=float)
        assert mirror[205,350,0]>200 and mirror[275,450,1]>200
        assert mirror[240,400].max()<5 and mirror[...,2].max()<85
        images[host,5] = mirror
        path = reports/f"{host}_near.png"
        cli("screenshot",project,"--scene","near","--platform",host,"--frames",1,
            "-o",path,"--report",path.with_suffix(".json"),"-j",jobs)
        near = np.asarray(Image.open(path).convert("RGB"),dtype=float)
        assert near[220:260,200:230,0].max()<6
        assert near[220:260,560:590,0].min()>200
        assert .46<(near[224:256,384:416,0]>180).mean()<.54
        images[host,6] = near
        for name in ("reference","packed"):
            path = reports/f"{host}_{name}.png"
            report = path.with_suffix(".json")
            cli("screenshot",project,"--scene",name,"--platform",host,"--frames",1,
                "-o",path,"--report",report,"-j",jobs)
            image = np.asarray(Image.open(path).convert("RGB"),dtype=float)
            gpu = json.loads(report.read_text(encoding="utf8"))["final"]["resources"]["gpu"]["stage"]
            if name=="reference":
                assert image[240,400,0]>image[240,400,2]+35
                assert image[240,480,2]<image[240,320,2]*.65
                ref = image
            else:
                assert gpu["gridLights"]==gpu["indirectShadows"]==512
                assert gpu["lightOverflow"]>0 and gpu["indirectOverflow"]>0
                assert 0<gpu["lightUploadBytes"]<400000
                assert abs(image[140:340,240:560]-ref[140:340,240:560]).max()<=1
                images[host,7] = image
    for frame in range(1,8):
        delta = abs(images["windows",frame]-images["web",frame])
        assert delta.mean()<.6 and (delta.max(axis=2)>12).mean()<.01, delta.mean()
        results[f"mae{frame}"]=float(delta.mean())
    write_json(reports/"lighting.json",dict(ok=True,**results))
    print(json.dumps(results))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--reports",type=Path,required=True)
    parser.add_argument("--jobs",type=int,default=4)
    args = parser.parse_args()
    run(args.work.resolve(),args.reports.resolve(),args.jobs)
