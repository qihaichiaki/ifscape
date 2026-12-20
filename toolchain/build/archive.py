"""Member checks shared by source exports and local player updates."""

from __future__ import annotations

import hashlib
import stat


def personal(name: str):
    name = name.casefold()
    private = {
        "feedback",
        "userdata",
        ".ifscape.local.json",
        ".ifscape.local.json.lock",
        ".ifscape-engine.json",
        ".ifscape-sessions",
    }
    return bool(private & set(name.split("/"))) or name.endswith((".iffeedback", ".iffeedback.json"))


def member_name(entry, seen, source):
    name = entry.filename.removesuffix("/")
    if (
        entry.orig_filename != entry.filename
        or stat.S_ISLNK(entry.external_attr >> 16)
        or "\\" in name
        or ":" in name
        or any(part in ("", ".", "..") or part.endswith((" ", ".")) for part in name.split("/"))
        or personal(name)
        or name.casefold() in seen
    ):
        raise ValueError(f"Invalid, personal or duplicate entry in {source}: {name}")
    seen.add(name.casefold())
    return name


def member_info(archive, entry):
    """Consume the member to EOF for CRC, exact size and the publication digest."""
    digest = hashlib.sha256()
    size = 0
    with archive.open(entry) as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
    if size != entry.file_size:
        raise ValueError(f"Truncated archive member: {entry.filename}")
    return {"bytes": size, "sha256": digest.hexdigest()}
