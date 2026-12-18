"""Offline v0.3.0 upgrade checks with tiny synthetic packages and a complete recording matrix."""
from copy import deepcopy
import hashlib
import unittest
from unittest.mock import patch

from scripts import studio_evidence as checks
from toolchain.build.identity import fingerprint
from toolchain.projects.project import VERSION
from scripts.evidence import IDENTITIES_030, PLATFORMS, STUDIO_REVISION_030, TRACES_030


class UpgradeEvidence(unittest.TestCase):
    def setUp(self):
        traces, previous, current, players, played, sums, programs = {}, {}, {}, {}, {}, {}, {}
        self.hosts = {s: fingerprint(["host", s]) for s in TRACES_030}
        exact = dict(ok=True, compared=1, changed=0, tolerance=0, maxAbsoluteDelta=0)
        for stem in [*TRACES_030, "skyway-dev-windows"]:
            game, host = stem.split("-")[0], stem.rsplit("-", 1)[1]
            profile = "dev" if "-dev-" in stem else "release"
            sums[stem+".zip"] = fingerprint(["old", stem])
            players[stem] = dict(profile=profile, identity=fingerprint(game), sha256=fingerprint(stem))
            if game != "vale":
                played[stem] = dict(previous=dict(profile=profile, identity=IDENTITIES_030[game],
                                                  sha256=sums[stem+".zip"]), current=players[stem].copy())
            if game == "skyway":
                continue
            programs[stem] = {"program": fingerprint(["program", stem])}
            previous[stem] = dict(profile="test", sha256=fingerprint(["rebuilt", stem]), identity=IDENTITIES_030[game],
                                  programs=programs[stem], archivedPrograms=programs[stem], samePrograms=True)
            current[stem] = dict(profile="test", sha256=self.hosts[stem], identity=fingerprint(game))
        for name, (digest, ticks) in TRACES_030.items():
            targets = {}
            for host in PLATFORMS:
                stem = name.split("-")[0]+"-"+host
                row = targets[host] = dict(sameHostAsRecording=stem == name, comparison=exact.copy())
                for key, version, source in (("previous", "0.3.0", previous), ("current", VERSION, current)):
                    row[key] = dict(version=version, frame=ticks, packageSha256=source[stem]["sha256"],
                                    released=dict(sessionActive=False, gpuObjects=0))
            traces[name] = dict(ticks=ticks, scriptSha256=digest, targets=targets,
                                crossPlatform={key: dict(exact, tolerance=.0001) for key in ("previous", "current")})
        saves = {host: dict(events=52, saved=dict(muted=True, best=100), afterToggle=dict(muted=False, best=100))
                 for host in PLATFORMS}
        saves["windows"]["sharedAssociation"] = saves["web"]["sameOrigin"] = True
        upgrade = dict(layoutLeft=287, absentBindings=True, firstFlightKey="V", sameBuildDirectories=[*PLATFORMS, "web-dev"],
                       staleRejected=True, blocked="version_mismatch", preserved=True)
        for label, identity in (("previous", IDENTITIES_030["skyway"]), ("current", fingerprint("skyway"))):
            upgrade[label] = dict(layout=fingerprint("layout"), stamp=identity, feedbackSha256=fingerprint(label),
                                  replays={host: exact.copy() for host in PLATFORMS})
        self.players = players
        self.report = dict(ok=True, version=VERSION, previous="0.3.0", originalRevision=STUDIO_REVISION_030,
                           unchangedProjects=True, ignored=["performance", "resources", "audio", "logs", "version", "generation"],
                           checksums=sums, previousPackages=previous, packages=current, traces=traces,
                           counts=dict(ordinaryPlayers=0, recordings=4, replays=16, upgrades=8, crossPlatform=8,
                                       compared=16, changed=0, maxAbsoluteDelta=0),
                           players=played, saves=saves, upgrade=upgrade)
        # Pin the fixture's own checksums, leaving the production constants intact.
        table = "".join(f"{sums[k]}  {k}\n" for k in sorted(sums))
        pinned = patch.multiple(checks, STUDIO_SUMS_030=hashlib.sha256(table.encode("ascii")).hexdigest(),
                                HOST_PROGRAMS_030=fingerprint(programs))
        pinned.start()
        self.addCleanup(pinned.stop)

    def check(self):
        checks.check_upgrade(self.report, self.hosts, self.players)

    def test_profile_and_original_integrity(self):
        self.check()
        self.assert_rejected("previousPackages.tide-web.profile", "release")
        self.assert_rejected("previousPackages.tide-web.sha256", self.hosts["tide-web"])
        self.assert_rejected("packages.vale-windows.sha256", self.players["vale-windows"]["sha256"])
        self.assert_rejected("previousPackages.vale-web.identity", "a"*64)
        self.assert_rejected("checksums", {})
        self.assert_rejected("players.skyway-dev-windows.previous.sha256", "a"*64)

    def test_recorded_ticks_platforms_and_releases(self):
        self.assert_rejected("traces.tide-web.ticks", 32)
        self.assert_rejected("traces.vale-web.targets.windows.previous.released", {})
        self.assert_rejected("traces.vale-web.targets.windows.previous.released.gpuObjects", 1)
        self.assert_rejected("traces.vale-windows.targets.web.comparison.changed", 1)
        self.assert_rejected("counts.replays", 15)

    def test_preferences_feedback_and_progress(self):
        self.assert_rejected("upgrade.blocked", "")
        self.assert_rejected("upgrade.firstFlightKey", "R")
        self.assert_rejected("upgrade.staleRejected", False)
        self.assert_rejected("upgrade.current.layout", "a"*64)
        self.assert_rejected("upgrade.previous.replays", {})
        self.assert_rejected("saves.windows.afterToggle.best", 0)
        self.assert_rejected("saves.web.sameOrigin", False)

    def assert_rejected(self, path, value):
        with self.subTest(path=path):
            sample = deepcopy(self.report)
            obj = sample
            *fields, key = path.split(".")
            for field in fields:
                obj = obj[field]
            obj[key] = value
            with self.assertRaises(ValueError):
                checks.check_upgrade(sample, self.hosts, self.players)
