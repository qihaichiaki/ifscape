"""Run the real native or browser host and retain its structured evidence."""

from __future__ import annotations

import base64
import binascii
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import zlib

from toolchain.build.content import sha256
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json
from toolchain.inspection.replay import capture_name, graphics_device, needs_render


def _native(exe: Path, script: dict, temp: Path, render: bool, timeout: int) -> dict:
    source, report = temp / "replay.json", temp / "result.json"
    write_json(source, script)
    command = [str(exe), "--script", str(source), "--report", str(report), "--out", str(temp)]
    if not render:
        command.append("--headless")
    try:
        result = subprocess.run(command, cwd=exe.parent, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise Problem("runtime_timeout", f"Simulation exceeded {timeout} seconds.") from exc
    if not report.is_file():
        log = (result.stdout + result.stderr).decode("utf-8", "replace")
        raise Problem("no_report", f"Player exited with code {result.returncode} without a report.", log=log[-4000:])
    data = read_object(report)
    data["exitCode"] = result.returncode
    if result.returncode and data.get("ok") is True:
        data["ok"] = False
        data.setdefault("errors", []).append(f"Player exited with code {result.returncode}")
    return data


def png_size(data: bytes) -> tuple[int, int]:
    """Reject partial captures, bad signatures or damaged chunks without a Pillow dependency."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 33 and data[12:16] == b"IHDR":
        width, height = struct.unpack_from(">II", data, 16)
        cursor, has_image = 8, False
        while cursor + 12 <= len(data):
            size, kind = struct.unpack_from(">I4s", data, cursor)
            end = cursor + size + 8
            if end + 4 > len(data) or zlib.crc32(data[cursor + 4:end]) != struct.unpack_from(">I", data, end)[0]:
                break
            has_image |= kind == b"IDAT" and size > 0
            if kind == b"IEND" and has_image and width and height:
                return width, height
            cursor = end + 4
    raise Problem("invalid_png", "Renderer did not produce a complete PNG.")


def _store_capture(item: dict, temp: Path, dest: Path, platform: str):
    if platform == "web":
        uri = item.pop("dataUrl", "")
        prefix = "data:image/png;base64,"
        if not isinstance(uri, str) or not uri.startswith(prefix):
            raise Problem("missing_capture", f"Missing browser PNG for {item['name']}.")
        try:
            data = base64.b64decode(uri[len(prefix):], validate=True)
        except binascii.Error as exc:
            raise Problem("invalid_capture", f"Bad browser PNG for {item['name']}.") from exc
    else:
        file = temp / (item["name"] + ".png")
        if not file.is_file():
            raise Problem("missing_capture", f"Missing native PNG for {item['name']}.")
        data = file.read_bytes()
    width, height = png_size(data)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    item.update(file=str(dest), width=width, height=height, bytes=len(data), sha256=sha256(dest))


def capture_paths(script, out: Path, screenshot: Path | None = None):
    names = [step["name"] for step in script["steps"] if step["op"] == "capture"]
    if not all(map(capture_name, names)) or len(set(n.casefold() for n in names)) != len(names):
        raise Problem("bad_capture", "Use unique, portable capture names.")
    paths = [out / (name + ".png") for name in names]
    if screenshot and paths:
        paths[-1] = screenshot
    return dict(zip(names, paths))


def check_outputs(paths, inputs=()):
    """Check all final destinations, including aliases, before the first write."""
    used = {}
    sources = list(inputs)
    for index, path in enumerate([*sources, *paths]):
        target = path.resolve()
        key = str(target).casefold()
        other = used.get(key)
        if target.exists():
            info = target.stat()
            if not target.is_file():
                raise Problem("bad_output", f"Expected a file path: {path}")
            if info.st_nlink > 1 and index >= len(sources):
                raise Problem("overlap", f"Refusing to overwrite a hard-linked output: {path}", file=str(path))
        if other is not None and index >= len(sources):
            raise Problem("overlap", "Output paths overlap. Choose distinct --out, --report and replay files.",
                          file=str(path), conflictsWith=str(other))
        used[key] = path
    for path in paths:
        for parent in path.resolve().parents:
            if str(parent).casefold() in used:
                raise Problem("overlap", f"Output directory would also be a file: {parent}")


def _store_wave(source: Path, out: Path, mix: dict) -> None:
    """Accept only a whole native mix with exactly 800 stereo frames per simulation tick."""
    frames = mix.get("mixedFrames") if isinstance(mix, dict) else None
    if (type(frames) is not int or not 0 < frames <= (2**32 - 37) // 4
            or type(mix.get("ticks")) is not int or mix["ticks"] * 800 != frames
            or mix.get("sampleRate") != 48000 or not source.is_file() or source.is_symlink()):
        raise Problem("bad_wave", "Missing native audio capture. Rebuild the player and advance at least one tick.")
    size = 4 * frames
    expected = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 36 + size, b"WAVEfmt ", 16,
                           1, 2, 48000, 192000, 4, 16, b"data", size)
    with source.open("rb") as pcm:
        if source.stat().st_size != size + 44 or pcm.read(44) != expected:
            raise Problem("bad_wave", "WAV header or duration differs from the measured replay mix.")
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as target:
            target.write(expected)
            shutil.copyfileobj(pcm, target, length=256 * 1024)


def _renderer_report(project, platform, script, render, data):
    if platform == "web" or not render:
        data["host"] = "webgl2" if platform == "web" else "headless"
        return
    device = graphics_device(data.get("final"))
    if device:
        data["device"] = device
    actual = device.get("path")
    data["host"] = {"gl43": "opengl", "d3d12": "d3d12"}.get(actual, "windows")
    configured = project.game.get("player")
    default = configured.get("windowsRenderer") if isinstance(configured, dict) else None
    requested = script.get("windowsRenderer", default)
    if data["ok"] and requested == "d3d12" and actual != "d3d12":
        raise Problem(
            "renderer_mismatch",
            "显式选择了 Direct3D 12，玩家未报告该设备。请使用匹配版本的播放器重新构建，去掉 --no-build 后重试。",
            requested=requested,
            device=device,
        )


def execute(
    project: Project,
    platform: str,
    binary: Path,
    script: dict,
    out: Path,
    *,
    timeout: int,
    render: bool,
    screenshot: Path | None = None,
    wav: Path | None = None,
    surface_sink=None,
    surface_pixels=(),
) -> dict:
    render = render or needs_render(script)
    targets = capture_paths(script, out, screenshot)
    if surface_sink is not None:
        if platform != "windows" or script.get("windowsRenderer") != "d3d12":
            raise Problem("bad_surfaces", "Surface inspection requires the Windows Direct3D 12 dev player.")
        script = dict(
            script,
            steps=[dict(s, _surfaces=list(surface_pixels)) if s["op"] == "capture" else s for s in script["steps"]],
        )
    if wav is not None:
        if platform != "windows" or not script.get("mixAudio"):
            raise Problem("bad_wave", "WAV capture requires the Windows offline mixer.")
        script = dict(script, _wave=True)
    check_outputs(targets.values())
    requested = list(targets)
    with tempfile.TemporaryDirectory(prefix="ifscape-run-", dir=scratch_dir()) as temporary:
        temp = Path(temporary)
        start = time.perf_counter()
        if platform == "web":
            from toolchain.sessions import web

            for key in ("width", "height"):
                if type(project.game.get(key)) is not int or not 1 <= project.game[key] <= 16384:
                    raise Problem("invalid_resolution", f"game.json {key} must be an integer in 1..16384.")
            data = web.replay(binary, script, project.game["width"], project.game["height"], timeout)
        else:
            data = _native(binary / (project.id + ".exe"), script, temp, render, timeout)
        data["elapsedMs"] = round((time.perf_counter() - start) * 1000, 3)
        if not isinstance(data.get("ok"), bool) or (data["ok"] and not isinstance(data.get("final"), dict)):
            raise Problem("invalid_report", "Expected an engine report with ok and final.")
        _renderer_report(project, platform, script, render, data)
        captures = data.get("captures", [])
        if not isinstance(captures, list) or not all(isinstance(c, dict) and capture_name(c.get("name")) for c in captures):
            raise Problem("invalid_report", "Invalid captures array.")
        if [c["name"] for c in captures] != (requested if data["ok"] else requested[:len(captures)]):
            raise Problem("missing_capture", "Rendered capture list differs from requested captures.", requested=requested)
        for item in captures:
            _store_capture(item, temp, targets[item["name"]], platform)
            if surface_sink is not None:
                item["surfaces"] = surface_sink(item, temp)
        if wav is not None and (data["ok"] or data.get("waveComplete") is True):
            _store_wave(temp / "ifscape-mix.wav", wav, data.get("audioMix", {}))
        return data
