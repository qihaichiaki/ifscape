"""Read-only SHA-256 comparison of the Web SDKs in independent workbenches."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from toolchain.workspace import locations, workspace
from toolchain.workspace.inventory import Inventory, private
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, read_object


def _possible_state(name):
    # Treat even matching sysroot members conservatively. Ordinary matches
    # are candidates for an experiment, not proof of read-only compatibility.
    path = Path(name)
    return (name.startswith("upstream/emscripten/cache/") or name == ".emscripten"
            or name.endswith((".pyc", ".pyo", ".tmp", ".log"))
            or any(p in ("__pycache__", ".cache") for p in path.parts))


def _size(files, names):
    return {"files": len(names), "bytes": sum(files[key][0] for key in names)}


def _inspect(policy, root, settings):
    catalog = Inventory(policy, root)
    catalog.protected.update(policy.protected())
    for file in settings:
        if policy.guard(file).is_file():
            catalog.local_paths(file)
    if catalog.hidden(root) or catalog.issues:
        raise Problem("protected_path", "请核对安装位置和自定义数据目录后再比较。")
    doc = read_object(policy.guard(root / "package.json"))
    version = doc.get("emsdk")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9][a-zA-Z0-9._-]*", version):
        raise Problem("missing_sdk", "安装清单中没有可识别的 Web SDK 版本。")
    tools = policy.guard(root / "Engine/.local/tools")
    if not tools.is_dir():
        tools = policy.guard(root / "Engine/.tools")
    sdk = policy.guard(tools / ("emsdk-" + version))
    if catalog.hidden(sdk) or not sdk.is_dir():
        raise Problem("missing_sdk", "请在有效的工作包中选择自带的 Web SDK。")
    files = {}
    pending = [sdk]
    while pending:
        for path, info in catalog.entries(pending.pop(), measure=True):
            if private(path) or path in catalog.protected:
                continue
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
                continue
            digest = sha256(policy.guard(path))
            after = path.lstat()
            if (after.st_size != info.st_size or after.st_mtime_ns != info.st_mtime_ns
                    or workspace.redirected(after)):
                raise Problem("sdk_changed", "比较期间文件发生变化，请在编译结束后复查。")
            files[path.relative_to(sdk).as_posix()] = info.st_size, digest
    if not files or catalog.issues:
        raise Problem("partial_sdk", "SDK 中有不可核对的目录或链接，未生成重叠估算。")
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    summary = {"path": str(root), "version": doc.get("version"), "revision": doc.get("revision"),
               "emsdk": version, "treeSha256": hashlib.sha256(encoded).hexdigest(),
               **_size(files, files), "possibleState": _size(files, [k for k in files if _possible_state(k)])}
    return summary, files


def compare(installations):
    started = time.perf_counter()
    policy = workspace.policy()
    roots = [policy.guard(root) for root in installations]
    if len(roots) < 2 or len(set(roots)) != len(roots):
        raise Problem("usage", "请选择至少两个不同的工作包。")
    settings = {locations.settings(), *(p / locations.SETTINGS for p in roots)}
    summaries, pairs = [], []
    for index, root in enumerate(roots):
        row, values = _inspect(policy, root, settings)
        summaries.append(row)
        if not index:
            baseline = values
            continue
        common = baseline.keys() & values.keys()
        same = {key for key in common if baseline[key] == values[key]}
        state = {key for key in same if _possible_state(key)}
        changed = common - same
        removed, added = baseline.keys() - common, values.keys() - common
        pairs.append({"baseline": 0, "compared": index, "sameVersion": summaries[0]["emsdk"] == row["emsdk"],
                      "identical": _size(values, same), "possibleStateMatches": _size(values, state),
                      "otherMatches": _size(values, same - state), "onlyBaseline": _size(baseline, removed),
                      "onlyCompared": _size(values, added), "changedBaseline": _size(baseline, changed),
                      "changedCompared": _size(values, changed),
                      "examples": {k: sorted(v)[:8] for k, v in (("changed", changed), ("onlyBaseline", removed),
                                                                  ("onlyCompared", added))}})
    return {"ok": True, "installs": summaries, "comparisons": pairs, "readOnly": True, "reclaimableBytes": 0,
            "basis": "同一相对路径逐文件核对长度与 SHA-256。可写区为保守分类，相同内容不代表可以共享或删除。",
            "elapsedMs": round((time.perf_counter() - started) * 1000)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installations", nargs="+", type=Path, help="installed workbenches, baseline first")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = compare(args.installations)
    except (OSError, Problem) as exc:
        result = {"ok": False, "error": {"code": getattr(exc, "code", "io"), "message": str(exc)}}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    elif not result["ok"]:
        print(result["error"]["message"], file=sys.stderr)
    else:
        for i, app in enumerate(result["installs"]):
            print(f"{i}  {app['path']}  ·  SDK {app['emsdk']}  ·  {app['files']:,} 文件，{app['bytes']:,} 字节")
        for pair in result["comparisons"]:
            print(f"0 ↔ {pair['compared']}  ·  相同 {pair['identical']['files']:,} 文件，"
                  f"{pair['identical']['bytes']:,} 字节，其中可能写入 {pair['possibleStateMatches']['bytes']:,} 字节。")
        print(result["basis"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
