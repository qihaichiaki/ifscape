"""Measurements and PNGs for two captures of the same paused player frame."""

from . import thumbnails
from .paused_view import hash_rgb

THRESHOLD = 2
FORMATS = ("none", "pair", "difference", "before", "after")


def changed_pixels(before, after):
    """Compare display RGB bytes. Ignore sub-threshold drift only in coverage and bounds."""
    from PIL import ImageChops

    delta = ImageChops.difference(before, after)
    red, green, blue = delta.split()
    peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    count = sum(peak.histogram()[THRESHOLD + 1 :])
    box = peak.point([0 if x <= THRESHOLD else 255 for x in range(256)]).getbbox()
    area = before.width * before.height
    return delta, {
        "threshold": THRESHOLD,
        "pixels": count,
        "ratio": count / area,
        "bounds": [box[0], box[1], box[2] - box[0], box[3] - box[1]] if box else None,
        "maxChannel": peak.getextrema()[1],
        "meanAbsolute": sum((k % 256) * n for k, n in enumerate(delta.histogram())) / (area * 3),
    }


class Pair:
    """Frame acquisition is serialized with the player. Pixel processing runs outside the editor lock."""

    def __init__(self, size, before, after, mode, report, *, rect=None):
        self.rect = rect
        self.size, self.before, self.after, self.mode, self.report = size, before, after, mode, report

    def render(self):
        from PIL import Image

        a = thumbnails.frame(self.before, self.size)
        b = thumbnails.frame(self.after, self.size)
        if self.rect is not None:
            x, y, w, h = self.rect
            bounds = x, y, x + w, y + h
            a, b = a.crop(bounds), b.crop(bounds)
        delta, stats = changed_pixels(a, b)
        value = {
            **self.report,
            "width": a.width,
            "height": a.height,
            "difference": stats,
            "beforeSha256": hash_rgb(a),
            "afterSha256": hash_rgb(b),
        }
        if self.mode == "none":
            return value
        if self.mode == "pair":
            image = Image.new("RGB", (a.width * 2, a.height))
            image.paste(a)
            image.paste(b, (a.width, 0))
        elif self.mode == "difference":
            image = delta.point([0 if n <= THRESHOLD else min(255, n * 4) for n in range(256)] * 3)
        else:
            image = a if self.mode == "before" else b
        value.update(image=self.mode, imageWidth=image.width, imageHeight=image.height, png=thumbnails.encode(image))
        return value
