"""Bake a small, reproducible UTF-8 glyph set. The runtime needs no OS fonts."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import sys

from toolchain.paths import TOOLS
from toolchain.build.toolchain import ROOT

FONT = ROOT / "third_party/fonts/NotoSansSC.ttf"
SIZE = 56
MARGIN = 3
WEIGHT = 600
DEFAULT = "".join(map(chr, range(32,127))) + "，。！？：；「」『』【】（）·—…×↑↓←→★☆□若境引擎开始暂停继续结束重新退出音量"


def metrics_hash(data):
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def glyphs(project: Path, cache: Path, resources: dict, work: dict) -> str:
    text = set(DEFAULT)
    if resources.get("game.json"):
        game = json.loads(resources["game.json"].read_text(encoding="utf-8-sig"))
        if isinstance(game.get("player"),dict) and game["player"].get("screenshots"):
            text.update("截图已保存失败正在")
    extensions = {".cpp", ".h", ".hpp", ".json", ".inc", ".lua"}
    sources = {name: path for name, path in resources.items()
               if not name.startswith("engine/") and (name == "assets/glyphs.txt" or path.suffix.lower() in extensions)}
    for file in (project / "src").rglob("*"):
        if file.suffix.lower() in extensions and file.is_file():
            sources[file.relative_to(project).as_posix()] = file
    previous = {}
    if cache.is_file():
        try:
            encoded = cache.read_bytes()
            signature, body = encoded.split(b"\n", 1)
            if hashlib.sha256(body).hexdigest().encode() == signature:
                previous = json.loads(body)
                if not isinstance(previous, dict):
                    previous = {}
        except ValueError:
            pass
    scanned = {}
    work.update(glyphInputs=len(sources), glyphRescans=0)
    for name, file in sources.items():
        data = file.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        item = previous.get(name)
        if not (isinstance(item, list) and len(item) == 2 and item[0] == digest and isinstance(item[1], str)):
            contents = data.decode("utf-8-sig")
            if file.suffix.lower() == ".json":
                contents = json.dumps(json.loads(contents), ensure_ascii=False)
            item = [digest, "".join(sorted({c for c in contents if c.isprintable() and ord(c) >= 32}))]
            work["glyphRescans"] += 1
        text.update(item[1])
        scanned[name] = item
    if scanned != previous:
        body = json.dumps(scanned, sort_keys=True, ensure_ascii=False).encode("utf-8")
        cache.write_bytes(hashlib.sha256(body).hexdigest().encode() + b"\n" + body)
    return "".join(sorted(text))


def bake(project: Path, output: Path, cache: Path, resources: dict, work: dict):
    chars = glyphs(project, cache, resources, work)
    work.update(glyphs=len(chars), fontBaked=False)
    output.mkdir(parents=True, exist_ok=True)
    png, metrics = output / "font.png", output / "font.json"
    fingerprint = hashlib.sha256((chars+str(SIZE)+str(WEIGHT)).encode()+Path(__file__).read_bytes())
    with FONT.open("rb") as source:
        for chunk in iter(lambda: source.read(1024*1024),b""):
            fingerprint.update(chunk)
    signature = fingerprint.hexdigest()
    if metrics.is_file() and png.is_file():
        try:
            cached = json.loads(metrics.read_bytes())
            if (isinstance(cached, dict) and cached.get("hash") == signature
                    and cached.pop("metricsHash", None) == metrics_hash(cached)
                    and cached.get("pngHash") == hashlib.sha256(png.read_bytes()).hexdigest()):
                return
        except ValueError:
            pass  # Interrupted write. Regenerate both derived files below.
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    from PIL import Image, ImageDraw, ImageFont
    work["fontBaked"] = True
    font = ImageFont.truetype(str(FONT), SIZE)
    font.set_variation_by_axes([WEIGHT])
    width = 1024 if len(chars)<360 else 2048 if len(chars)<1700 else 4096
    records = {}
    x = y = MARGIN
    row = 0
    for char in chars:
        l,t,r,b = font.getbbox(char, anchor="ls")
        w,h = r-l,b-t
        if x+w+MARGIN > width:
            x,y,row = MARGIN,y+row+MARGIN*2,0
        records[str(ord(char))] = [x,y,w,h,l,t,round(font.getlength(char),3)]
        row = max(row,h)
        x += w+MARGIN*2
    height = y+row+MARGIN
    if height>4096:
        raise ValueError("Font exceeds 4096x4096. Reduce the glyph set or split large text datasets.")
    atlas = Image.new("L",(width,height))
    painter = ImageDraw.Draw(atlas)
    for char in chars:
        x,y,w,h,l,t,_ = records[str(ord(char))]
        painter.text((x-l,y-t),char,font=font,anchor="ls",fill=255)
    atlas.save(png)
    data = {"size": SIZE, "baseline": round(SIZE*.87), "glyphs": records, "hash": signature,
            "pngHash": hashlib.sha256(png.read_bytes()).hexdigest()}
    data["metricsHash"] = metrics_hash(data)
    metrics.write_text(json.dumps(data,separators=(",",":")),encoding="utf-8")
