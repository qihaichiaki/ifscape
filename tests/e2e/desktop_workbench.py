"""Smoke-test the installed Windows package with no source checkout on sys.path."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify(root, scratch):
    receipt = json.loads((root / "package.json").read_bytes())
    studio = json.loads((root / "Engine/Studio.json").read_bytes())
    if studio["version"] != receipt["version"]:
        raise ValueError("Studio version mismatch")
    files = {name: digest for name, digest in receipt["sha256"].items() if not name.endswith(".zip")}
    files.update({"Engine/" + name: digest for name, digest in studio["files"].items()})
    authoring = json.loads((root / "Engine/Authoring.json").read_bytes())
    if authoring["version"] != receipt["version"] or files.keys() & authoring["files"].keys():
        raise ValueError("Overlapping or mismatched authoring inventory")
    files.update(authoring["files"])
    required = {
        "Runtime/Lib/__pycache__/argparse.cpython-314.pyc",
        "Engine/apps/cli/__pycache__/app.cpython-314.pyc",
        "Engine/toolchain/build/__pycache__/build.cpython-314.pyc",
    }
    if missing := required - files.keys():
        raise ValueError(f"Missing startup modules: {sorted(missing)}")
    for name, expected in files.items():
        if (
            not (name in {"README.md", "Ifscape.exe", "Ifscape.Cli.exe"} or name.startswith(("Engine/", "Runtime/")))
            or "\\" in name
            or ":" in name
            or any(not p or p.endswith((" ", ".")) for p in name.split("/"))
            or (root / name).resolve() != root / name
        ):
            raise ValueError(f"Invalid installed path: {name}")
        with (root / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Changed runtime file: {name}")

    with tempfile.TemporaryDirectory(prefix="workbench-", dir=scratch) as tmp:
        # A conflicting shell environment must not change the installed engine.
        shadow = str(Path(tmp) / "missing")
        env = dict(
            os.environ,
            IFSCAPE_HOME=shadow,
            PYTHONHOME=shadow,
            PYTHONPATH=shadow,
            PYTHONPYCACHEPREFIX=shadow,
            IFSCAPE_EMSDK=shadow,
            TMPDIR=tmp,
            TEMP=tmp,
            TMP=tmp,
        )
        env.pop("IFSCAPE_HUB_CONFIG", None)

        def cli(*args):
            result = subprocess.run([root / "Ifscape.Cli.exe", *args, "--json"], cwd=tmp,
                                    env=env, stdout=subprocess.PIPE, timeout=60)
            data = json.loads(result.stdout)
            if result.returncode or not data.get("ok"):
                raise ValueError(data.get("error", "Command failed"))
            return data

        paths = cli("paths", "get", "games")
        if Path(paths["settings"]).parent.resolve() != root:
            raise ValueError("The CLI and launcher use different homes")
        if (
            not (root / ".ifscape.local.json").exists()
            and Path(paths["paths"]["games"]["path"]) != root.parent / "Projects"
        ):
            raise ValueError("The default library does not follow the installed workbench")
        library = cli("hub", "library")["games"]
        if not isinstance(library, list):
            raise ValueError("Invalid game library")
        samples = sorted(game["id"] for game in library if game["sample"])
        if samples != ["minnow", "skyway"]:
            raise ValueError("Missing or unexpected bundled learning project")
        catalog = cli("hub", "templates")
        rows = {item["template"]: item for item in catalog["templates"]}
        templates = tuple(rows)
        packaged = {
            name.split("/")[2]
            for name in files
            if name.startswith("Engine/templates/") and name.endswith("/game.json") and name.count("/") == 3
        }
        if len(templates) != len(catalog["templates"]) or set(templates) != packaged | set(samples):
            raise ValueError("Installed template catalog and receipt disagree")
        for template in templates:
            folder = Path(tmp) / ("工程 空格 " + template)
            title = '暮钟 "试玩" ' + template
            created = cli("new", folder, "--template", template, "--id", "desk_" + template, "--title", title)
            if created["title"] != title or Path(created["path"]) != folder:
                raise ValueError("Quoted arguments were not preserved")
            cli("validate", folder)
            row = rows[template]
            origin = root / "Engine" / ("examples" if template in samples else "templates") / template
            if Path(row["path"]) != origin:
                raise ValueError(f"Unrecognized starter root: {template}")
            entry = row["entry"]
            if entry != "src" and (origin.relative_to(root) / entry).as_posix() not in files:
                raise ValueError(f"Unknown starter script: {template}")
            hosts = receipt.get("luaPlayers", []) if row["language"] == "lua" else []
            if not row["tests"] or row["compilerFree"] != hosts or not (folder / entry).exists():
                raise ValueError(f"Starter entry point, tests or player coverage changed: {template}")
            notices = [n for n in ("NOTICE.txt", "LICENSE", "LICENSE.txt", "LICENSE.md") if (origin / n).is_file()]
            if notices != row["notices"]:
                raise ValueError(f"Incorrect starter notices: {template}")
            for name in (*notices, "README.md", "PLAY.md", "cover.png"):
                if (origin / name).is_file() and (folder / name).read_bytes() != (origin / name).read_bytes():
                    raise ValueError(f"Lost starter file: {template}/{name}")
        status = cli("hub", "verify")
        if status["revision"] != receipt["revision"] or status["checked"] != len(files) + status["webSDK"]["checked"]:
            raise ValueError("Installation changed")
        print(f"Ifscape {receipt['version']}: {status['checked']} files and all {len(templates)} templates verified")
        return {
            "version": receipt["version"],
            "bytecode": sum(name.endswith(".pyc") for name in files),
            "revision": receipt["revision"],
            "templates": list(templates),
            "checked": status["checked"],
            "files": len(files),
            "initialProjects": len(library) - len(samples),
            "samples": samples,
            "archives": {name: digest for name, digest in receipt["sha256"].items() if name.endswith(".zip")},
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path)
    parser.add_argument("--scratch", type=Path, default=os.getenv("TMPDIR"))
    options = parser.parse_args()
    if not options.scratch or not options.scratch.is_dir():
        parser.error("Set TMPDIR or --scratch to an existing task directory")
    verify(options.install.resolve(), options.scratch.resolve())
