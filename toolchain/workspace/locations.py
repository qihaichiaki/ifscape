"""Machine-local directories. No path in this file is part of a game's identity."""

from __future__ import annotations

from contextlib import contextmanager
import argparse
import errno
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import time

from toolchain.projects.project import ROOT, Problem, parse_object, read_object, write_json

SETTINGS = ".ifscape.local.json"
PERSISTENT = ("feedback", "saves", "studio")
GENERATED = ("build", "cache", "temp", "reports", "reviews", "dist")
NAMES = ("data", *PERSISTENT, *GENERATED, "games")
SCHEMA = "ifscape.paths/1"


def home() -> Path:
    # Scoped to the calling process. Also used by isolated tests and portable players.
    value = os.getenv("IFSCAPE_HOME")
    if value and not Path(value).is_absolute():
        raise Problem("bad_home", "IFSCAPE_HOME must be absolute.")
    return Path(value).resolve() if value else ROOT


def settings() -> Path:
    return home() / SETTINGS


def default_games() -> Path:
    """Derive the portable library at launch. Never pin the packager's workstation."""
    base = home()
    if ROOT == base / "Engine" and (base / "Ifscape.Cli.exe").is_file():
        return base.parent / "Projects"
    return ROOT / "games"


def game_library() -> Path:
    from toolchain.workspace import workspace

    return workspace.guard(_config()["paths"].get("games", default_games()))


def session_registry() -> Path:
    """Live sessions belong to this engine, independent of any switchable directory."""
    return home() / ".ifscape-sessions"


def absolute(path, *, rules=None) -> Path:
    value = str(path)
    if not value.strip() or "\0" in value:
        raise Problem("invalid_path", "Choose a non-empty directory.")
    # resolve() may enter a junction before a later comparison. In a scoped
    # installation check exclusions first, including stale path overrides.
    if rules is None:
        from toolchain.workspace.workspace import policy
        rules = policy()
    return rules.guard(value) if rules.exclude else Path(value).expanduser().resolve()


def overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def linked(path):
    return path.is_symlink() or (path.exists() and bool(getattr(path.lstat(), "st_file_attributes", 0)
                                                        & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def read_local_json(path: Path, *, guard) -> dict:
    """Read one complete local snapshot. Only sharing failures warrant another open."""
    path = guard(path)
    raw = retry_sharing(path.read_bytes, recheck=lambda: guard(path))
    return parse_object(raw, str(path))


def read_settings(path: Path, *, guard) -> dict | None:
    """Only a missing marker means no custom paths. A blocked read cannot lift protection."""
    try:
        return read_local_json(path, guard=guard)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Problem("invalid_settings", "Cannot read settings. Check access and retry.", file=str(path)) from exc


def _config():
    from toolchain.workspace.workspace import guard

    path = settings()
    doc = read_settings(path, guard=guard)
    if doc is None:
        if not path.parent.is_dir():
            raise Problem("missing_home", "The associated engine directory is unavailable.", directory=str(path.parent))
        return {"schema": SCHEMA, "revision": 0, "paths": {}, "protected": []}
    if (doc.get("schema") != SCHEMA or type(doc.get("revision")) is not int
            or not isinstance(doc.get("paths"), dict) or set(doc["paths"]) - set(NAMES)
            or not isinstance(doc.get("protected"), list)
            or any(not isinstance(v, str) or not Path(v).is_absolute()
                   for v in (*doc["paths"].values(), *doc["protected"]))):
        raise Problem("invalid_settings", "Invalid directory configuration. Repair the file before use.", file=str(path))
    return doc


def resolve(config=None):
    from toolchain.workspace.workspace import policy
    rules = policy()
    explicit = (config or _config())["paths"]
    base = home()
    # TMPDIR is an explicit task-scoped override on Windows. Never change global settings.
    temp = os.environ.get("TMPDIR")
    local = base / ".local"
    default = {
        "data": base / "userdata",
        "build": local / "build",
        "cache": local / "cache",
        "reports": local / "reports",
        "reviews": local / "reviews",
        "dist": base / "dist",
        "games": default_games(),
    }
    paths = {}
    for key in NAMES:
        if key in explicit:
            value = explicit[key]
        elif key in PERSISTENT:
            value = paths["data"] / key
        elif key == "temp":
            value = temp or (paths["cache"] / "temp" if "cache" in explicit else local / "temp")
        else:
            value = default[key]
        paths[key] = absolute(value, rules=rules)
    return paths


def location(key, override=None):
    return absolute(override) if override is not None else resolve()[key]


def protect_generated(*candidates):
    """Check *actual* destinations, including previous roots after preferences change."""
    config = _config()
    paths = resolve(config)
    protected = {paths[k] for k in ("data", *PERSISTENT)}
    protected.add(session_registry())
    protected.update(map(absolute, config["protected"]))
    for value in candidates:
        path = absolute(value)
        for root in protected:
            if overlap(path, root):
                raise Problem("protected_path", "Output overlaps retained local data. Choose another directory.",
                              output=str(path), protected=str(root))


def check_tree(path):
    if linked(path):
        raise Problem("linked_output", "Refusing to clean a link or junction.", path=str(path))
    if path.is_dir():
        for entry in path.iterdir():
            check_tree(entry)


def _probe(path):
    """Probe the closest existing ancestor without creating the proposed directory."""
    ancestor = path
    try:
        while not ancestor.exists() and ancestor.parent != ancestor:
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            if ancestor.is_file():
                return False, f"not a directory: {ancestor}", "file"
            return False, "directory or drive unavailable", "unavailable"
        if os.name == "nt":
            # Windows access(W_OK) can succeed on a directory whose ACL
            # denies creation. tempfile may then treat every access denial
            # as a name collision and retry up to TMP_MAX times.
            candidate = ancestor / (".ifscape-probe-" + os.urandom(16).hex())
            flags = os.O_EXCL | os.O_CREAT | os.O_RDWR | os.O_TEMPORARY
            os.close(os.open(candidate, flags, 0o600))
        else:
            with tempfile.TemporaryFile(dir=ancestor):
                pass
        return True, "", ""
    except OSError as exc:
        return False, str(exc), "write_error"


def writable(path):
    return _probe(path)[:2]


def describe(config=None, key=None, override=None):
    config = config or _config()
    paths = resolve(config)
    rows = {}
    for name in ([key] if key else NAMES):
        path = paths[name]
        source = "local" if name in config["paths"] else "engine"
        if source == "engine":
            if name in PERSISTENT:
                source = "data"
            elif name == "temp":
                source = "TMPDIR" if os.getenv("TMPDIR") else ("cache" if "cache" in config["paths"] else "engine")
        if override is not None:
            source, path = "argument", absolute(override)
        can, reason, issue = _probe(path)
        rows[name] = {"path": str(path), "source": source, "exists": path.is_dir(), "writable": can,
                      "reason": reason, "issue": issue, "effective": "next-launch" if name in ("data", *PERSISTENT)
                      else "next-command"}
    return {"schema": SCHEMA, "settings": str(settings()), "revision": config["revision"], "paths": rows}


@contextmanager
def lock(path):
    """Short-lived OS lock. Interrupted writers leave neither a stale lock nor a partial JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if linked(path):
        raise Problem("linked_output", "Refusing to lock a redirected path.", path=str(path))
    with path.open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Problem("busy", "Another process is writing. Retry after refreshing.", path=str(path)) from exc
        yield


def retry_sharing(operation, *, recheck):
    """Retry one open or rename, never its caller's edits, on brief Windows file contention."""
    for delay in (0.02, 0.04, 0.08, None):
        try:
            return operation()
        except PermissionError as exc:
            # Windows open() can return EACCES without a native error number.
            code = getattr(exc, "winerror", None)
            busy = code in (5, 32) or (code is None and exc.errno == errno.EACCES)
            if os.name != "nt" or not busy or delay is None:
                raise
        time.sleep(delay)
        recheck()


def atomic_json(path, doc, *, recheck=None):
    def check_retry():
        from toolchain.workspace.workspace import policy

        rules = policy()
        rules.guard(path)
        rules.guard(pending)
        if recheck is not None:
            recheck()

    if linked(path):
        raise Problem("linked_output", "Refusing to replace a redirected file.", path=str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        pending = Path(f.name)
    try:
        write_json(pending, doc)
        retry_sharing(lambda: pending.replace(path), recheck=check_retry)
    finally:
        pending.unlink(missing_ok=True)


def _check_player_data(key, paths, changes):
    from toolchain.workspace.workspace import policy

    rules = policy()
    for name in ("data", *PERSISTENT):
        path = paths[name]
        if overlap(path, paths["games"]) or overlap(path, ROOT / "examples"):
            raise Problem("overlap", "Do not place player data in game projects.", key=name)
        if name != key and name not in changes:
            continue
        # Old libraries and unlisted projects have no central registry. Inspect
        # only the destination and its ancestors, without reading a descriptor.
        if any(rules.guard(folder / "game.json").is_file() for folder in (path, *path.parents)):
            raise Problem("overlap", "Choose a data directory outside the game project.", key=name)


def change(key, value=None, *, preview=False, revision=None):
    if key not in NAMES:
        raise Problem("unknown_path", "Unknown path setting.", key=key)
    if not home().is_dir():
        raise Problem("missing_home", "The associated directory is unavailable.", directory=str(home()))
    with lock(home() / (SETTINGS + ".lock")):
        config = _config()
        if revision is not None and revision != config["revision"]:
            raise Problem("stale_settings", "Refresh settings before editing.", current=config["revision"])
        old = resolve(config)
        if value is None:
            config["paths"].pop(key, None)
        else:
            config["paths"][key] = str(absolute(value))
        paths = resolve(config)
        changes = {k: {"from": str(old[k]), "to": str(p)} for k, p in paths.items() if old[k] != p}
        for name in changes:
            if paths[name].is_relative_to(session_registry()):
                raise Problem("overlap", "Keep the live session directory separate.", key=name)
        protected = set(config["protected"])
        protected.update(str(old[k]) for k in ("data", *PERSISTENT) if k in changes)
        config["protected"] = sorted(protected)
        for name in PERSISTENT:
            for other in PERSISTENT:
                if name != other and overlap(paths[name], paths[other]):
                    raise Problem("overlap", "Keep feedback, saves and preferences separate.", paths=[name, other])
        for name in ("data", *PERSISTENT, "games"):
            for other in GENERATED:
                # A process TEMP may be an ancestor of a complete isolated installation.
                if other == "temp" and "temp" not in config["paths"] and paths[name].is_relative_to(paths[other]):
                    continue
                if overlap(paths[name], paths[other]):
                    raise Problem("overlap", "Data and source must be separate from outputs.", paths=[name, other])
        for name in GENERATED:
            if name in changes and any(overlap(paths[name], absolute(p)) for p in protected):
                raise Problem("protected_path", "This location is still protected as previous data.", key=name)

        def check_data():
            if key in ("data", *PERSISTENT, "games"):
                _check_player_data(key, paths, changes)

        check_data()
        # Validate the actual destinations, including followers on set *and* reset.
        # A disconnected override that is not moving must not prevent unrelated edits.
        # Preview uses the same checks; applying probes again under the settings lock.
        result = describe(config)
        conflicts = []
        for name, row in result["paths"].items():
            if (name == key or name in changes) and not row["writable"]:
                remedy = ("Choose another directory or set this location separately."
                          if name != key else "Choose an available, writable directory.")
                conflicts.append({"key": name, "path": row["path"], "issue": row["issue"],
                                  "reason": row["reason"], "remedy": remedy})
        if conflicts and not preview:
            first = conflicts[0]
            raise Problem("not_writable", f"Cannot use {first['key']}. {first['remedy']}",
                          **first, conflicts=conflicts)
        if not preview:
            config["revision"] += 1
            atomic_json(settings(), config, recheck=check_data)
        return {**result, "revision": config["revision"], "changes": changes, "preview": preview,
                "moved": False, "canApply": not conflicts, "conflicts": conflicts}


def migrate(kind, source, dest=None, mode="preview"):
    """Explicit import only. Re-running after interruption rechecks destination bytes."""
    from toolchain.build.package import sha256
    from toolchain.inspection import feedback
    source = absolute(source)
    dest = location(kind, dest)
    if kind not in PERSISTENT or not source.is_dir() or overlap(source, dest):
        raise Problem("overlap", "Use distinct source and destination directories.")
    if any(overlap(dest, location(k)) for k in ("build", "cache", "dist", "reports", "reviews")):
        raise Problem("overlap", "Do not migrate into generated directories.")
    check_tree(source)
    plan = []
    for file in sorted(source.rglob("*")):
        if not file.is_file():
            continue
        name = file.relative_to(source)
        if kind == "feedback":
            if len(name.parts) != 1 or not file.name.endswith(feedback.SUFFIX):
                continue
            packet = feedback._read(file)[0]
            name = Path(feedback._filename(packet))
        elif kind == "saves":
            if len(name.parts) != 2 or not file.match("save-*.json"):
                continue
        elif file.suffix != ".json" or "sessions" in name.parts:
            continue
        target = dest / name
        if linked(target) or not target.resolve().is_relative_to(dest) or any(
                linked(p) for p in target.parents if p.is_relative_to(dest)):
            raise Problem("linked_output", "Invalid migration target.", file=str(target))
        digest = sha256(file)
        status = "missing"
        if target.exists():
            status = "match" if target.is_file() and sha256(target) == digest else "conflict"
        if kind == "feedback":
            try:
                feedback._group(feedback._members(dest, packet["id"]), (packet, target))
            except Problem:
                status = "conflict"
        plan.append({"source": str(file), "file": name.as_posix(), "sha256": digest, "status": status})
    if mode == "copy":
        for entry in plan:
            if entry["status"] != "missing":
                continue
            target = dest / entry["file"]
            src = Path(entry["source"])
            if kind == "feedback":
                if sha256(src) != entry["sha256"]:
                    raise Problem("source_changed", "Source changed during copy.", file=str(src))
                feedback._import(src, dest)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                new = src.read_bytes()
                if hashlib.sha256(new).hexdigest() != entry["sha256"]:
                    raise Problem("source_changed", "Source changed during copy.", file=str(src))
                install_bytes(target, new)
            if sha256(target) != entry["sha256"]:
                raise Problem("copy_failed", "Copy verification failed.", file=str(target))
            entry["status"] = "copied"
    return {"ok": all(e["status"] not in (["conflict", "missing"] if mode == "verify" else ["conflict"])
                      for e in plan), "mode": mode, "source": str(source), "destination": str(dest),
            "files": plan, "count": len(plan), "copied": sum(e["status"] == "copied" for e in plan)}


def install_bytes(target, raw):
    """Publish a complete new file without ever replacing existing evidence."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            f.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        if os.name == "nt":
            pending.rename(target)  # atomic, fails if destination already exists on Windows
        else:
            os.link(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def register(command):
    root = command("paths", "Local directories, association and explicit copy verification")
    commands = root.add_subparsers(dest="action")
    for action in ("get", "set", "reset", "open", "migrate", "associate"):
        p = commands.add_parser(action, allow_abbrev=False)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if action == "associate":
            p.add_argument("exe", type=Path)
            continue
        if action == "get":
            p.add_argument("key", choices=NAMES, nargs="?")
            p.add_argument("--override")
        elif action == "migrate":
            p.add_argument("key", choices=PERSISTENT)
            p.add_argument("--from", required=True, dest="source")
            p.add_argument("--to", dest="dest")
            selector = p.add_mutually_exclusive_group()
            selector.add_argument("--copy", action="store_true")
            selector.add_argument("--verify", action="store_true")
        else:
            p.add_argument("key", choices=NAMES)
        if action == "set":
            p.add_argument("path")
        if action in ("set", "reset"):
            p.add_argument("--preview", action="store_true")
            p.add_argument("--revision", type=int)


def open_path(key, *, active=None, revision=None):
    if key not in NAMES or os.name != "nt":
        raise Problem("unsupported", "Use the absolute path to open this location.")
    if active is None:
        config = _config()
        if revision is not None and revision != config["revision"]:
            raise Problem("stale_settings", "Refresh settings before opening.", current=config["revision"])
        path = resolve(config)[key]
    else:
        path = absolute(active)
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(path, "explore")
    return {"directory": str(path)}


def associate(exe):
    exe = absolute(exe)
    if exe.suffix.lower() != ".exe" or not exe.is_file() or not (exe.parent / "data/game.json").is_file():
        raise Problem("missing_player", "Choose the Windows player beside its data folder.")
    path = exe.parent / ".ifscape-engine.json"
    if path.exists() and read_object(path) != {"home": str(home())}:
        raise Problem("association_exists", "Existing association retained.", file=str(path))
    if not path.exists():
        atomic_json(path, {"home": str(home())})
    return {"file": str(path), "home": str(home()), "effective": "next-launch"}


def dispatch(args):
    if args.action in (None, "get"):
        if getattr(args, "override", None) and not args.key:
            raise Problem("usage", "Select one key for --override.")
        return describe(key=getattr(args, "key", None), override=getattr(args, "override", None))
    if args.action == "open":
        return open_path(args.key)
    if args.action == "associate":
        return associate(args.exe)
    if args.action == "migrate":
        return migrate(args.key, args.source, args.dest, "copy" if args.copy else "verify" if args.verify else "preview")
    return change(args.key, getattr(args, "path", None), preview=args.preview, revision=args.revision)
