"""On-demand local installation checks shared by the desktop packager and Hub."""
from __future__ import annotations

import re
import time

from toolchain.build.identity import CMAKE_FILES
from toolchain.build import web_sdk
from toolchain.build.toolchain import SDK_VERSION
from toolchain.workspace import locations, workspace
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, VERSION, read_object

PACKAGE_TOOLS = ".local/tools"
STUDIO_SOURCE_LAUNCHER = "scripts/Studio.cmd"


def studio_launcher(root):
    """Only a standalone installation places the shortcut beside its receipt."""
    return root / ("Studio.cmd" if (root / "Studio.json").is_file() else STUDIO_SOURCE_LAUNCHER)


def packaged_studio_launcher(source: bytes) -> bytes:
    """Relocate the source shortcut to the engine root when assembling the component."""
    entry = rb'"%~dp0..\ifscape.py"'
    if source.count(entry) != 1:
        raise ValueError("Unexpected Studio launcher entry point")
    return source.replace(entry, b'"%~dp0ifscape.py"').replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def core_files():
    """Fixed, installation-relative inputs. Never follow a receipt to other roots."""
    modules = {
        "apps": (),
        "apps/cli": ("app", "commands", "hub", "studio"),
        "toolchain": ("paths",),
        "toolchain/assets": (
            "art",
            "blender",
            "blender_export",
            "capture",
            "gltf",
            "ibl",
            "iblfile",
            "materials",
            "mesh",
            "models",
            "panorama",
            "preflight",
            "preflight_data",
            "retarget",
            "retarget_io",
            "retarget_pose",
            "route",
            "surface",
            "texture",
        ),
        "toolchain/build": ("build", "font_atlas", "identity", "package", "toolchain", "web_sdk"),
        "toolchain/inspection": (
            "compare",
            "cues",
            "feedback",
            "intervals",
            "motion",
            "navigation",
            "replay",
            "study",
            "study_view",
            "timing",
        ),
        "toolchain/projects": ("project", "soundbank", "validate"),
        "toolchain/sessions": ("live", "live_status", "runner", "sessions", "web", "web_preview", "windows_process"),
        "toolchain/workspace": ("installation", "inventory", "locations", "recent", "storage", "workspace"),
    }
    return (
        "Ifscape.exe",
        "Ifscape.Cli.exe",
        "README.md",
        "Runtime/python.exe",
        "Runtime/python314.dll",
        web_sdk.BINDING,
        "Engine/toolchain/build/emsdk-python.cmd",
        "Engine/toolchain/inspection/study.html",
        "Engine/Studio.json",
        "Engine/ifscape.py",
        *(f"Engine/{name}" for name in CMAKE_FILES),
        "Engine/apps/hub/branding/ifscape.ico",
        *(f"Engine/{folder}/{name}.py" for folder, names in modules.items() for name in ("__init__", *names)),
        *(
            f"Engine/templates/{template}/{asset}"
            for template in ("basic2d", "basic3d")
            for asset in ("game.json", "assets/scripts/main.lua", "scenes/main.json", "tests/initial.json")
        ),
        *(f"Engine/templates/{template}/game.json" for template in ("2d", "3d", "lua", "platformer", "thirdperson")),
        *(
            f"Engine/templates/thirdperson/{asset}"
            for asset in (
                "assets/scripts/main.lua",
                "assets/scripts/pilot.lua",
                "assets/scripts/course.lua",
                "assets/scripts/hud.lua",
                "assets/models/courier.glb",
                "assets/sound/harbour.wav",
                "scenes/main.json",
                "tests/finish.json",
                "art/bake.py",
            )
        ),
    )


def _studio_files(doc):
    # Only the verified Studio component can expand the fixed list. Its
    # release files all use simple portable names in known component roots.
    items = doc.get("files")
    if (doc.get("version") != VERSION or doc.get("component") != "Studio" or not isinstance(items, dict) or
            not {"Studio.cmd", "apps/studio/service.py", "apps/studio/frontend/index.html"} <= items.keys()):
        raise Problem("invalid_installation", "工作台清单不完整。请核对同一提交的工作包。")
    for name in items:
        if name != "Studio.cmd" and not re.fullmatch(
                r"apps/studio/(?:(?:frontend|tests)/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:md|py|json|css|js|svg|html)", name):
            raise Problem("invalid_installation", "工作台清单包含未识别的条目。请核对原包。")
    return {"Engine/" + name: digest for name, digest in items.items()}


def verify():
    start = time.monotonic()
    home = locations.home()
    guard = workspace.policy().guard_project
    manifest = guard(home / "package.json")
    if not manifest.is_file():
        raise Problem("no_installation", "未找到安装清单。请在工作包中使用随附的 Ifscape.Cli.exe。")
    package = read_object(manifest)
    files = package.get("sha256")
    if (package.get("version") != VERSION or package.get("emsdk") != SDK_VERSION or
            not isinstance(files, dict) or not isinstance(package.get("revision"), str) or
            not re.fullmatch("[a-f0-9]{40}", package["revision"])):
        raise Problem("invalid_installation", "版本或安装清单不匹配。请在新目录中核对原包。")

    failures = {}
    checked = 0

    def check(name, expected):
        nonlocal checked
        try:
            file = guard(home / name)
            if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
                failures[name] = "missing_digest"
            elif not file.is_file():
                failures[name] = "missing"
            elif sha256(file) != expected:
                failures[name] = "changed"
            else:
                checked += 1
        except (OSError, Problem):
            failures[name] = "unavailable"

    for name in core_files():
        check(name, files.get(name))
    component = "Engine/Studio.json"
    if component not in failures:
        for name, digest in _studio_files(read_object(guard(home / component))).items():
            check(name, digest)
    if failures:
        raise Problem("installation_changed", f"有 {len(failures)} 个安装项目未通过校验。保留本地改动，在新目录核对同版工作包。",
                      checked=checked, failures=failures, reason="\n".join(list(failures)[:12]))
    try:
        sdk, mode = web_sdk.installed(home, files)
    except (OSError, ValueError, Problem) as error:
        raise Problem("invalid_web_sdk", f"Web SDK 校验未通过。{error}") from error
    return {"revision": package["revision"], "checked": checked + len(web_sdk.REQUIRED),
            "webSDK": {"mode": mode, "root": str(sdk), "version": SDK_VERSION, "checked": len(web_sdk.REQUIRED)}, "algorithm": "sha256",
            "elapsedMs": round((time.monotonic() - start) * 1000),
            "scope": "工作包、Studio 和 Web SDK 关键文件。未校验全部依赖、系统组件或外置工程。"}
