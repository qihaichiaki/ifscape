"""One set of Windows resources for linked games and portable Lua players."""

from __future__ import annotations

import ctypes
import struct

from toolchain.projects.project import Problem, ROOT, VERSION, parse_object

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
    title = project.game.get("title")
    if not isinstance(title, str) or not title.strip() or "\0" in title:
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
    remaining = len(data) - start
    for index in range(count):
        at = 6 + index * 16
        size, offset = struct.unpack_from("<II", data, at + 8)
        remaining -= size
        if offset < start or size < 12 or offset + size > len(data) or remaining < 0:
            raise error
        group.extend(data[at : at + 12])
        group.extend(struct.pack("<H", index + 1))
        images.append(data[offset : offset + size])
    return group, images


def _record(kind, key, payload, flags, language=LANGUAGE):
    # Win32 .res records use ordinal types and either ordinal or UTF-16 names.
    # Both the fixed header fields and the next record begin on DWORD boundaries.
    name = struct.pack("<HH", 0xFFFF, key) if isinstance(key, int) else _text(key)
    name += b"\0" * (-len(name) % 4)
    header = struct.pack("<IIHH", len(payload), 28 + len(name), 0xFFFF, kind)
    attributes = struct.pack("<IHHII", 0, flags, language, 0, 0)
    return header + name + attributes + payload + b"\0" * (-len(payload) % 4)


def link_resource(project, icon):
    """Emit the null header, icon images, GLFW group and VS_VERSION_INFO as one linker input."""
    group, images = icons(icon)
    records = [_record(0, 0, b"", 0, 0)]
    records.extend(_record(3, index, data, 0x1010) for index, data in enumerate(images, 1))
    records.append(_record(14, "GLFW_ICON", group, 0x1030))
    records.append(_record(16, 1, version_info(project), 0x30))
    return b"".join(records)


def stage(project, build, versions):
    """Bind metadata to staged inputs. A byte-identical resource must not trigger the linker."""
    from toolchain.build import identity
    from toolchain.build.build import check_output, replace_output
    from toolchain.build.lua_players import ICON

    resources = versions["resources"]
    data = build / "bin/data"

    def read(name):
        path = data / name
        if check_output(path) and path.resolve() == path:
            content = path.read_bytes()
            if identity.digest(content) == resources[name]:
                return content
        raise Problem("stale_build", f"构建期间 {name} 发生变化，请重试。")

    if parse_object(read("game.json"), "game.json") != project.game:
        raise Problem("stale_build", "构建期间 game.json 发生变化，请重试。")
    custom = "assets/icon.ico"
    icon = read(custom) if custom in resources else (ROOT / ICON).read_bytes()
    payload = link_resource(project, icon)
    target = build / "ifscape-player.res"
    info = check_output(target)
    if info and info.st_size == len(payload) and target.read_bytes() == payload:
        return False
    replace_output(target, payload)
    return True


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
