"""Cross-check a local test batch before publishing the offline review."""
from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit

from toolchain.build.package import inventory, sha256
from toolchain.projects.project import VERSION, read_object
from toolchain.sessions.runner import png_size


PLATFORMS = ("windows", "web")
PLAYERS = {f"{game}-{host}" for game in ("tide", "vale") for host in PLATFORMS}
EXTERNAL = {"lumenrelay-" + host for host in PLATFORMS}

# Frozen v0.1.1 distribution SHA256SUMS.txt and its Review/traces/*.json.
# A relocated --verify-only run has neither the old releases nor a Git checkout.
# Values are ZIP SHA-256, recording SHA-256, recorded ticks.
LEGACY_011 = {
    "tide-windows": ("dc200015330dcb0d0f3405dad5a86d7a05655e9aa1cf5fbc9f141744b232eb25",
                     "5d921ab955bf6c08274e777ba3ae1f989e85517353c868153ab77feb9144c6c1", 97),
    "tide-web": ("60325a18760cfb3c58aca8d38b3e99378ef86a7a6a3d2d89613e3c0b26ddd2b5",
                 "15c39a91c92e1abb7372cc501c68ca500e5a78d9c05fb4fd48f46344066a41c0", 33),
    "vale-windows": ("18581c8b62fb3db266aadc846dbd370a7d2250c7085d5d0a40ed54d79acbe71b",
                     "afaa46d60b8eed4db0c24e66c602de15f196add9f35c6fb76ded6b7a5a2fd206", 97),
    "vale-web": ("83c4f9fc4ba336baa40a7722d075ba2748fc4a39e8670a6811b9e570ada6ff41",
                 "e81b04ed5eb5152a1e83776d7184db9e50632b985d5970e031ede7a5ed490501", 33),
}

LEGACY_020 = {
    "tide-windows": ("22cbce22be319beb7d28ab9b53dd58858619fa395d67a3ec99d2b2ba31683738",
                      "183f0a7be2925f8fd24a3e252c4231554cc7cd54e94904272c3631c98a070b84", 97),
    "tide-web": ("c7ecb2444e0de2c8a1b2158744142766a63f9d8eb0571b254888e6b20b96b453",
                  "7140ee9fbff7e3c65271fad7c8c1e0a3cb725c45ab5812b1807e69f03ba63aa4", 33),
    "vale-windows": ("8fac681ef05bc4d842a99b195ec77e2f83d726688bc7f4848182894c3aa8ced5",
                      "92870a6b76edd1f6a1d18058aca713aca18ded9259b3bae45601a7138abff22d", 97),
    "vale-web": ("d7947e7117aa826e54133815dad35f539b5af8d0255ea522444c4c2bb6133107",
                  "46271d5a0c41e11dfae59b6948efb37a6b77fb435ed9a7670279e2976cef6aeb", 33),
}
LEGACY = {"0.1.1": LEGACY_011, "0.2.0": LEGACY_020}

# v0.3.0 shipped ordinary games without a replay API. Its original Source
# supplies matching test hosts. Never feed these recordings to release EXEs.
STUDIO_REVISION_030 = "9c5d3828edee83d38a3bd3dac8ca06997e390361"
STUDIO_SUMS_030 = "c7f15997bb02ee037c302ac9c45fbd85163563fff0b69dd641fe2e060f2636f0"
# Canonical hash of Review/players.json hostPrograms, limited to tide and vale.
HOST_PROGRAMS_030 = "512a5a302e424b49b0db8ce48dfd2aca572862fd74238344598748b4841019d8"
IDENTITIES_030 = {
    "tide": "9a58be5a7a6c036182e07f9ec6515c51c1e3d05877faf35ed37644a457d20f97",
    "vale": "bc90bc6eacf3960aaedf52f813429637ea4b3515fff8848683dfa55efe127b67",
    "skyway": "eebeb3e023db0ebed2a5af28560d91b44e72a9989624d80c5e41d18c564ce461",
}
TRACES_030 = {
    "tide-windows": ("b02dfa993a3b01071475dc3f70f3373c418214217e2801534aa226fc1c180b68", 97),
    "tide-web": ("5e5839fcd38adaf9afb32927be60f9143ea2c8157f1766330cddc02632ea9177", 33),
    "vale-windows": ("c75f41ba06fecb9db564da64de64fe6f36f1e9af89f155eaa119604527ebbc0d", 97),
    "vale-web": ("4862c5364ad062a257e500cc458b415a9601eebc89b2ee648335cd475db99c57", 33),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def personal(name: str):
    name = name.casefold()
    return (bool({"feedback", "userdata", ".ifscape.local.json", ".ifscape.local.json.lock",
                  ".ifscape-engine.json", ".ifscape-sessions"} & set(name.split("/")))
            or name.endswith((".iffeedback", ".iffeedback.json")))


def check_text_locations(root: Path, files):
    """Reject absolute workstation paths before publishing or opening an offline review."""
    drive = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+")
    for name in files:
        path = root / name
        if path.suffix.casefold() in {".json", ".jsonl", ".md", ".html", ".txt", ".csv", ".log"}:
            require(not drive.search(path.read_text(encoding="utf-8")), f"Machine path in report: {name}")


def report_files(reports: Path):
    files = inventory(reports)
    check_text_locations(reports, files)
    for name in files:
        require(not personal(name) and name.casefold() != "evidence.json" and
                name.split("/")[0].casefold() not in {".git", "build", "dist", "reviews"},
                f"Private or reserved report entry: {name}")
    return files


def check_legacy(report, players, previous="0.1.1"):
    """Check the full tests/compatibility/legacy_inputs.py matrix against published ZIP bytes."""
    reference = LEGACY[previous]
    expected = PLAYERS | EXTERNAL
    for game in ("skyway", "tidal"):
        pair = {f"{game}-{host}" for host in PLATFORMS}
        if pair & players.keys():
            expected |= pair
    require(report["ok"] and report["previous"] == previous and report["packages"].keys() == expected
            and expected <= players.keys() and report["previousPackages"].keys() == report["traces"].keys() == PLAYERS,
            "Incomplete legacy player or recording inventory")
    for name, item in report["packages"].items():
        status = item["ordinary"]
        require(item["sha256"] == players[name] and status["version"] == VERSION
                and f"{status['project']}-{status['platform']}" == name and status["playtest"] is False
                and status["developmentMetadata"] is False and not any(status["released"].values()),
                f"Ordinary player mismatch in legacy tests: {name}")

    check_trace_matrix(report, players, previous, reference, ordinary=len(expected))


def check_trace_matrix(report, players, previous, reference, *, ordinary):
    """The same simulation and release-count requirements apply to rebuilt hosts."""
    comparisons = []

    def checked(stats, tolerance, name):
        require(stats["ok"] and stats["changed"] == 0 and stats["compared"] > 0
                and stats["tolerance"] == tolerance and 0 <= stats["maxAbsoluteDelta"] <= tolerance,
                f"Legacy simulation mismatch: {name}")
        comparisons.append(stats)

    for name, (old_zip, digest, ticks) in reference.items():
        game, source = name.rsplit("-", 1)
        trace = report["traces"][name]
        require(report["previousPackages"][name]["sha256"] == old_zip and trace.get("scriptSha256") == digest
                and trace["ticks"] == ticks and trace["targets"].keys() == set(PLATFORMS)
                and trace["crossPlatform"].keys() == {"previous", "current"},
                f"Wrong v{previous} player or recording: {name}")
        for host, target in trace["targets"].items():
            stem = f"{game}-{host}"
            require(target["sameHostAsRecording"] is (host == source), f"Wrong recording origin: {name}")
            for key, version, archive in (("previous", previous, reference[stem][0]),
                                          ("current", VERSION, players[stem])):
                run = target[key]
                require(run["version"] == version and run["packageSha256"] == archive and run["frame"] == ticks
                        and run["released"].get("sessionActive") is False and not any(run["released"].values()),
                        f"Legacy replay mismatch: {name} on {key} {stem}")
            checked(target["comparison"], 0, name)
        for stats in trace["crossPlatform"].values():
            checked(stats, .0001, name)
    counts = {"ordinaryPlayers": ordinary, "recordings": 4, "replays": 16, "upgrades": 8, "crossPlatform": 8,
              "compared": sum(c["compared"] for c in comparisons), "changed": 0,
              "maxAbsoluteDelta": max(c["maxAbsoluteDelta"] for c in comparisons)}
    require(all(report["counts"].get(k) == v for k, v in counts.items()), "Legacy replay count mismatch")


def packages(reports: Path, source_hash: str, extras=None):
    """Return the actual tested revision and the ZIP hashes independently recorded by the tests."""
    def load(name):
        item = read_object(reports / (name + ".json"))
        require(item["version"] == VERSION and item.get("ok", True), f"Wrong version or failure: {name}")
        return item

    build, games, compat, dev = map(load, ("build", "games", "compatibility", "development"))
    revision = build["revision"]
    require(isinstance(revision, str) and re.fullmatch("[0-9a-f]{40,64}", revision)
            and revision == compat["revision"] == dev["revision"], "Different build revisions in local reports")
    require(games["ok"] and games["packages"].keys() == PLAYERS and compat["packages"].keys() == EXTERNAL
            and compat["sourceUnchanged"] and compat["parity"]["ok"], "Expected six successful players")
    players = {name: item["sha256"] for name, item in {**games["packages"], **compat["packages"]}.items()}
    compiled = {f"{x['project']}-{x['platform']}": x["sha256"] for x in build["builds"]}
    compiled.update({"lumenrelay-" + p: x["sha256"] for p, x in compat["builds"].items()})
    measured = {name: item["sha256"] for name, item in load("benchmark")["players"].items()}
    require(compiled == players == measured, "Build, test and benchmark player archives differ")
    require(compat["legacy"].keys() == PLAYERS, "Missing legacy replays")
    for name, item in compat["legacy"].items():
        require(item["packageSha256"] == players[name] and item["assertions"] > 0
                and not any(item["released"].values()), f"Legacy replay mismatch: {name}")
    recording = load("recording")
    for name, report in (("recording", recording), ("realtime", load("realtime"))):
        tested = {stem: item["sha256"] for stem, item in report.get("packages", {}).items()}
        require(report["ok"] and tested == {stem: players[stem] for stem in PLAYERS},
                f"{name} must use the same four release ZIPs as games.json")
    traces = recording["results"]
    require(traces.keys() == PLAYERS, "Missing cross-platform recordings")
    for name, item in traces.items():
        trace = reports / "traces" / (name + ".json")
        data = read_object(trace)
        require(item["script"] == trace.name and item["bytes"] == trace.stat().st_size
                and item["ticks"] == data["recordedTicks"] and data["recordedWith"] == VERSION
                and item.get("scriptSha256") == sha256(trace),
                f"Changed recording: {name}")
    inputs = load("input-edges")
    for host in PLATFORMS:
        old = compat["packages"]["lumenrelay-" + host]["legacyRecording"]
        require(old["ok"] and not any(old["released"].values()), f"Legacy recording mismatch: {host}")
        require(inputs["packages"][host]["sha256"] == players["tide-" + host]
                and inputs["glide"]["packages"]["vale-" + host]["sha256"] == players["vale-" + host],
                f"Input tests used different archives: {host}")
    if (reports / "soak.json").is_file():
        soak = load("soak")
        for name, digest in players.items():
            game, host = name.rsplit("-", 1)
            session = soak["games"][game]
            require(session["packages"][host]["sha256"] == digest
                    and session[host]["elapsedSeconds"] >= soak["durationSeconds"]
                    and not any(session[host]["released"].values()), f"Incomplete soak: {name}")
    if (reports / "upgrade-parity.json").is_file():
        pairs = load("upgrade-parity")["players"]
        require(pairs.keys() == players.keys(), "Missing upgrade comparison")
        for name, item in pairs.items():
            require(item["current"]["sha256"] == players[name] and item["cases"]
                    and all(c["state"]["ok"] and all(s["ok"] for s in c["captures"].values())
                            for c in item["cases"].values()), f"Changed behavior: {name}")
    kit = load("devkit")
    require(kit["ok"] and kit["devkit"]["ok"] and kit["source"]["sourceSha256"] == source_hash,
            "Run tests/e2e/offline.py --source with the exact Source ZIP before exporting")
    showcase = load("showcase")
    bundles = load("bundles")["releases"]
    require(len(bundles) == 2 and {x["platform"] for x in bundles} == set(PLATFORMS), "Missing showcase")
    for item in bundles:
        host = item["platform"]
        name = f"Ifscape-v{VERSION}-{host.capitalize()}"
        require(item["archive"] == name + ".zip" and item["sha256"] == showcase[host]["sha256"],
                f"Wrong showcase archive: {host}")
        players[name] = item["sha256"]
    require(dev["ok"] and dev["packages"], "Missing development player tests")
    if extras is not None:
        require(set(extras) == dev["packages"].keys(), "Different development package list")
    for name, item in dev["packages"].items():
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name) and
                name.casefold() not in {k.casefold() for k in (*players, f"Ifscape-v{VERSION}-Source",
                                                               f"Ifscape-v{VERSION}-Review")},
                f"Invalid development archive name: {name}")
        players[name] = item["sha256"]
    require(all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h) for h in players.values()),
            "Missing or invalid package SHA-256")
    check_legacy(load("legacy"), players)
    # Recompute the release-specific development inventory from the underlying
    # tests on both export and independent verification of a relocated Review.
    from scripts.cocreation import collect
    require(dev == collect(reports), "Co-creation report changed since it was assembled")
    return revision, players, kit["devkit"]


def check_media(root: Path, files: dict):
    """Every archived PNG must match the bytes recorded when it was captured."""
    expected = {}

    def add(name, digest):
        require(name.lower().endswith(".png") and expected.setdefault(name, digest) == digest,
                f"Conflicting image records: {name}")

    for report, folder in (("games.json", "screenshots"), ("compatibility.json", "lumen")):
        for stem, record in read_object(root / report)["packages"].items():
            platform = stem.rsplit("-", 1)[1]
            for frame, shot in record["captures"].items():
                add(f"{folder}/{platform}/{frame}.png", shot["sha256"])
    showcase = read_object(root / "showcase.json")
    games = read_object(root / "soak.json")["games"] if "soak.json" in files else {}
    for host in PLATFORMS:
        for item in (showcase, *games.values()):
            shot = item[host]["screenshot"]
            add(shot["file"], shot["sha256"])
    if "renderer/verification.json" in files:
        renderer = read_object(root / "renderer/verification.json")
        require(renderer["ok"], "Renderer verification failed")
        for host, item in renderer["platforms"].items():
            for name, digest in item["hashes"].items():
                add(f"renderer/screenshots/{host}/{name}.png", digest)
    if "runtime/runtime.json" in files:
        runtime = read_object(root / "runtime/runtime.json")
        require(runtime["version"] == VERSION, "Wrong runtime version")
        for host, item in runtime["platforms"].items():
            for name, shot in item["captures"].items():
                add(f"runtime/screenshots/{host}/{name}.png", shot["sha256"])
    if "tutorial/summary.json" in files:
        tutorial = read_object(root / "tutorial/summary.json")
        require(tutorial["ok"] and tutorial["version"] == VERSION, "Wrong tutorial version or failure")
        for player in tutorial["players"].values():
            for shot in player["captures"].values():
                add("tutorial/" + shot["name"], shot["sha256"])
    if "templates/summary.json" in files:
        for item in read_object(root / "templates/summary.json")["cases"]:
            require(item["engine"] == VERSION and item["samePngAfterExtraction"]
                    and item["identicalStateFieldsAfterExtraction"] > 0,
                    f"Template mismatch: {item['image']}")
            add("templates/" + item["image"], item["imageSha256"])
    for name, digest in read_object(root / "development.json").get("images", {}).items():
        add(name, digest)
    if "studio/captures.json" in files:
        from scripts.studio_evidence import images
        for name, digest in images(root):
            add(name, digest)
    actual = {k for k in files if k.lower().endswith(".png")}
    require(actual == expected.keys(), f"Unexpected or missing images: {actual ^ expected.keys()}")
    for name, digest in expected.items():
        require(files[name]["sha256"] == digest, f"Screenshot changed: {name}")
        png_size((root / name).read_bytes())
    return len(expected)


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.anchors = set()
        self.in_data = False
        self.data = None

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for key, value in attrs if key in {"href", "src"} and value)
        self.anchors.update(value for key, value in attrs if key == "id")
        if tag == "script" and dict(attrs).get("id") == "evidence":
            self.in_data = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_data = False

    def handle_data(self, data):
        if self.in_data:
            self.data = json.loads(data)


def check_links(root: Path, files: dict, *, compare_page=False):
    """Validate paths against the archive's exact spelling, even on Windows."""
    require("index.html" in files, "Missing index.html")
    gallery = "index.html"
    if "studio/captures.json" in files:
        gallery = "games.html"
        require(gallery in files and "STUDIO.md" in files, "Missing Studio or classic player gallery")
        if compare_page:
            from scripts.studio_report import pages as studio_pages
            for name, text in studio_pages(root).items():
                require((root/name).read_bytes() == text.encode("utf8"), "Regenerate " + name)
    if compare_page and "examples/packages.json" in files:
        from scripts.cocreation import pages
        for name, text in pages(root, read_object(root / "development.json")).items():
            require((root / name).read_bytes() == text.encode("utf-8"), f"Regenerate {name} with scripts/cocreation.py")
    for name in files:
        if not name.lower().endswith((".html", ".md")):
            continue
        text = (root / name).read_text(encoding="utf-8")
        page = None
        if name.lower().endswith(".md"):
            links = re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", text)
        else:
            page = _Links()
            page.feed(text)
            page.close()
            links = page.links
            if name == gallery:
                data = page.data
                require(data and data["version"] == VERSION and data["frames"], "Missing or stale offline gallery")
                if compare_page:
                    from scripts.review import collect
                    require(data == json.loads(json.dumps(collect(root))), "Regenerate index.html with scripts/review.py")
                links.extend(data["links"])
                for report in ("repeat", "devkit"):
                    if data[report]:
                        links.append("repeatability.json" if report == "repeat" else "devkit.json")
                for frame in data["frames"]:
                    links.extend(f"{frame['directory']}/{host}/{frame['id']}.png" for host in PLATFORMS)
        for link in links:
            if link.startswith("#"):
                require(page is None or unquote(link[1:]) in page.anchors, f"Missing anchor in {name}: {link}")
                continue
            if link.startswith("data:image/"):
                continue
            url = urlsplit(link)
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
            require(not url.scheme and not url.netloc and target in files, f"Broken offline link in {name}: {link}")
