"""Compare fresh and mounted reconstruction on one real WebGL surface, including pixels and audio."""
from __future__ import annotations

from statistics import median
from time import time_ns

from browser import browser, page_for, require, server, write_json
from fixtures import arguments
from interval import route
from toolchain.projects.project import Project, VERSION

CHECK = """
async ({clip,tick,runs})=>{
  const {prefix} = await import('./timeline.js');
  const {clean} = await import('./measure.js');
  const host = document.querySelector('#engines iframe').contentWindow;
  const script = {...prefix(clip,tick),trackAudio:true,trackSessions:true};
  const canvas = host.document.querySelector('#canvas');
  const sha = async text=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
    new TextEncoder().encode(text)))).map(x=>x.toString(16).padStart(2,'0')).join('');
  const runsMs={fresh:[],mounted:[]};
  const gl=canvas.getContext('webgl2');
  const read=()=>{const p=new Uint8Array(canvas.width*canvas.height*4);
    gl.readPixels(0,0,canvas.width,canvas.height,gl.RGBA,gl.UNSIGNED_BYTE,p);
    return p;
  };
  const images=[];
  let first,original;
  for(let i=0;i<runs;i++){
    for(const mounted of (i%2?[true,false]:[false,true])){
      const start=performance.now();
      const data=host.ifscape.control({op:'replayTo',script,mounted});
      const ms=performance.now()-start;
      if(!data.ok || Boolean(data.reusedMedia)!==mounted)
        throw Error('Cannot reconstruct on the requested mount: '+JSON.stringify(data.errors)+' '+data.reusedMedia);
      runsMs[mounted?'mounted':'fresh'].push(ms);
      const row={state:await sha(JSON.stringify(clean(data.final))),input:data.final.input,
        audio:await sha(JSON.stringify(data.audioEvents)),sessions:data.sessionTicks,
        frame:data.final.frame};
      const pixels=read();
      original??=pixels;
      let sum=0,changed=0,maximum=0;
      for(let j=0;j<pixels.length;j+=4){
        let delta=0;
        for(let k=0;k<3;k++){
          const d=Math.abs(pixels[j+k]-original[j+k]);
          maximum=Math.max(d,maximum);
          delta+=d;
        }
        sum+=delta;
        if(delta)changed++;
      }
      const mean=sum/(canvas.width*canvas.height*3);
      images.push({mounted,png:await sha(canvas.toDataURL('image/png')),mean,changed,maximum});
      if(mean>.002)throw Error('Image drift: '+JSON.stringify(images));
      if(first&&JSON.stringify(row)!==JSON.stringify(first))throw Error('Inconsistent replay: '+JSON.stringify([first,row]));
      first=row;
    }
  }
  return {...first,...runsMs,images};
}
"""


def check(args, web, name):
    project = Project.load(str(getattr(args, name)))
    home = args.work / (name + str(time_ns()))
    home.mkdir(parents=True)
    host = project.build_dir("web", None, True)
    clip = {"scene": project.game["scene"], "seed": project.game["seed"], "steps": route(name == "skyway")}
    ticks = [55, 71, 115, 270] if name == "skyway" else [395, 441, 475, 1191]
    data = {}
    with server(project.path, home, build_dir=host, use_build=True) as r:
        page, errors = page_for(web, r)
        for tick in ticks:
            result = page.evaluate(CHECK, {"clip": clip, "tick": tick, "runs": args.runs})
            data[str(tick)] = result
            error = max(row["mean"] for row in result["images"])
            print(name, tick, *(round(median(result[key]), 2) for key in ("fresh", "mounted")),
                  "max mean RGB", round(error, 7), flush=True)
        require(not errors, errors)
        page.close()
    return data


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    require(args.runs >= 1, "At least one pair of reconstructions required")
    with browser() as web:
        games = {name: check(args, web, name) for name in ("skyway", "ash")}
        write_json(args.reports / "seek.json", {"games": games, "browser": web.version, "version": VERSION,
                                               "pairsPerTick": args.runs, "ok": True})
