"""Offline mixing is an explicit Windows inspect option, never stored in a route."""
import tempfile
import unittest
import wave
from pathlib import Path

from apps.cli.app import parser
from toolchain.projects.project import ROOT, Problem, Project, scratch_dir, write_json
from toolchain.inspection.replay import compose
from toolchain.sessions.runner import _store_wave


class MixAudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="mix-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "run.json"
        self.game = Project.load(str(ROOT / "tests/fixtures/platform2d"))
        self.script = {"steps": [{"op": "tap", "key": "J"}]}
        write_json(self.path, self.script)

    def make(self, *options):
        args = parser().parse_args(["inspect", str(self.game.path), "--script", str(self.path), *options])
        return compose(self.game, args, self.path)

    def test_explicit_and_independent_from_request_log(self):
        self.assertNotIn("mixAudio", self.make("--track-audio"))
        mixed = self.make("--headless", "--mix-audio")
        self.assertTrue(mixed["mixAudio"])
        self.assertNotIn("trackAudio", mixed)
        with_events = self.make("--mix-audio", "--track-audio", "--until", "1")
        self.assertTrue(with_events["mixAudio"] and with_events["trackAudio"])

    def test_refuses_other_clocks_and_implicit_options(self):
        for options in [("-p", "web"), ("--pace", "1:2")]:
            with self.assertRaisesRegex(Problem, "Windows"):
                self.make("--mix-audio", *options)
        write_json(self.path, dict(self.script, mixAudio=True))
        with self.assertRaisesRegex(Problem, "outside"):
            self.make()
        write_json(self.path, {"steps": [{"op": "benchmark", "frames": 10}]})
        with self.assertRaisesRegex(Problem, "benchmark"):
            self.make("--mix-audio")

    def test_wave_capture_is_private_and_sample_aligned(self):
        write_json(self.path, dict(self.script, _wave=True))
        with self.assertRaisesRegex(Problem, "study --wav"):
            self.make()
        source, out = self.path.parent / "raw.wav", self.path.parent / "result.wav"
        with wave.open(str(source), "wb") as pcm:
            pcm.setparams((2, 2, 48000, 0, "NONE", ""))
            pcm.writeframes(b"\x01\x00\xff\xff" * 1600)
        valid = {"ticks": 2, "mixedFrames": 1600, "sampleRate": 48000}
        for bad in [None, {}, dict(valid, ticks=3), dict(valid, mixedFrames=800), dict(valid, sampleRate=44100)]:
            with self.subTest(metadata=bad), self.assertRaises(Problem):
                _store_wave(source, out, bad)
            self.assertFalse(out.exists())
        _store_wave(source, out, valid)
        self.assertEqual(out.read_bytes(), source.read_bytes())
        with self.assertRaises(FileExistsError):
            _store_wave(source, out, valid)
        for content in [out.read_bytes()[:-1], b"FORM" + out.read_bytes()[4:]]:
            source.write_bytes(content)
            with self.assertRaises(Problem):
                _store_wave(source, out, valid)
