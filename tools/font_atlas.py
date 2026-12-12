"""Bake a small, reproducible UTF-8 glyph set. The runtime needs no OS fonts."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import sys

from toolchain import ROOT

sys.path.insert(0, str(ROOT / ".tools/python"))
from PIL import Image, ImageDraw, ImageFont

FONT = ROOT / "third_party/fonts/NotoSansSC.ttf"
SIZE = 56
MARGIN = 3
WEIGHT = 600
DEFAULT = "".join(map(chr, range(32,127))) + "，。！？：；「」『』【】（）·—…×↑↓←→★☆□若境引擎开始暂停继续结束重新退出音量"


def glyphs(project: Path) -> str:
    text = set(DEFAULT)
    sources = [project / "game.json", project / "assets/glyphs.txt"]
    for folder in ("src", "scenes", "assets"):
        sources += [p for p in (project / folder).rglob("*") if p.suffix.lower() in {".cpp",".h",".hpp",".json",".inc"}]
    for file in sources:
        if file.is_file():
            contents = file.read_text(encoding="utf-8-sig")
            if file.suffix == ".json":
                contents = json.dumps(json.loads(contents), ensure_ascii=False)
            text.update(c for c in contents if c.isprintable() and ord(c) >= 32)
    return "".join(sorted(text))


def bake(project: Path, output: Path):
    chars = glyphs(project)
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
                    and cached.get("pngHash") == hashlib.sha256(png.read_bytes()).hexdigest()):
                return
        except ValueError:
            pass  # Interrupted write. Regenerate both derived files below.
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
    metrics.write_text(json.dumps(data,separators=(",",":")),encoding="utf-8")
