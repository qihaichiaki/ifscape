"""Disposable location settings. IFSCAPE_HOME alone leaves games in the checkout."""

from contextlib import contextmanager, ExitStack
import json
from pathlib import Path

from toolchain.workspace import locations


def path_settings(home: Path, revision=0, *, protected=(), **overrides):
    """Keep the test library even when simulating an older or conflicting configuration."""
    paths = {"games": home / "games", **overrides}
    return {
        "schema": locations.SCHEMA,
        "revision": revision,
        "paths": {name: str(path) for name, path in paths.items()},
        "protected": list(map(str, protected)),
    }


def isolated_home(home: Path) -> bytes:
    """Prepare a new or empty home. The caller sets IFSCAPE_HOME for its process."""
    home = home.absolute()
    home.mkdir(parents=True, exist_ok=True)
    if locations.linked(home) or any(home.iterdir()):
        raise FileExistsError(f"Expected a new or empty test directory: {home}")
    initial = (json.dumps(path_settings(home), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with (home / locations.SETTINGS).open("xb") as file:
        file.write(initial)
    (home / "games").mkdir()
    return initial


@contextmanager
def block_reads(path: Path, *, allow_rename=False):
    """Hold a Windows file without read sharing. The caller may release it early."""
    import _winapi

    from toolchain.workspace.workspace import guard

    def acquire():
        share = 4 if allow_rename else 0  # FILE_SHARE_DELETE
        return _winapi.CreateFile(str(path), _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0)

    path = guard(path)
    with ExitStack() as hold:
        handle = locations.retry_sharing(acquire, recheck=lambda: guard(path))
        hold.callback(_winapi.CloseHandle, handle)
        yield hold.close
