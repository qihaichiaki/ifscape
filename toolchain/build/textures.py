"""Opt-in Windows texture derivatives. Source assets always remain mounted."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import re
import tempfile
import time

from toolchain.build import identity
from toolchain.build.content import sha256
from toolchain.projects.project import Problem
from toolchain.workspace import locations

FORMAT = "ifscape.textures/1"
FOLDER = "engine/cooked/textures"
INDEX = FOLDER + "/index.json"
# 8192-square BC7 and all its mips fit in 86 MiB. Even a damaged local
# cache entry must not trick read() into allocating for a much larger file.
_MAX_DDS = 96 * 1024 * 1024
_MAX_INDEX = 16 * 1024 * 1024  # Mirrors the runtime's bounded index read.


def setting(game):
    player = game.get("player", {})
    if not isinstance(player, dict) or player.get("windowsTextures", "source") not in ("source", "bc7"):
        raise Problem("invalid_project", "game.json /player/windowsTextures: expected source or bc7.")
    return player.get("windowsTextures", "source")


def _name(digest):
    return f"{FOLDER}/{digest}.dds"


@dataclass(frozen=True)
class Plan:
    recipe: str
    images: dict[str, str]

    def index(self, fallback):
        data = identity.encode(
            {"format": FORMAT, "recipe": self.recipe, "images": self.images, "fallback": sorted(fallback)}
        )
        if len(data) > _MAX_INDEX:
            raise Problem("texture_cook_failed", "Windows BC7 index exceeds 16 MiB. Split the asset library.")
        return data

    def files(self, available=None):
        """Before encoding keep all candidates. At verification recover the
        only valid fallback list from the missing outputs and hash the index."""
        if not self.images:
            return {}
        digests = set(self.images.values())
        fallback = set() if available is None else {d for d in digests if _name(d) not in available}
        return {INDEX: identity.digest(self.index(fallback)), **{_name(d): None for d in digests - fallback}}


def plan(project, resources):
    """Derive the expected texture set independently of the staging ledger."""
    return _prepare(project, resources=resources)[0]


def plan_files(project, files):
    """Return both the plan and its source digests for the staging check."""
    return _prepare(project, files=files)


def _prepare(project, *, resources=None, files=None):
    """Reject unknown inputs and unsafe output names before changing staged data."""
    try:
        from toolchain.assets import cooked

        recipe = cooked.recipe()
        if files is None:
            images = cooked.plan(project, resources)
        else:
            resources, images = cooked.plan_files(project, files)
        if not isinstance(recipe, str) or not recipe or not isinstance(images, dict):
            raise ValueError("Invalid texture recipe or output plan")
        for name, value in images.items():
            if not isinstance(name, str) or not name.startswith("assets/") or not isinstance(value, str):
                raise ValueError(f"Invalid texture reference: {name!r}")
            base, _, index = name.rpartition("#")
            embedded = base.lower().endswith((".glb", ".gltf")) and base in resources and re.fullmatch("[0-9]+", index)
            if not re.fullmatch("[0-9a-f]{64}", value) or (not embedded and resources.get(name) != value):
                raise ValueError(f"Unknown texture or incorrect source digest: {name}")
        return Plan(recipe, images), resources
    except (ImportError, OSError, RuntimeError, ValueError, Problem) as exc:
        details = exc.details if isinstance(exc, Problem) else {}
        raise Problem("texture_cook_failed", f"Windows BC7 texture planning failed: {exc}", **details) from exc


def _replace(path, *chunks):
    from toolchain.build.build import check_output

    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.writelines(chunks)
        check_output(path)
        locations.retry_sharing(lambda: pending.replace(path), recheck=lambda: check_output(path))
    finally:
        pending.unlink(missing_ok=True)


def _cached(slot, key):
    from toolchain.build.build import check_output

    info = check_output(slot)
    if not info or not 64 <= info.st_size <= 64 + _MAX_DDS:
        return None
    with slot.open("rb") as stream:
        if stream.read(32) != key:
            return None
        checksum = stream.read(32).hex()
        payload = stream.read(info.st_size - 64 + 1)
    if (
        len(payload) == info.st_size - 64
        and (not payload or payload.startswith(b"DDS "))
        and identity.digest(payload) == checksum
    ):
        return payload, checksum
    return None


def _write(path, payload, checksum):
    from toolchain.build.build import check_output

    if check_output(path) and sha256(path) == checksum:
        return False
    _replace(path, payload)
    if sha256(path) != checksum:
        raise ValueError(f"Staged BC7 output changed: {path}. Build again.")
    return True


def generate(project, data, selection, jobs):
    """Use at most two encoders. Each worker only returns small receipt data."""
    from toolchain.assets import cooked
    from toolchain.build.build import check_output

    start = time.perf_counter()
    unique = {}
    for name, digest in sorted(selection.images.items()):
        unique.setdefault(digest, name)
    work = {
        "mode": "bc7",
        "images": len(selection.images),
        "unique": len(unique),
        "encoded": 0,
        "reused": 0,
        "written": 0,
        "fallback": 0,
        "bytes": 0,
        "cookMs": 0,
    }
    if not unique:
        return work, [], []
    cache = locations.location("cache") / "cooked-textures"
    locations.protect_generated(cache)
    if locations.overlap(cache, project.path):
        raise Problem("protected_path", "Keep the BC7 cache outside the project.", output=str(cache))
    check_output(cache)
    cache.mkdir(parents=True, exist_ok=True)
    (data / FOLDER).mkdir(parents=True, exist_ok=True)

    def produce(item):
        digest, logical = item
        slot = cache / (digest + ".bin")
        # One atomic file binds the source, recipe and checksum to the bytes.
        # A recipe change replaces the old slot instead of growing another tree.
        key = bytes.fromhex(identity.fingerprint([FORMAT, selection.recipe, digest]))
        try:
            cached = _cached(slot, key)
            if cached is None:
                raw = cooked.encode(project, logical, digest)
                if raw is None:
                    # A quality fallback is a valid, cacheable result. Only an
                    # empty payload with its own correct checksum represents it.
                    raw = b""
                elif not isinstance(raw, bytes) or not raw.startswith(b"DDS ") or len(raw) > _MAX_DDS:
                    raise ValueError("Expected a BC7 DDS with dimensions up to 8192")
                checksum = identity.digest(raw)
                _replace(slot, key, bytes.fromhex(checksum), raw)
            else:
                raw, checksum = cached
            changed = bool(raw) and _write(data / _name(digest), raw, checksum)
            return digest, len(raw), checksum, cached is not None, changed
        except (ImportError, OSError, RuntimeError, ValueError, Problem) as exc:
            raise Problem("texture_cook_failed", f"Windows BC7 texture {logical}: {exc}", file=logical) from exc

    workers = ThreadPoolExecutor(max_workers=max(1, min(2, jobs, len(unique))))
    try:
        results = list(workers.map(produce, unique.items()))
    finally:
        workers.shutdown(wait=True, cancel_futures=True)
    entries, removed, fallback = [], [], []
    for digest, size, checksum, cached, changed in results:
        work["reused" if cached else "encoded"] += 1
        name = _name(digest)
        if not size:
            fallback.append(digest)
            if check_output(data / name):
                (data / name).unlink()
                removed.append(name)
            continue
        work["bytes"] += size
        work["written"] += int(changed)
        entries.append([name, size, checksum])
    # Publish the index only after all selected outputs have been verified.
    work["fallback"] = len(fallback)
    index = selection.index(fallback)
    checksum = identity.digest(index)
    _write(data / INDEX, index, checksum)
    entries.append([INDEX, len(index), checksum])
    work["cookMs"] = round((time.perf_counter() - start) * 1000, 2)
    return work, entries, removed
