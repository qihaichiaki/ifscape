"""Check actual Windows shell data in a disposable, built game."""

import ctypes as ct

from tests.support.host import require
from toolchain.build.lua_players import ICON
from toolchain.build.windows_resources import icons
from toolchain.projects.project import VERSION, read_object


def check_metadata(executable, folder, engine):
    game = read_object(folder / "game.json")
    fields = {
        "ProductName": game["title"],
        "FileDescription": game["title"],
        "OriginalFilename": game["id"] + ".exe",
        "InternalName": game["id"],
        "FileVersion": VERSION,
        "ProductVersion": VERSION,
    }
    version = ct.WinDLL("version.dll")
    size = version.GetFileVersionInfoSizeW(str(executable), None)
    require(size > 0, f"Missing player metadata in {executable}")
    block = ct.create_string_buffer(size)
    require(version.GetFileVersionInfoW(str(executable), 0, size, block), "Unreadable player metadata")
    for name, expected in fields.items():
        key = "\\StringFileInfo\\040904b0\\" + name
        value = ct.c_wchar_p()
        length = ct.c_uint()
        require(version.VerQueryValueW(block, key, ct.byref(value), ct.byref(length)), f"Missing {name}")
        require(value.value == expected, f"Wrong {name} in {executable}: {value.value!r} != {expected!r}")

    icon = folder / "assets/icon.ico"
    group, images = icons((icon if icon.exists() else engine / ICON).read_bytes())
    api = ct.WinDLL("kernel32")
    api.LoadLibraryExW.restype = api.FindResourceW.restype = api.LoadResource.restype = api.LockResource.restype = (
        ct.c_void_p
    )
    module = ct.c_void_p(api.LoadLibraryExW(str(executable), 0, 2))  # LOAD_LIBRARY_AS_DATAFILE
    require(module, f"Cannot inspect {executable}")
    try:
        for kind, key, payload in [(14, "GLFW_ICON", group), *((3, i, image) for i, image in enumerate(images, 1))]:
            resource = ct.c_void_p(api.FindResourceW(module, key, kind))
            require(resource, f"Missing icon {key}")
            address = api.LockResource(ct.c_void_p(api.LoadResource(module, resource)))
            require(
                address and ct.string_at(address, api.SizeofResource(module, resource)) == payload, f"Wrong icon {key}"
            )
    finally:
        api.FreeLibrary(module)
