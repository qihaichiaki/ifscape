"""Rebuild Tidekeeper's original graphics and sound from their sources."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / ".tools/python"))
from PIL import Image

import creatures, depths, gate, interface, reef, soundtrack, ink


def verify(root):
    """Decode each deliverable in addition to recording a content digest."""
    content = {}
    for path in sorted(root.rglob('*')):
        if path.suffix == '.png':
            with Image.open(path) as art:
                art.load()
                if max(art.size)>2048 or art.getbbox() is None:
                    raise ValueError(path)
        elif path.suffix == '.wav':
            with wave.open(str(path)) as sound:
                if (sound.getnchannels(),sound.getsampwidth(),sound.getframerate()) != (1,2,24000):
                    raise ValueError(path)
                if not any(sound.readframes(sound.getnframes())):
                    raise ValueError(path)
        else:
            continue
        content[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
    return content


def run():
    modules = [creatures, depths, gate, interface, reef, soundtrack]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only',choices=[module.__name__ for module in modules])
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--check',action='store_true',help='compare a fresh build without changing game files')
    mode.add_argument('--output',type=Path,help='new staging directory')
    args = parser.parse_args()
    original=ink.ASSETS

    def generate(root):
        ink.ASSETS = root
        soundtrack.SOUNDS = root / "sound"
        for module in modules:
            if args.only is None or args.only == module.__name__:
                module.build()
        return verify(root)

    if args.check:
        before=verify(original)
        with tempfile.TemporaryDirectory(prefix="tide-art-") as folder:
            after=generate(Path(folder) / "assets")
            keys=after.keys() if args.only else before.keys() | after.keys()
            mismatch=sorted(k for k in keys if before.get(k)!=after.get(k))
            if not after:
                raise ValueError("No assets generated")
            print(json.dumps({"ok":not mismatch,"files":len(after),"mismatch":mismatch}))
            return int(bool(mismatch))
    if args.output and args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
        parser.error("choose an empty output directory")
    result=generate(args.output.resolve() / "assets" if args.output else original)
    print(f'{len(result)} images and sounds decoded')
    return 0


if __name__ == '__main__':
    sys.exit(run())
