"""Recreate the optional, renamed SIL OFL display subset from the original TTF."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1].parent.parent
if (ROOT / "toolchain/paths.py").is_file():
    sys.path.insert(0, str(ROOT))
    from toolchain.paths import TOOLS
    sys.path.insert(0, str(TOOLS / "python"))
from fontTools import subset
from fontTools.ttLib import TTFont


def subset_logo(source):
    if sha256(source.read_bytes()).hexdigest() != '6d2546bb189c732a8ca29af9e22457b152387d158aa459e4ac2ce1e51788b7fb':
        raise ValueError("MaShanZheng-Regular.ttf does not match the source hash in licenses/README.md")
    font = TTFont(source,recalcTimestamp=False)
    opts = subset.Options()
    opts.name_IDs = ['*']
    opts.name_languages = ['*']
    cutter = subset.Subsetter(options=opts)
    cutter.populate(text='汐光游记潮静海月长明逆旅归途息听深初乘浪之风繁星')
    cutter.subset(font)
    names = {1:'Tidekeeper Display', 2:'Regular', 3:'Tidekeeper Display 1.0',
             4:'Tidekeeper Display', 6:'TidekeeperDisplay',
             16:'Tidekeeper Display', 17:'Regular'}
    for record in font['name'].names:
        if record.nameID in names:
            record.string = names[record.nameID].encode(record.getEncoding())
    font.save(Path(__file__).with_name('TidekeeperDisplay.ttf'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    subset_logo(parser.parse_args().source)
