"""Generate project-local presentation files without modifying source artwork."""

from __future__ import annotations

import base64
from io import BytesIO
import sys

from toolchain.build.identity import digest
from toolchain.paths import TOOLS
from toolchain.projects.player_store import ICON, read
from toolchain.projects.project import Problem, ROOT


def _pillow():
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise Problem("missing_tools", "工程图片需要 Pillow。请运行 hub doctor 或修复工作包。") from exc
    return Image, ImageOps


def _picture(raw, name):
    Image, ImageOps = _pillow()

    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "ICO")) as image:
            if max(image.size) > 16384 or image.width * image.height > 32 * 1024**2:
                raise Problem("image_limit", "图片过大，长边上限为 16384 像素，总像素上限为 33,554,432。", file=name)
            if getattr(image, "n_frames", 1) > 1:
                raise Problem("invalid_image", "请选择一张静态图片。", file=name)
            source = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise Problem("invalid_image", "无法解码，请检查图片是否为完整的 PNG、JPEG 或 ICO。", file=name) from exc
    source.info.clear()  # Do not ship source paths, camera metadata or embedded comments.
    return source


def prepare(name, raw):
    Image, ImageOps = _pillow()

    source = _picture(raw, name)
    result = BytesIO()
    if name == ICON:
        from toolchain.build.windows_resources import icons

        canvas = Image.new("RGBA", (256, 256))
        size = tuple(max(1, round(n * 256 / max(source.size))) for n in source.size)
        fitted = source.resize(size, Image.Resampling.LANCZOS)
        canvas.paste(fitted, ((canvas.width - fitted.width) // 2, (canvas.height - fitted.height) // 2))
        sides = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
        canvas.save(result, format="ICO", sizes=[(n, n) for n in sides])
        icons(result.getvalue())
    else:
        cover = ImageOps.fit(source, (960, 540), method=Image.Resampling.LANCZOS)
        cover.save(result, format="PNG")
    return result.getvalue()


def description(name, raw, *, images):
    result = {"custom": raw is not None, "file": name}
    if raw is not None:
        result.update(bytes=len(raw), sha256=digest(raw))
    if images and (raw is not None or name == ICON):
        try:
            if raw is None:
                raw = read(ROOT / "apps/hub/branding/ifscape.ico")
            picture = _picture(raw, name)
            picture.thumbnail((64, 64) if name == ICON else (224, 126))
            data = BytesIO()
            picture.save(data, format="PNG")
            result["png"] = base64.b64encode(data.getvalue()).decode("ascii")
        except (OSError, Problem) as exc:
            result["warning"] = str(exc)
    return result
