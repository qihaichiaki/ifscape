"""Player-facing documents are explicit inputs, independent of the build cache."""

from __future__ import annotations

import shutil
import stat

from toolchain.build.content import sha256
from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import CREDITS, PROJECT_NOTICES, Problem, read_object
from toolchain.workspace import workspace
from toolchain.workspace.inventory import protected_location


def changed():
    return Problem("changed_documents", "玩家说明或许可文件已变化。请返回工程库重新打开导出页，或再次运行 --preview。")


class Documents:
    """Freeze the list and digests before compilation. Only PLAY.md contributes to the generated README."""

    def __init__(self, game, licenses):
        self.game = game
        self.licenses = licenses
        self.rules = workspace.direct_policy()
        root = self.rules.guard_project(game.path)
        self.play = ""
        self.files = {}
        for name in ("PLAY.md", *PROJECT_NOTICES):
            path = self._guard(root / name)
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                raise Problem("bad_notice", f"{name} 必须是工程根目录的普通文件。", file=name)
            if name == "PLAY.md":
                raw = path.read_bytes()
                try:
                    self.play = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
                except UnicodeDecodeError as exc:
                    raise Problem("bad_notice", "请将 PLAY.md 另存为 UTF-8 文本后再导出。", file=name) from exc
                self.files[name] = digest(raw)
            else:
                self.files[name] = sha256(path)

        # Only inspect names in the selected project's root. Extra credits
        # might contain private working notes: never read them or descend.
        selected = {root / name for name in self.files}
        self.extra = sorted(
            p.name
            for p in root.iterdir()
            if CREDITS.fullmatch(p.name)
            and p not in selected
            and not self.rules.excluded(p)
            and not protected_location(p, self.rules.protected())
        )
        self.engine = self._licenses()
        self.revision = fingerprint(
            [game.id, game.copy_id, game.game.get("title"), self.files, self.extra, self.engine]
        )

    def _guard(self, path):
        try:
            return self.rules.guard_project(path)
        except Problem as exc:
            if exc.code == "linked_path":
                raise Problem(
                    "bad_notice", f"请用独立的普通文件替换链接或重定向的 {path.name}。", file=path.name
                ) from exc
            raise

    def _licenses(self):
        result = {}
        pending = [self.licenses]
        while pending:
            folder = self._guard(pending.pop())
            if not folder.is_dir():
                raise Problem("no_licenses", f"未找到引擎许可目录。{folder}")
            for item in folder.iterdir():
                path = self._guard(item)
                if path.is_dir():
                    pending.append(path)
                elif path.is_file():
                    result[path.relative_to(self.licenses).as_posix()] = sha256(path)
                else:
                    raise Problem("bad_notice", "引擎许可目录含非常规文件。", file=path.name)
        if not result:
            raise Problem("no_licenses", f"未找到引擎许可文件。{self.licenses}")
        return result

    def summary(self):
        return {
            "included": [
                {"source": name, "target": "README.md" if name == "PLAY.md" else name, "sha256": value}
                for name, value in self.files.items()
            ],
            "engineLicenses": len(self.engine),
            "omitted": [{"name": name} for name in self.extra[:12]],
            "omittedCount": len(self.extra),
        }

    def prepare(self, tree):
        def copy(source, target, expected):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self._guard(source), target)
            if sha256(target) != expected:
                raise changed()

        for name, value in self.engine.items():
            copy(self.licenses / name, tree / "LICENSES" / name, value)
        for name, value in self.files.items():
            if name != "PLAY.md":
                copy(self.game.path / name, tree / name, value)

    def verify(self):
        if read_object(self.rules.guard_project(self.game.path / "game.json")) != self.game.game:
            raise Problem("stale_build", "导出期间 game.json 已变化，请重新构建。")
        if Documents(self.game, self.licenses).revision != self.revision:
            raise changed()
