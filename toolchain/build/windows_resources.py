"""Personalize the package's unsigned Lua host with Windows resource APIs."""

from __future__ import annotations

import ctypes
import struct

from toolchain.projects.project import Problem, VERSION

LANGUAGE = 0x409  # engine/src/platform/application.rc.in


def _text(value):
    return (value + "\0").encode("utf-16le")


def _field(name, value=b"", *children, text=False):
    # VS_VERSIONINFO measures text in UTF-16 code units, binary values in
    # bytes. Values and child structures start on DWORD boundaries.
    data = bytearray(6) + _text(name)
    for item in (value, *children):
        data.extend(b"\0" * (-len(data) % 4))
        data.extend(item)
    if len(data) > 65535:
        raise Problem("invalid_title", "作品名过长，无法写入 Windows 文件属性。")
    struct.pack_into("<HHH", data, 0, len(data), len(value) // (2 if text else 1), int(text))
    return data


def version_info(project):
    title = project.game["title"]
    if not isinstance(title, str) or "\0" in title:
        raise Problem("invalid_title", "请检查 game.json 的 title。")
    values = {
        "FileDescription": title,
        "FileVersion": VERSION,
        "InternalName": project.id,
        "OriginalFilename": project.id + ".exe",
        "ProductName": title,
        "ProductVersion": VERSION,
    }
    strings = [_field(key, _text(value), text=True) for key, value in values.items()]
    table = _field("040904b0", b"", *strings, text=True)
    translation = _field("Translation", struct.pack("<HH", LANGUAGE, 1200))
    major, minor, patch = map(int, VERSION.split("."))
    ms, ls = major << 16 | minor, patch << 16
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, ms, ls, ms, ls, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    return _field(
        "VS_VERSION_INFO",
        fixed,
        _field("StringFileInfo", b"", table, text=True),
        _field("VarFileInfo", b"", translation, text=True),
    )


def icons(data):
    # A group icon stores RT_ICON identifiers in place of ICO image offsets.
    error = Problem("invalid_icon", "请检查 assets/icon.ico，使用包含完整图像的 Windows 图标。")
    if len(data) < 6:
        raise error
    reserved, kind, count = struct.unpack_from("<HHH", data)
    start = 6 + count * 16
    if reserved or kind != 1 or count == 0 or len(data) < start:
        raise error
    group, images = bytearray(data[:6]), []
    for index in range(count):
        at = 6 + index * 16
        size, offset = struct.unpack_from("<II", data, at + 8)
        if offset < start or size < 12 or offset + size > len(data):
            raise error
        group.extend(data[at : at + 12])
        group.extend(struct.pack("<H", index + 1))
        images.append(data[offset : offset + size])
    return group, images


def personalize(path, project, icon, default_icon):
    """Update a private, checksum-verified copy only. The template stays reusable."""
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer, word, dword, flag = ctypes.c_void_p, ctypes.c_ushort, ctypes.c_uint32, ctypes.c_int
    begin, update, finish = api.BeginUpdateResourceW, api.UpdateResourceW, api.EndUpdateResourceW
    begin.argtypes, begin.restype = (ctypes.c_wchar_p, flag), pointer
    update.argtypes, update.restype = (pointer, pointer, pointer, word, pointer, dword), flag
    finish.argtypes, finish.restype = (pointer, flag), flag
    handle = begin(str(path), False)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    def write(kind, name, value):
        data = bytes(value) if value else None
        if not update(handle, kind, name, LANGUAGE, data, len(value)):
            raise ctypes.WinError(ctypes.get_last_error())

    try:
        write(16, 1, version_info(project))
        if icon:
            group, images = icons(icon.read_bytes())
            _, previous = icons(default_icon.read_bytes())
            for index in range(max(len(previous), len(images))):
                write(3, index + 1, images[index] if index < len(images) else b"")
            write(14, ctypes.c_wchar_p("GLFW_ICON"), group)
    except BaseException:
        finish(handle, True)
        raise
    if not finish(handle, False):
        raise ctypes.WinError(ctypes.get_last_error())
