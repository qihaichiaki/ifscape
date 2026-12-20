"""Prepare local playgrounds from trusted sources. Never edit or move the supplied projects."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from toolchain.workspace import locations
from toolchain.inspection.feedback import SUFFIX
from toolchain.build.identity import identify, fingerprint
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, Project, VERSION, read_object


def require(value, message):
    if not value:
        raise ValueError(message)


def copy_game(source, dest, *, documents=False):
    """Copy playable source only, regardless of where the user keeps finished ZIPs or records."""
    source = Project.load(str(source))
    require(not locations.linked(dest), "Do not use a linked destination")
    dest = dest.resolve()
    locations.protect_generated(dest)
    require(not dest.exists() and not locations.linked(dest) and not dest.is_relative_to(source.path),
            "Choose a new working directory separate from the source")
    names = ["game.json", "assets", "scenes", "src", "tests"]
    if documents:
        names.extend(["README.md", "PLAY.md", "LICENSE", "LICENSE.txt", "LICENSE.md", "NOTICE.txt"])
    entries = [source.path / name for name in names if (source.path / name).exists()]
    locations.protect_generated(*entries)
    for path in entries:
        locations.check_tree(path)
        for p in [path, *path.rglob("*")]:
            require(p.name.casefold() not in {"feedback", "userdata", ".ifscape.local.json", ".ifscape-engine.json"}
                    and not p.name.casefold().endswith((".iffeedback", SUFFIX)), "Unexpected local data under " + str(path))
    dest.mkdir(parents=True)
    for path in entries:
        if path.is_dir():
            shutil.copytree(path, dest / path.name)
        else:
            shutil.copy2(path, dest / path.name)
    copy = Project.load(str(dest))
    require(identify(source) == identify(copy), "Content changed while copying " + source.id)
    return copy


def launcher(dest, name, game, ref=None):
    # Only the local starter knows how to reach this installation. No machine
    # path is added to a game, a portable component, a manifest or a packet.
    entry = dest/"Open.py"
    if not entry.exists():
        try:
            path = os.path.relpath(ROOT / "ifscape.py", dest)
        except ValueError:  # Another drive
            path = str(ROOT / "ifscape.py")
        program = ("import runpy, sys\nfrom pathlib import Path\n"
                   f"engine = (Path(__file__).resolve().parent / {path!r}).resolve()\n"
                   "sys.path.insert(0, str(engine.parent))\n"
                   "runpy.run_path(str(engine), run_name='__main__')\n")
        locations.install_bytes(entry, program.encode("utf-8"))
    lines = ["@echo off", "setlocal DisableDelayedExpansion"]
    folder = f"%~dp0{game}\\"
    options = ""
    if ref:
        lines.append(f'set "IFSCAPE_HOME={folder}demo"')
        options = f' --target web --feedback {ref} --proposal "{folder}proposal"'
    target = folder + ("original" if ref else "edit")
    lines.extend([f'python -B -X utf8 "%~dp0Open.py" studio open "{target}"{options} %*',
                  'set "status=%errorlevel%"', 'if not "%status%"=="0" if "%~1"=="" pause', "exit /b %status%", ""])
    locations.install_bytes(dest/(name+".cmd"), "\r\n".join(lines).encode("ascii"))


def demonstration(work, reports, key, dest):
    # This mode accepts only this project's synthetic two-packet exercise,
    # never a library export or a user decision.
    author = read_object(reports/key/"author.json")
    handoff = read_object(reports/key/"handoff.json")
    ref, revision = author["id"], handoff["revision"]
    require(author["version"] == VERSION and author["simulated"] is True and ref == handoff["id"]
            and re.fullmatch(r"fb-[a-f0-9]{24}", ref) and re.fullmatch(r"rv-[a-f0-9]{24}", revision),
            "Expected a simulated handoff for this build")
    game = copy_game(work/key/"original", dest/"original")
    proposed = copy_game(work/key/"proposal", dest/"proposal")
    folder = work/key/"local/userdata/feedback"
    (dest/"demo").mkdir()
    env = dict(os.environ, IFSCAPE_HOME=str(dest/"demo"))
    for suffix, project in (("", game), ("."+revision, proposed)):
        file = folder / (ref+suffix+SUFFIX)
        require(not locations.linked(file), "Expected an ordinary local sample")
        item = read_object(file)
        require(item["id"] == ref and item["project"] == game.id and item["note"].startswith("模拟意见")
                and item["note"] == handoff["note"] and "decision" not in item
                and item["versions"] == identify(game) and fingerprint(item["versions"]) == author["stamp"],
                "Unrelated packet or changed project")
        if suffix:
            require(sha256(file) == handoff["sha256"] and item["revision"]["id"] == revision
                    and item["revision"]["versions"] == identify(project), "Unexpected proposal")
        else:
            require("revision" not in item, "An original packet is required")
        result = subprocess.run([sys.executable, "-B", ROOT/"ifscape.py", "feedback", "import", file, "--json"],
                                env=env, cwd=ROOT, encoding="utf8", capture_output=True)
        require(result.returncode == 0, result.stderr[-500:] + result.stdout[-500:])
    return ref


def create(args):
    dest = args.dest.resolve()
    locations.protect_generated(dest)
    require(not dest.exists() and not locations.linked(args.dest), "Choose a new playground directory")
    require(bool(args.work) == bool(args.reports), "Provide both the synthetic handoff and its measured reports")
    instructions = [
        f"# 若境 Studio v{VERSION} · 本机试玩\n",
        "在下面的编辑副本里试玩或修改。默认编译 Windows 玩家，双工程复验使用 Web。请保留终端窗口。",
        "F5 运行，F6 暂停，F7 单步，F8 回看，Shift + F5 停止。在独立游戏窗口或 Web 游戏视口操作。",
        "编辑副本沿用本机引擎的设置。通过「设置 → 文件位置」查看存档和反馈目录。\n",
    ]
    for key, label, path, text in [
        ("skyway", "Skyway", args.skyway, "云笺驿站　按住右方向键穿过风环。暂停后把检查器「玩法参数」里的速度从 240 改到 276，按 Enter 预览，再点「重播上次输入」比较飞邮艇的位置。"),
        ("ash", "Dragon", args.ash, "灰烬长桥　用 W 靠近钟，按 E 敲钟。等古龙睁眼，按 S 后退再走近。按 F8 暂停，用时间轴回到眼缝刚亮的那一刻。")]:
        if path is None:
            continue
        project = copy_game(path, dest/label/"edit", documents=True)
        launcher(dest, label, label)
        instructions.extend([f"## [{label}.cmd]({label}.cmd) · {project.game['title']}\n", text,
                             f"可写副本在 `{label}/edit`。\n"])
        if args.work:
            ref = demonstration(args.work.resolve(), args.reports.resolve(), key, dest/label)
            launcher(dest, "Compare-"+label, label, ref)
            detail = ("点「事件对齐」，选 102 → 110 步的投递事件。再点「事件对齐」里的「恢复原始时序」，听两边的提示音。" if key == "skyway" else
                      "点「变化开始」，再点视口右上角的放大镜两次，放大到 4× 看眼缝。按左右方向键逐步看第 438 至 445 步。")
            instructions.extend([f"[Compare-{label}.cmd](Compare-{label}.cmd) 直接打开模拟提案 {ref}。{detail}",
                "按空格播放或暂停。打开时间轴的循环并选择播放速度 0.25×，切换顶部原版和提案试听。",
                f"该入口单独使用 `{label}/demo` 作为本地根目录。练习意见与决定只保存在其 userdata 下。",
                "保持 original 和 proposal 两个对照目录不变。模拟意见与真实反馈分开，不代表用户决定。\n"])
    instructions.append("移动若境目录后需要重新指定启动脚本中的引擎位置。只打开可信工程。")
    locations.install_bytes(dest/"README.md", ("\n".join(instructions)+"\n").encode("utf-8"))
    print(dest/"README.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--skyway", type=Path, default=ROOT/"examples/skyway")
    parser.add_argument("--ash", type=Path, help="A trusted copy of the VesperfallPassage-Review01 game")
    parser.add_argument("--work", type=Path, help="Optional apps/studio/tests/handoff.py --work directory")
    parser.add_argument("--reports", type=Path, help="Matching synthetic handoff report directory")
    try:
        create(parser.parse_args())
    except (Problem, ValueError, OSError) as error:
        parser.error(str(error))
