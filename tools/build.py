"""Reproducible out-of-source player build. Invoked by the CLI or directly."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from toolchain import ROOT, cmake
from cli.project import Project, Problem, VERSION, write_json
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


def needs_reconfigure(build: Path):
    """Only called after checking project/platform ownership and taking the build lock."""
    cache = build / "CMakeCache.txt"
    if not cache.is_file():
        return False
    stamp = build / ".ifscape-version"
    if not stamp.is_file() or stamp.read_text(encoding="utf-8").strip() != VERSION:
        return True
    for line in cache.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("CMAKE_HOME_DIRECTORY:INTERNAL="):
            return Path(line.split("=", 1)[1]).resolve() != ROOT
    return True


def same_bytes(left: Path, right: Path):
    # File size and mtime can both survive an asset replacement.
    if not right.is_file() or left.stat().st_size != right.stat().st_size:
        return False
    with left.open("rb") as a, right.open("rb") as b:
        while block := a.read(1024 * 1024):
            if block != b.read(len(block)):
                return False
        return not b.read(1)


def check_output(path: Path):
    if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
        raise ValueError(f"Linked build output: {path}")


def prune(data: Path, files: set[str]):
    # WindowsPath equality folds case, but Emscripten preserves the spelling
    # of each directory entry. Remove stale names *before* copying new ones.
    directories = {parent.as_posix() for name in files for parent in Path(name).parents}

    def visit(folder: Path):
        for path in folder.iterdir():
            check_output(path)
            name = path.relative_to(data).as_posix()
            if path.is_dir():
                visit(path)
                if name not in directories:
                    path.rmdir()
            elif name not in files:
                path.unlink()
            elif path.stat().st_nlink > 1:
                raise ValueError(f"Hard-linked build output: {path}")

    if data.is_dir():
        visit(data)


def stage(project, build: Path, platform: str):
    binary = build / "bin"
    check_output(binary)
    binary.mkdir(exist_ok=True)
    data = (binary if platform=="windows" else build / "staging") / "data"
    check_output(data.parent)
    check_output(data)
    if not data.resolve().is_relative_to(build):
        raise ValueError("Invalid data directory")
    mapping = {"game.json":project.path/"game.json"}
    for root, prefix in [(project.path/"assets","assets"),(project.path/"scenes","scenes"),
                         (ROOT/"engine/assets","engine")]:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not any(p.startswith(".") or p=="__pycache__" for p in path.relative_to(root).parts):
                if not path.resolve().is_relative_to(root.resolve()):
                    raise ValueError(f"External resource link: {path}")
                mapping[prefix + "/" + path.relative_to(root).as_posix()] = path
    generated = {"engine/font.png", "engine/font.json"}
    prune(data, mapping.keys() | generated)
    for rel, source in mapping.items():
        dest = data / rel
        if not dest.resolve().is_relative_to(data):
            raise ValueError(f"Unsafe build output {rel}")
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not same_bytes(source, dest):
            shutil.copyfile(source,dest)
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
                name = file.relative_to(data).as_posix().encode()
                digest.update(len(name).to_bytes(8, "big"))
                digest.update(name)
                digest.update(file.stat().st_size.to_bytes(8, "big"))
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
        refresh = needs_reconfigure(build)
        pending = build / ".ifscape-incomplete"
        pending.write_text(f"pid={os.getpid()}\n", encoding="ascii")
        stage(project,build,args.platform)
        tests = args.tests and args.platform=="windows"
        cmake(build,args.platform,[
            "-DIFSCAPE_PROJECT="+project.path.as_posix(),
            "-DIFSCAPE_PROBE_ONLY=OFF",
            "-DIFSCAPE_TESTS="+("ON" if tests else "OFF"),
        ],args.jobs, fresh=refresh)
        if tests:
            subprocess.run([str(build/"core_tests.exe")],check=True)
        write_changed(build / ".ifscape-version", VERSION + "\n")
        pending.unlink()
    print(json.dumps({"ok":True,"id":project.id,"platform":args.platform,"bin":str(build/"bin")}))


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,Problem,subprocess.CalledProcessError,KeyError) as error:
        print(f"Ifscape build failed: {error}",file=sys.stderr)
        sys.exit(1)
