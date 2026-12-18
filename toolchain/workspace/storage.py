"""Attribute every ordinary file once. This module has no cleanup operation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
import stat

from toolchain.workspace.inventory import Inventory, _row, private
from toolchain.build.package import sha256
from toolchain.projects.project import Problem


REASONS = {
    "content": "工程源码、资源、测试与制作资料，保留创作原件。",
    "git": "本地 Git 历史与工作状态，保留。",
    "build": "仅匹配构建标记的目标文件、预编译头与静态库估算重建量。保留增量缓存，未核实在用状态。",
    "play": "展开的试玩与导出目录，可能有本地修改、运行依赖或嵌套存档，保留。",
    "zip": "归档与历史交付。与展开目录一致也不代表可删除。",
    "reports": "报告、验收证据与原图，保留复验依据。",
    "sdk": "安装自带的 Web SDK。版本相同也可能包含不同的可写缓存。",
    "installation": "引擎、内置示例、运行时与启动器，离线工作包需要。",
    "materials": "单独保管的创作资料，保留原件。",
    "userdata": "存档、反馈、本机设置或旧数据位置。仅统计文件数和长度。",
    "metadata": "发行清单、说明与历史启动入口。发现时未运行脚本。",
    "other": "未确认归属或用途，保留原件。",
}
DEFAULTS = {"games": ("content", "git", "build", "play", "zip", "reports"),
            "installs": ("installation", "sdk", "build")}
PRIMARY = {"games": "content", "installs": "installation", "materials": "materials", "others": "other"}
ABSENT = {"build": "范围内未发现可归属的构建缓存。未扫描范围外的构建目录。",
          "reports": "范围内未发现可归属的报告。引擎仓库或其他位置未计入。",
          "git": "范围内未发现本地 Git 数据。未跟随外部仓库引用。"}
GENERATED = {"build": "build", "cache": "build", "temp": "build",
             "reports": "reports", "reviews": "reports", "dist": "metadata"}


def _empty():
    return {"files": 0, "bytes": 0, "estimatedBytes": 0}


def _add(total, part):
    for name in ("files", "bytes", "estimatedBytes"):
        total[name] += part[name]


def _finish(row, groups):
    total = _empty()
    for key, values in groups.items():
        _add(total, values)
        reason = REASONS[key] if values["files"] else ABSENT.get(key, "此范围内未发现相关文件。")
        values.update(reason=reason, protected=not values["estimatedBytes"], measured=bool(values["files"]),
                      rebuildable=bool(values["estimatedBytes"]))
    row.update(total, categories=dict(groups))
    return total


def _verified(inventory, file, info, expected):
    if not isinstance(expected, dict) or expected.get("bytes") != info.st_size:
        return False
    try:
        return sha256(inventory.policy.guard(file)) == expected.get("sha256")
    except (OSError, Problem):
        inventory.note(file.parent, "unreadable_output", "无法核对发行内容，未列入可重建估算。")
        return False


class Output:
    """Compare actual members to a local receipt. Never follow paths from JSON."""

    def __init__(self, directory, receipt):
        self.path = directory
        self.receipt = receipt
        self.present = False
        self.seen = 0
        self.changed = 0
        self.extra = 0
        self.protected = 0
        self.expanded_size = {"files": 0, "bytes": 0}
        self.archive_size = {"files": 0, "bytes": 0}
        self.archive = "absent"

    def file(self, inventory, path, info, key):
        if key == "userdata":
            self.protected += 1
            return
        self.expanded_size["files"] += 1
        self.expanded_size["bytes"] += info.st_size
        name = path.relative_to(self.path).as_posix()
        files = self.receipt["files"]
        if name not in files:
            self.extra += 1
            return
        self.seen += 1
        if not _verified(inventory, path, info, files[name]):
            self.changed += 1

    def result(self, inventory):
        missing = len(self.receipt["files"]) - self.seen if self.present else 0
        if not self.present:
            state = "absent"
        elif self.changed or missing or self.extra:
            state = "changed"
            inventory.note(self.path, "changed_output", "展开内容与清单有差异，请保留本地修改。")
        elif self.protected:
            state = "protected"
        else:
            state = "verified"
        return {"expanded": state, "archive": self.archive, "changedFiles": self.changed,
                "missingFiles": missing, "extraFiles": self.extra, "protectedFiles": self.protected}


@dataclass(frozen=True)
class Context:
    owner: Path | None = None
    key: str = "other"
    install: Path | None = None
    output: Output | None = None
    marked: bool = False


class Meter:
    def __init__(self, inventory):
        self.inv = inventory
        self.owners = {path: PRIMARY[name] for name, group in inventory.groups.items() for path in group}
        self.reports = {row["id"] + "-" + row["copy"]: p for p, row in inventory.groups["games"].items()}
        self.counts = defaultdict(lambda: defaultdict(_empty))
        self.outputs = {p: Output(p, doc) for p, doc in inventory.releases.items()}
        self.archives = {p.with_name(p.name + ".zip"): output for p, output in self.outputs.items()}
        for app in inventory.groups["installs"].values():
            app["physical"] = {"files": 0, "bytes": 0}

    def associate(self, ctx, owner, path, reason):
        game = self.inv.groups["games"][owner]
        game.setdefault("evidence", []).append({"path": str(path), "kind": ctx.key, "reason": reason})
        if ctx.install:
            uses = self.inv.groups["installs"][ctx.install]["uses"]
            if game["copy"] not in uses:
                uses.append(game["copy"])
        return replace(ctx, owner=owner)

    def build(self, ctx, path, marker):
        data = self.inv.read(marker)
        raw = data.get("project")
        source = Path(raw) if isinstance(raw, str) and raw else None
        ctx = replace(ctx, key="build", marked=False)
        if source and self.inv.policy.excluded(source):
            return ctx
        game = self.inv.groups["games"].get(source)
        if (game and game["id"] == data.get("id") and data.get("platform") in ("web", "windows")):
            return self.associate(replace(ctx, marked=True), source, path, "构建标记中的工程绝对路径和 ID 一致")
        if not (ctx.install and source and any(source.is_relative_to(ctx.install / folder)
                                              for folder in ("Engine/examples", "Engine/games"))):
            self.inv.note(path, "unconfirmed_build", "构建标记未匹配到工程副本，不按 ID 推断。")
        return ctx

    def folder(self, ctx, path, names):
        if ctx.key == "userdata" or path in self.inv.protected or private(path):
            return replace(ctx, key="userdata")
        if path in self.owners:
            key = self.owners[path]
            ctx = Context(path, key, path if key == "installation" else ctx.install)
        name = path.name.lower()
        if path in self.outputs:
            output = self.outputs[path]
            output.present = True
            return replace(ctx, key="play", output=output)
        if ctx.key in ("sdk", "git", "materials") or ctx.output:
            return ctx
        if name == ".git":
            return replace(ctx, key="git")
        if ctx.install:
            engine = ctx.install / "Engine"
            if name.startswith("emsdk") and path.parent in (engine / ".tools", engine / ".local/tools"):
                return replace(ctx, key="sdk")
            if path == engine / "toolchain/build":
                return ctx  # Source modules, not a compiler output directory.
        if path in self.inv.generated:
            ctx = replace(ctx, key=GENERATED[self.inv.generated[path]])
        elif ctx.key == "other" or (ctx.key in ("content", "installation") and path != ctx.owner):
            if name in ("reports", "reviews"):
                ctx = replace(ctx, key="reports")
            elif name in ("build", ".cache") or (path.parent.name == ".local" and name in ("cache", "temp")):
                ctx = replace(ctx, key="build")
            elif name in ("play", "dist") or name.startswith("play-"):
                ctx = replace(ctx, key="metadata")
        if ctx.key == "reports" and name in self.reports:
            return self.associate(ctx, self.reports[name], path, "报告目录中的工程 ID 和副本编号一致")
        if name.endswith(("-windows", "-web")) and ctx.key in ("metadata", "other"):
            return replace(ctx, key="play")
        if ".ifscape-source.json" in names:
            ctx = self.build(ctx, path, names[".ifscape-source.json"])
        elif ctx.key == "build" and ".ifscape-engine" in names and path.parent.name == ".engine":
            ctx = replace(ctx, marked=True)
        if ctx.key == "build" and (".ifscape-incomplete" in names or ".ifscape-compiling" in names):
            self.inv.note(path, "unfinished_build", "构建尚未结束或曾被中断，请待构建完成后重新统计。")
            return replace(ctx, marked=False)
        return ctx

    def launcher(self, path, ctx):
        hashes = self.inv.launchers[ctx.install]
        expected = hashes.get(path.name) if isinstance(hashes, dict) else None
        if not expected:
            return
        try:
            if sha256(self.inv.policy.guard(path)) == expected:
                return
        except (OSError, Problem):
            pass
        self.inv.groups["installs"][ctx.install]["status"] = "changed"
        self.inv.note(path, "changed_launcher", "启动器与安装清单不符。请核对工作包来源。")

    def count(self, ctx, path, info):
        owner, key = ctx.owner, ctx.key
        if private(path) or path in self.inv.protected:
            key = "userdata"
        if not owner:
            if key == "userdata":
                owner = self.inv.root
                self.inv.groups["others"].setdefault(owner, {"title": "受保护的工作区数据", "path": str(owner)})
            else:
                owner = self.inv.root / path.relative_to(self.inv.root).parts[0]
                self.inv.groups["others"].setdefault(owner, _row(owner))
        if ctx.install:
            physical = self.inv.groups["installs"][ctx.install]["physical"]
            physical["files"] += 1
            physical["bytes"] += info.st_size
        if key != "userdata":
            if path in self.archives:
                key = "zip"
                output = self.archives[path]
                output.archive_size.update(files=1, bytes=info.st_size)
                if _verified(self.inv, path, info, output.receipt):
                    output.archive = "verified"
                else:
                    output.archive = "changed"
                    self.inv.note(path, "changed_archive", "归档与清单不符，请核对历史交付。")
            elif key in ("other", "metadata") and path.suffix.lower() == ".zip":
                key = "zip"
                self.inv.note(path, "missing_manifest", "未匹配到发行清单，归档保留待核对。")
            elif (key in ("content", "metadata") and path.suffix.lower() in (".cmd", ".bat", ".ps1")
                  and (key == "metadata" or path.parent == owner) and owner in self.inv.groups["games"]):
                key = "metadata"
                game = self.inv.groups["games"][owner]
                game.setdefault("evidence", []).append({"path": str(path), "kind": key,
                                                        "reason": "同目录的脚本线索，未读取或执行。"})
            elif path.name.lower() in ("ifscape.exe", "ifscape.cli.exe") and path.parent == ctx.install:
                self.launcher(path, ctx)
        if ctx.output:
            ctx.output.file(self.inv, path, info, key)
        bucket = self.counts[owner][key]
        bucket["files"] += 1
        bucket["bytes"] += info.st_size
        if key == "build" and ctx.marked and path.suffix.lower() in (".obj", ".lib", ".pch", ".o", ".a"):
            bucket["estimatedBytes"] += info.st_size

    def run(self):
        pending = [(self.inv.root, Context(key="userdata") if self.inv.hidden(self.inv.root) else Context())]
        while pending:
            path, parent = pending.pop()
            items = list(self.inv.entries(path, measure=True))
            ctx = self.folder(parent, path, {item.name.lower(): item for item, _ in items})
            for item, info in items:
                if stat.S_ISDIR(info.st_mode):
                    pending.append((item, ctx))
                else:
                    self.count(ctx, item, info)
        checks = {p: output.result(self.inv) for p, output in self.outputs.items()}
        for game in self.inv.groups["games"].values():
            if "evidence" in game:
                game["evidence"].sort(key=lambda item: item["path"])
            for output in game["outputs"]:
                path = Path(output["path"])
                output.update(integrity=checks[path], expandedSize=self.outputs[path].expanded_size,
                              archiveSize=self.outputs[path].archive_size)
        for app in self.inv.groups["installs"].values():
            app["uses"].sort()
        totals = defaultdict(_empty)
        for name, rows in self.inv.groups.items():
            for path, row in rows.items():
                groups = self.counts[path]
                for key in DEFAULTS.get(name, ()):
                    groups.setdefault(key, _empty())
                for key, bucket in groups.items():
                    _add(totals[key], bucket)
                _finish(row, groups)
        result = {"readOnly": True, "reclaimableBytes": 0,
                  "basis": "普通文件逻辑字节，按归属只计一次。已关联构建和报告计入工程，安装目录总量不可再相加。"}
        result["total"] = _finish(result, totals)
        return result


def measure(inventory: Inventory):
    return Meter(inventory).run()
