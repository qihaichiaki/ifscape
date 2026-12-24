"""Generate a portable offline index of this release batch's measurements and screenshots."""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path
import sys
from urllib.parse import quote

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.evidence import check_players, report_files
from toolchain.projects.project import read_object
from toolchain.workspace.locations import location


def page(root, files):
    batch = read_object(root / "players.json")
    players = batch["packages"]
    check_players(players)
    # The verifier adds its receipt after this page is built. Keep the index reproducible.
    reports = sorted(name for name in files if name.endswith(".json") and name != "verification.json")
    images = sorted(name for name in files if name.endswith(".png"))
    parts = [
        """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">
<title>若境 · 发行核对</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;background:#f6f8fa;color:#192d36;margin:auto;padding:4vw;max-width:72rem}
a{color:#126469;text-underline-offset:.2em}h1,h2{line-height:1.25;margin:1.3em 0 .65em}
ul{padding:0;list-style:none}li,a,p{overflow-wrap:anywhere}
ul,section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:.8rem}
li,section a{background:white;padding:1rem;border:1px solid #dce6e6;border-radius:.6rem;min-width:0}
img{display:block;width:100%;height:auto;margin-bottom:.5rem}
</style></head><body><main><h1>若境 · 发行核对</h1>""",
        f"<p>版本 {escape(batch['version'])} · 提交 <code>{escape(batch['revision'])}</code></p>",
        "<h2>播放器</h2><ul>",
    ]
    for name, player in sorted(players.items()):
        parts.append(f"<li><strong>{escape(name)}</strong><br>{player['bytes'] / 1048576:.2f} MiB</li>")
    parts.append("</ul><h2>检查记录</h2><ul>")
    for name in reports:
        parts.append(f'<li><a href="{quote(name)}">{escape(name)}</a></li>')
    parts.append("</ul><h2>实机截图</h2><section>")
    for name in images:
        url = quote(name)
        parts.append(f'<a href="{url}"><img src="{url}" alt="">{escape(name)}</a>')
    parts.append("</section></main></body></html>")
    return "\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=location("reports") / "local/release")
    root = parser.parse_args().reports
    files = report_files(root)
    output = root / "index.html"
    output.write_text(page(root, files), encoding="utf-8", newline="\n")
    print(output)


if __name__ == "__main__":
    main()
