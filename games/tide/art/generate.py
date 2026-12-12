"""Rebuild Tidekeeper's original graphics and sound from their sources."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
import wave

from PIL import Image

import creatures, depths, gate, interface, reef, soundtrack
from ink import ASSETS


def verify():
    """Decode each deliverable in addition to recording a content digest."""
    content = {}
    for path in sorted(ASSETS.rglob('*')):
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
        content[path.relative_to(ASSETS).as_posix()] = sha256(path.read_bytes()).hexdigest()
    return content


def run():
    modules = [creatures, depths, gate, interface, reef, soundtrack]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only',choices=[module.__name__ for module in modules])
    parser.add_argument('--check',action='store_true',help='report if regenerated files differ')
    args = parser.parse_args()
    before = verify() if args.check else {}
    for module in modules:
        if args.only is None or args.only == module.__name__:
            module.build()
    after = verify()
    print(f'{len(after)} images and sounds decoded')
    if args.check and before != after:
        print('Regeneration changed',sorted(k for k in set(after)|set(before)
                                            if after.get(k)!=before.get(k)))
        sys.exit(1)


if __name__ == '__main__':
    run()
