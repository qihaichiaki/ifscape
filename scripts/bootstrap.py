"""Install optional tooling in the local tool directory. Runtime libraries are vendored."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain.paths import DEPENDENCIES, TOOLS
from toolchain.build import web_sdk
from toolchain.build.toolchain import ROOT,SDK,SDK_VERSION

REVISION="e68ea3dc5ca3eda4e2bba62359b033074e506925"
SDK_SHA256="479973d1176275cc74cb81049a953b3515805aaa2e50859065db29255f91c540"
BASE="https://storage.googleapis.com/webassembly/emscripten-releases-builds/"
WIN64={
    "node-v22.16.0-win-x64.zip":("deps/node-v22.16.0-win-x64.zip",37497627,
                                "c2d6eb9645ffaa3d95665a3cfad49ab206e3cac26099ec23f5d17738abd01c40"),
    "python-3.13.3-0-win-amd64.zip":("deps/python-3.13.3-0-win-amd64.zip",29736374,
                                    "6fe7a540c6b8b185780467cf7495e884ee62316ec4abb19e1c735b8a77c62465"),
    REVISION+"-wasm-binaries.zip":(f"win/{REVISION}/wasm-binaries.zip",635260037,
                                    "e3cc92b6b55604fd9c2017a7659cd5ecc234e9522f9bfccb1454130c6189e309")
}
DOWNLOADS=DEPENDENCIES / "downloads"
SDK_URL = "https://codeload.github.com/emscripten-core/emsdk/zip/refs/tags/" + SDK_VERSION


def digest(path:Path):
    h=hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda:fp.read(1<<20),b""):
            h.update(block)
    return h.hexdigest()


def install_archive(url, destination: Path, sha256, size=None, *, cache=DOWNLOADS):
    if destination.exists() and digest(destination)==sha256:
        return
    print("Fetching",destination.name,flush=True)
    destination.parent.mkdir(parents=True,exist_ok=True)
    incoming=destination.with_suffix(".part")
    if not size:
        with urllib.request.urlopen(url,timeout=120) as src, incoming.open("wb") as dst:
            shutil.copyfileobj(src,dst)
    else:
        # Cache validated byte ranges to resume slow links without starting over.
        folder = cache / "ranges" / sha256
        folder.mkdir(parents=True,exist_ok=True)
        stride=2*1024*1024
        def fetch(start):
            path=folder/str(start)
            end=min(size,start+stride)
            if path.exists() and path.stat().st_size==end-start:
                return path
            for retry in range(6):
                try:
                    req=urllib.request.Request(url,headers={"Range":f"bytes={start}-{end-1}"})
                    with urllib.request.urlopen(req,timeout=45) as src:
                        if src.status!=206 or src.headers.get("Content-Range")!=f"bytes {start}-{end-1}/{size}":
                            raise OSError("unexpected server response for byte range")
                        data=src.read()
                        if len(data)!=end-start:
                            raise OSError("truncated download")
                        path.write_bytes(data)
                    return path
                except OSError:
                    if retry==5: raise
                    time.sleep(1+retry)
        with ThreadPoolExecutor(8) as workers,incoming.open("wb") as fp:
            for piece in workers.map(fetch,range(0,size,stride)):
                fp.write(piece.read_bytes())
    if digest(incoming)!=sha256:
        raise RuntimeError("Hash mismatch for " + url)
    incoming.replace(destination)
    if size:
        for f in folder.iterdir():
            if f.is_file() and f.name.isdecimal():
                f.unlink()


def existing_web():
    # A chosen external SDK is a read-only input. Never repair or activate it implicitly.
    if os.environ.get("IFSCAPE_EMSDK") or (SDK / ".emscripten").exists() or (SDK / "upstream").exists():
        return web_sdk.source()
    return None


def install_web():
    if ready := existing_web():
        print(f"Reusing Emscripten {SDK_VERSION} at {ready}", flush=True)
        return
    archive=DOWNLOADS/f"emsdk-{SDK_VERSION}.zip"
    install_archive(SDK_URL, archive, SDK_SHA256)
    if not (SDK/"emsdk.py").exists():
        with zipfile.ZipFile(archive) as z:
            z.extractall(SDK.parent)
    if sys.platform=="win32" and sys.maxsize>2**32:
        for name,(path,size,sha) in WIN64.items():
            install_archive(BASE+path,SDK/"downloads"/name,sha,size)
    env=dict(os.environ,EMSDK_KEEP_DOWNLOADS="1")
    for cmd in ["install","activate"]:
        subprocess.run([sys.executable,str(SDK/"emsdk.py"),cmd,SDK_VERSION],check=True,env=env,cwd=SDK)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web",action="store_true",help="Install a local Emscripten SDK")
    parser.add_argument("--python",action="store_true",help="Install Pillow, NumPy and Playwright locally")
    parser.add_argument("--direct",action="store_true",help="Use a direct download connection in this process")
    args=parser.parse_args()
    if args.direct:
        os.environ["NO_PROXY"]="*"
    if args.python:
        subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check","--no-cache-dir",
                        "--target",str(TOOLS / "python"),"-r",str(ROOT/"scripts/requirements.txt")],check=True)
    if args.web:
        try:
            install_web()
        except (ValueError, RuntimeError, OSError) as error:
            parser.exit(1, f"Web SDK: {error}\n")
    if not args.python and not args.web:
        parser.print_help()


if __name__=="__main__":
    main()
