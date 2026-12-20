"""The build selects a trusted adapter. Remote requests never provide an executable."""

from dataclasses import dataclass

from toolchain.projects.project import Problem
from toolchain.sessions.player import WindowsPlayer
from toolchain.sessions.runner import _native


class WindowsProcess:
    isolated_media = True

    @staticmethod
    def programs(project):
        return (project.id + ".exe",)

    @classmethod
    def launch(cls, binary, project, folder, env):
        return WindowsPlayer.launch(binary / cls.programs(project)[0], folder, hidden=True, paused=True, env=env)

    @classmethod
    def replay(cls, binary, project, script, folder):
        return _native(binary / cls.programs(project)[0], script, folder, True, 90)


@dataclass(frozen=True)
class Host:
    label: str
    features: tuple[str, ...]
    process: type | None = None

    def programs(self, project):
        return self.process.programs(project) if self.process else ("game.js", "game.wasm")

    def describe(self, player=None):
        info = {
            "version": 1,
            "label": self.label,
            "connection": "process" if self.process else "embedded",
            "surface": "window" if self.process else "canvas",
            "clock": "player" if self.process else "studio",
            "features": list(self.features),
        }
        if player is not None:
            info["session"] = player
        return info


HOSTS = {
    "windows": Host("Windows", ("hidden",), WindowsProcess),
    "web": Host("WebGL 2", ("previewLimit", "compare")),
}


def for_target(target):
    try:
        return HOSTS[target]
    except KeyError as exc:
        raise Problem("unsupported_target", "当前工作台没有适用于此目标的播放器。") from exc
