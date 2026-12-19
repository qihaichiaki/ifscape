"""Exercise desktop borderless mode and player-initiated screenshots without global input."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import native, browser, require
from toolchain.projects.project import Project, build, write_json
from PIL import Image


def window(pid):
    user = ctypes.WinDLL("user32", use_last_error=True)
    # Match GLFW's physical-pixel coordinates on scaled displays. This applies
    # to the test's own thread only, and never changes display settings.
    user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    found = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(128)
            user.GetWindowTextW(wintypes.HWND(hwnd), title, len(title))
            if title.value == "Ifscape player keys":
                found.append(wintypes.HWND(hwnd))
        return True
    user.EnumWindows(visit, 0)
    require(len(found)==1, "No unique player window")
    handle = found[0]
    require(not user.IsWindowVisible(handle), "Expected a hidden test player")

    def press(key):
        scan = user.MapVirtualKeyW(key, 0)<<16
        require(user.PostMessageW(handle, 0x100, key, scan|1), "keydown")
        require(user.PostMessageW(handle, 0x101, key, scan|0xc0000001), "keyup")

    def read():
        rect = wintypes.RECT()
        user.GetClientRect(handle, ctypes.byref(rect))
        return bool(user.GetWindowLongW(handle,-16)&0xc00000), rect.right, rect.bottom
    return press, read


def until(probe):
    end = time.monotonic()+6
    while time.monotonic()<end:
        value = probe()
        if value:
            return value
        time.sleep(.03)
    raise AssertionError("Window operation did not complete")


def check_image(path):
    with Image.open(path) as photo:
        require(photo.format=="PNG" and photo.size==(640,360), photo.size)
        photo.load()
        require(photo.convert("RGB").getpixel((320,180))==(219,88,64), "Incorrect captured colour")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    root = args.work.resolve()/"phototest"
    dest = args.reports.resolve()
    dest.mkdir(parents=True,exist_ok=True)
    write_json(root/"game.json", dict(id="phototest",title="Ifscape player keys",width=640,height=360,
               scene="scenes/hall.json",script="assets/scripts/main.lua",
               player=dict(fullscreen=True,screenshots=True)))
    write_json(root/"scenes/hall.json", dict(name="hall",entities=[]))
    source = root/"assets/scripts/main.lua"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text('return {update=function(c) end, draw=function(c) c.rect(0,0,640,360,"#db5840") end}\n')
    project = Project.load(str(root))
    def player(platform):
        return build(project, platform, args.work.resolve()/platform, clean=False,no_build=False,
                     quiet=True,jobs=args.jobs)
    with native(player("windows")/"phototest.exe") as host:
        press, read = window(host.proc.pid)
        original = read()
        require(original==(True,640,360), original)
        folder = host.folder/"local/userdata/photos/phototest"
        result = host.send({"op":"tap", "key":"F10"}, {"op":"tap", "key":"F11"})
        require(result["ok"] and not folder.exists() and read()==original,result["errors"])
        press(0x7a)
        wide = until(lambda: read() if not read()[0] and read()[1]>640 else None)
        press(0x7a)
        until(lambda: read()==original)
        press(0x79)
        photo = until(lambda: next((p for p in folder.glob("*.png") if p.stat().st_size),None))
        check_image(photo)
        (dest/"windows.png").write_bytes(photo.read_bytes())
    with browser(player("web"),size=(640,360)) as host:
        require(host.send({"op":"step","frames":1})["ok"], "Web startup")
        with host.page.expect_download(timeout=6000) as request:
            host.page.keyboard.press("F10")
        request.value.save_as(dest/"web.png")
        require(request.value.suggested_filename.startswith("phototest-"),request.value.suggested_filename)
        check_image(dest/"web.png")
    print(json.dumps(dict(ok=True,original=original,borderless=wide)))


if __name__=="__main__":
    main()
