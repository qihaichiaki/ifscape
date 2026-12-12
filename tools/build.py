"""Reproducible out-of-source player build. Invoked by the CLI or directly."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import filecmp
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from toolchain import ROOT, cmake
from cli.project import Project, Problem, write_json
from font_atlas import bake


@contextmanager
def build_lock(directory: Path):
    """Release on process exit, including interruption. Keep the lock outside --clean."""
    locks = ROOT / "build/.locks"
    locks.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(directory)))).hexdigest()
    with (locks / (key + ".lock")).open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError(f"Build already running at {directory}. Use a separate --build-dir.") from error
        yield


def own_build_dir(project, build: Path, platform: str, clean: bool):
    marker = build / ".ifscape-source.json"
    identity = {"project": str(project.path), "id":project.id, "platform":platform}
    if (build == ROOT or build in ROOT.parents or build == project.path or build in project.path.parents
            or build.is_relative_to(project.path / "assets") or build.is_relative_to(project.path / "scenes")
            or build.is_relative_to(project.path / "src") or (build / ".git").exists()):
        raise ValueError(f"Build directory overlaps source: {build}")
    if build.exists() and any(build.iterdir()):
        if not marker.is_file() or json.loads(marker.read_bytes()) != identity:
            raise ValueError(f"Unmarked or different project at {build}. Select an empty --build-dir.")
        if clean:
            # Only the caller-selected, resolved, matching generated directory may be removed.
            shutil.rmtree(build)
    build.mkdir(parents=True,exist_ok=True)
    if not marker.exists():
        write_json(marker,identity)


def write_changed(path: Path, data: str):
    if not path.exists() or path.read_text(encoding="utf-8") != data:
        path.write_text(data,encoding="utf-8",newline="\n")


def stage(project, build: Path, platform: str):
    binary = build / "bin"
    binary.mkdir(exist_ok=True)
    data = (binary if platform=="windows" else build / "staging") / "data"
    if not data.resolve().is_relative_to(build):
        raise ValueError("Invalid data directory")
    mapping = {Path("game.json"):project.path/"game.json"}
    for root, prefix in [(project.path/"assets","assets"),(project.path/"scenes","scenes"),
                         (ROOT/"engine/assets","engine")]:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not any(p.startswith(".") or p=="__pycache__" for p in path.relative_to(root).parts):
                if not path.resolve().is_relative_to(root.resolve()):
                    raise ValueError(f"External resource link: {path}")
                mapping[Path(prefix)/path.relative_to(root)] = path
    generated = {Path("engine/font.png"),Path("engine/font.json")}
    for rel, source in mapping.items():
        dest = data / rel
        if not dest.resolve().is_relative_to(data):
            raise ValueError(f"Unsafe build output {rel}")
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.is_file() or not filecmp.cmp(source,dest,shallow=False):
            shutil.copyfile(source,dest)
    for path in data.rglob("*"):
        rel = path.relative_to(data)
        if path.is_file() and rel not in mapping and rel not in generated:
            path.unlink()
    bake(project.path,data/"engine")
    if platform=="web":
        shell = (ROOT/"engine/web/index.html").read_text(encoding="utf-8")
        shell = shell.replace("@TITLE@",html.escape(project.game["title"]))
        for key in ("width","height"):
            shell = shell.replace("@"+key.upper()+"@",str(int(project.game[key])))
        write_changed(binary/"index.html",shell)
        # Depend on the full content digest. Deleted assets also trigger repackaging.
        digest = hashlib.sha256()
        for file in sorted(data.rglob("*")):
            if file.is_file():
                digest.update(file.relative_to(data).as_posix().encode())
                with file.open("rb") as source:
                    for chunk in iter(lambda:source.read(1024*1024),b""):
                        digest.update(chunk)
        write_changed(build/"data.sha256",digest.hexdigest()+"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",required=True)
    parser.add_argument("--platform",choices=("windows","web"),default="windows")
    parser.add_argument("--build-dir")
    parser.add_argument("--jobs",type=int,default=min(8,os.cpu_count() or 4))
    parser.add_argument("--clean",action="store_true")
    parser.add_argument("--tests",action="store_true",help="Also compile and run native tests")
    args = parser.parse_args()
    project = Project.load(args.project)
    build = project.build_dir(args.platform,args.build_dir)
    with build_lock(build):
        own_build_dir(project,build,args.platform,args.clean)
        pending = build / ".ifscape-incomplete"
        pending.write_text(f"pid={os.getpid()}\n", encoding="ascii")
        stage(project,build,args.platform)
        tests = args.tests and args.platform=="windows"
        cmake(build,args.platform,[
            "-DIFSCAPE_PROJECT="+project.path.as_posix(),
            "-DIFSCAPE_PROBE_ONLY=OFF",
            "-DIFSCAPE_TESTS="+("ON" if tests else "OFF"),
        ],args.jobs)
        if tests:
            subprocess.run([str(build/"core_tests.exe")],check=True)
        pending.unlink()
    print(json.dumps({"ok":True,"id":project.id,"platform":args.platform,"bin":str(build/"bin")}))


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,Problem,subprocess.CalledProcessError,KeyError) as error:
        print(f"Ifscape build failed: {error}",file=sys.stderr)
        sys.exit(1)
