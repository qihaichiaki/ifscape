"""Make a short 60 Hz review clip from a continuous input replay.

Developer machine only. Requires an existing Windows test build, local Studio
assets, Chromium, and optional PyAV with libx264 and AAC. Captures only the
engine framebuffer and Studio's offline audio graph, never the desktop or mic.
"""
import argparse
import base64
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support import studio_audio
from tests.support.host import ROOT, browser_path, require
from toolchain.workspace.locations import protect_generated
from toolchain.build.package import sha256
from toolchain.projects.project import Project, Problem, read_object, scratch_dir, write_json
from toolchain.inspection.replay import sample_replay, validate_replay


def interval(project, original, start, end):
    validate_replay(project, original, "replay")
    require(1 <= start <= end <= 2**31-1 and end-start < 900, "Choose 1 to 900 consecutive steps")
    require(all(s["op"] in {"key", "tap", "mouse", "clear", "advance", "step", "assert", "snapshot", "capture"}
                for s in original["steps"]), "Use continuous input without state edits or lifecycle operations")
    # Use inspect's own sampler to split taps and holds. Only one simulation is run.
    script = {k: original[k] for k in ("scene", "seed") if k in original}
    script["steps"] = [s for s in original["steps"] if s["op"] not in ("snapshot", "capture")]
    sample_replay(script, argparse.Namespace(until=end), 0)
    for first in range(start, end+1, 32):
        ticks = [str(i) for i in range(first, min(end+1, first+32))]
        sample_replay(script, argparse.Namespace(capture_at=ticks), 0)
    validate_replay(project, script, "sampled")
    return script


# The monitor seeks already playing voices and their fade envelopes. Suspend at
# each subsequent cue, quantized to the browser's Web Audio render quantum.
MIX = """async ({start,end,cues})=>{
    const {Monitor}=await import('./sound.js');
    const errors=[], m=new Monitor({log:message=>errors.push(message)});
    const ctx=m.ctx=new OfflineAudioContext(2,(end-start+1)*800,48000);
    m.output=ctx.createGain();m.meter=ctx.createAnalyser();m.pcm=new Float32Array(m.meter.fftSize);
    m.output.connect(m.meter).connect(ctx.destination);
    const p={cues,media:'./',ticks:start,side:'original'};
    const {fileUrl}=await import('./ui.js');
    const paths=new Set(cues.filter(e=>e.file).map(e=>e.file));
    await Promise.all([...paths].map(name=>m.read(p.media+fileUrl(name))));
    async function advance(tick){
        p.ticks=tick;
        m.move(p);
        await Promise.resolve();
        await Promise.resolve();
    }
    await advance(start);
    const ticks=new Set(cues.map(e=>e.tick).filter(t=>t>start&&t<=end));
    const queues=[...ticks].map(t=>ctx.suspend((t-start)/60).then(async()=>{
        await advance(t);await ctx.resume();
    }));
    const result=await ctx.startRendering();
    await Promise.all(queues);
    if(errors.length)throw Error(errors.join(', '));
    return [0,1].map(c=>{
        const view=new Uint8Array(result.getChannelData(c).buffer);
        let bytes='';
        for(let i=0;i<view.length;i+=16384)bytes+=String.fromCharCode(...view.subarray(i,i+16384));
        return btoa(bytes);
    });
}"""


def studio_mix(folder, studio, project, start, end, cues):
    import numpy as np
    from playwright.sync_api import sync_playwright

    folder.mkdir()
    for file in studio_audio.MODULES:
        shutil.copyfile(studio / file, folder / file)
    # Serve only local WAVs referenced in this recording, never the project root.
    assets = project.path / "assets"
    for name in {e["file"] for e in cues if e.get("file")}:
        source = (project.path / name).resolve()
        require(source.is_relative_to(assets) and source.relative_to(project.path).as_posix() == name
                and source.suffix.lower() == ".wav", "Expected project WAV in assets/")
        target = folder / "resource" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    with sync_playwright() as pw, pw.chromium.launch(headless=True, executable_path=browser_path()) as chrome:
        inputs = {"start": start, "end": end, "cues": cues}
        channels = studio_audio.evaluate_monitor(chrome, MIX, inputs, folder=folder)
    audio = np.stack([np.frombuffer(base64.b64decode(c), dtype="<f4") for c in channels])
    require(audio.shape == (2, (end-start+1)*800) and np.isfinite(audio).all(), "Invalid offline audio")
    return audio


def encode(path, images, pcm, width, height):
    import av
    import numpy as np
    from PIL import Image

    peaks = np.max(np.abs(pcm), axis=1).tolist()
    # Keep the edges of a cut through live music click-free.
    ramp = min(480, pcm.shape[1]//2)
    pcm[:, :ramp] *= np.linspace(0, 1, ramp)
    pcm[:, -ramp:] *= np.linspace(1, 0, ramp)
    with av.open(str(path), "w", options={"movflags": "+faststart"}) as movie:
        video = movie.add_stream("libx264", rate=60)
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        video.options = {"crf": "15", "preset": "fast", "threads": "4", "g": "60"}
        sound = movie.add_stream("aac", rate=48000)
        sound.layout, sound.bit_rate = "stereo", 192000
        for i, source in enumerate(images):
            with Image.open(source) as img:
                require(img.size == (width, height), "Unexpected framebuffer size")
                v = av.VideoFrame.from_image(img)
            v.pts, v.time_base = i, Fraction(1, 60)
            movie.mux(video.encode(v))
            data = np.ascontiguousarray(pcm[:, i*800:(i+1)*800])
            a = av.AudioFrame.from_ndarray(data, format="fltp", layout="stereo")
            a.pts, a.time_base, a.sample_rate = i*800, Fraction(1, 48000), 48000
            movie.mux(sound.encode(a))
        movie.mux(video.encode())
        movie.mux(sound.encode())
    with av.open(str(path)) as movie:
        times = [frame.pts*frame.time_base for frame in movie.decode(video=0)]
        require(times == [Fraction(i, 60) for i in range(len(images))], "Preview frame times differ")
    with av.open(str(path)) as movie:
        samples = sum(f.samples for f in movie.decode(audio=0))
        require(pcm.shape[1] <= samples < pcm.shape[1]+1024, "Unexpected AAC duration")
    return {"studioPeaks": peaks, "pcmFrames": pcm.shape[1], "decodedAudioFrames": samples,
            "sampleRate": 48000, "edgeRampFrames": ramp, "pyav": av.__version__}


def render(args):
    import av
    require(all(av.codec.Codec(c, "w") for c in ("libx264", "aac")), "Missing preview codecs")
    game = Project.load(args.game)
    script = game.script(args.script)
    start, end = args.ticks
    sample = interval(game, read_object(script), start, end)
    width, height = game.game["width"], game.game["height"]
    require(width % 2 == height % 2 == 0 and width*height <= 1920*1080, "Use an even size up to 2 MP")
    out = args.out.absolute()
    protect_generated(out)
    require(not out.exists() and not out.is_symlink(), "Choose a new directory for this clip")
    command = [args.cli.resolve()] if args.cli else [sys.executable, "-B", ROOT / "ifscape.py"]
    studio = studio_audio.frontend(args.cli)
    with tempfile.TemporaryDirectory(prefix="preview-", dir=scratch_dir()) as tmp:
        folder = Path(tmp)
        frames, report = folder / "frames", folder / "run.json"
        write_json(folder / "sample.json", sample)
        call = [*command, "inspect", game.path, "-p", "windows", "--no-build", "--timeout", "240",
                "--script", folder / "sample.json", "--track-audio", "--out", frames,
                "--report", report, "--select", "/frame", "--json"]
        if args.build_dir:
            call += ["--build-dir", args.build_dir.resolve()]
        run = subprocess.run(call, cwd=ROOT, stdout=subprocess.PIPE)
        require(run.returncode == 0, run.stdout.decode("utf8", "replace")[-1024:])
        raw = read_object(report)
        require(raw["ok"] and not raw["audioOverflow"] and raw["final"]["frame"] == end,
                "Incomplete audio or unexpected final step")
        require([item["tick"] for item in raw["captures"]] == list(range(start, end+1)), "Missing frames")
        paths = [frames / f"t{i:05d}.png" for i in range(start, end+1)]
        hashes = [sha256(f) for f in paths]
        require([item["sha256"] for item in raw["captures"]] == hashes, "Framebuffer digest mismatch")
        audio = studio_mix(folder / "audio", studio, game, start, end, raw["audioEvents"])
        clip = folder / "preview.mp4"
        stats = encode(clip, paths, audio, width, height)
        result = {
            "project": game.id,
            "version": raw["version"],
            "script": script.name,
            "scriptSha256": sha256(script),
            "start": start,
            "end": end,
            "fps": 60,
            "frames": len(paths),
            "source": raw["host"],
            "size": [width, height],
            "audio": "Studio OfflineAudioContext",
            "monitorSha256": sha256(folder / "audio/sound.js"),
            "videoSha256": sha256(clip),
            **stats,
        }
        out.mkdir(parents=True)
        shutil.copyfile(clip, out / "preview.mp4")
        if (game.path / "NOTICE.txt").is_file():
            shutil.copyfile(game.path / "NOTICE.txt", out / "NOTICE.txt")
        write_json(out / "preview.json", {**result, "sourcePngSha256": hashes})
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game")
    parser.add_argument("--script", required=True)
    parser.add_argument("--ticks", type=int, nargs=2, metavar=("FIRST", "LAST"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cli", type=Path, help="Optional matching workbench Ifscape.Cli.exe")
    parser.add_argument("--build-dir", type=Path, help="Existing Windows test build")
    try:
        render(parser.parse_args())
    except (Problem, AssertionError, ImportError, OSError, ValueError) as error:
        parser.exit(1, f"Could not prepare preview: {error}\n")
