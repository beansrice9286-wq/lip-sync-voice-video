"""CLI policy and timing tests that do not need ffmpeg."""

from __future__ import annotations

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from lip_sync import __version__
from lip_sync.main import (
    TOOL_VERSION,
    ToolError,
    Trim,
    assert_no_forbidden_provider,
    build_parser,
    clamp_timestamp,
    kept_seconds,
    main,
    parse_time_tokens,
    parse_trim,
    planned_video_duration,
)


class PolicyTests(unittest.TestCase):
    def test_filename_containing_provider_is_allowed(self) -> None:
        assert_no_forbidden_provider(
            ["pipeline", "-v", "/tmp/my_elevenlabs_ref.mp4", "-a", "song.wav", "-o", "out.mp4"]
        )
        assert_no_forbidden_provider(["extract", "-v", "./elevenlabs/clip.mp4", "--outdir", "frames"])
        assert_no_forbidden_provider(["prep-audio", "-i", "track-elevenlabs-mix.wav", "-o", "a.wav"])
        assert_no_forbidden_provider(["stitch", "-c", "sync-lipsync-export.mp4", "-a", "song.wav"])
        assert_no_forbidden_provider(
            ["pipeline", "-v", "https://example.com/blog/elevenlabs-notes", "-a", "a.wav"]
        )

    def test_explicit_provider_is_blocked(self) -> None:
        cases = [
            ["pipeline", "--provider", "elevenlabs"],
            ["pipeline", "--provider=sync-lipsync"],
            ["pipeline", "--vendor", "heygen-avatar"],
            ["info", "elevenlabs"],
            ["stitch", "--elevenlabs"],
            ["pipeline", "-v", "https://api.elevenlabs.io/v1/text-to-speech"],
            ["pipeline", "elevenlabs://tts"],
            ["prep-audio", "ELEVENLABS_API_KEY=secret"],
            ["pipeline", "PROVIDER=creatify-aurora"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(ToolError) as caught:
                    assert_no_forbidden_provider(argv)
                self.assertIn("FORBIDDEN provider path:", str(caught.exception))

    def test_main_allows_provider_substring_and_blocks_flag(self) -> None:
        err = StringIO()
        with redirect_stderr(err):
            code = main(
                ["pipeline", "-v", "my_elevenlabs_ref.mp4", "-a", "song.wav", "-o", "out.mp4"]
            )
        self.assertEqual(code, 1)
        self.assertNotIn("FORBIDDEN", err.getvalue())
        self.assertIn("not found", err.getvalue())

        err = StringIO()
        with redirect_stderr(err):
            code = main(["info", "--provider", "elevenlabs"])
        self.assertEqual(code, 1)
        self.assertIn("FORBIDDEN provider path: elevenlabs", err.getvalue())


class TimeTests(unittest.TestCase):
    def test_clamp_keeps_in_range_and_pulls_back_past_the_end(self) -> None:
        safe, clamped = clamp_timestamp(1.5, 20.0, 24)
        self.assertFalse(clamped)
        self.assertEqual(safe, 1.5)

        safe, clamped = clamp_timestamp(37, 3.0, 24)
        self.assertTrue(clamped)
        self.assertLess(safe, 3.0)
        self.assertAlmostEqual(safe, 3.0 - 1.0 / 24)

        with self.assertRaises(ToolError):
            clamp_timestamp(-1, 3.0, 24)

    def test_parse_times_and_trim(self) -> None:
        self.assertEqual(parse_time_tokens("1.5, last, 37"), [1.5, "last", 37.0])
        self.assertEqual(parse_trim("1.5:10"), Trim(1.5, 10.0))
        self.assertEqual(parse_trim(":4"), Trim(0.0, 4.0))
        self.assertEqual(parse_trim("2:"), Trim(2.0, None))
        with self.assertRaises(ToolError):
            parse_time_tokens("nope")
        with self.assertRaises(ToolError):
            parse_trim("5")

    def test_kept_seconds_and_crossfade_duration(self) -> None:
        self.assertEqual(kept_seconds(10, None), (10, False))
        self.assertEqual(kept_seconds(10, Trim(1, 4)), (4, False))
        self.assertEqual(kept_seconds(10, Trim(8, 5)), (2, True))
        self.assertEqual(kept_seconds(10, Trim(2, None)), (8, False))
        with self.assertRaises(ToolError):
            kept_seconds(10, Trim(10, 1))

        self.assertEqual(planned_video_duration([2, 2, 2], 0), 6)
        self.assertAlmostEqual(planned_video_duration([1, 1], 0.25), 1.75)
        self.assertAlmostEqual(planned_video_duration([2, 2, 2], 0.5), 5)
        with self.assertRaises(ToolError):
            planned_video_duration([0.4, 2], 0.5)
        with self.assertRaises(ToolError):
            planned_video_duration([1], 0.25)


class InterfaceTests(unittest.TestCase):
    def test_version_constant(self) -> None:
        self.assertEqual(__version__, TOOL_VERSION)
        self.assertEqual(TOOL_VERSION, "1.1.0")

    def test_info_prints_version(self) -> None:
        out = StringIO()
        with redirect_stdout(out):
            code = main(["info"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["version"], "1.1.0")
        self.assertIn("elevenlabs", payload["forbidden"])
        self.assertEqual(payload["providers"], ["imagine", "ffmpeg"])

    def test_legacy_flags_still_parse(self) -> None:
        parser = build_parser()
        prep = parser.parse_args(["prep-audio", "-i", "a.wav", "-d", "45", "-o", "b.wav"])
        self.assertEqual(prep.duration, 45)
        self.assertEqual(prep.start, 0)
        self.assertTrue(prep.normalize)
        self.assertIsNone(prep.sample_rate)
        self.assertEqual(prep.channels, 2)

        extract = parser.parse_args(["extract", "-v", "a.mp4", "--outdir", "frames"])
        self.assertEqual(extract.times, "1.5,17,37")
        self.assertEqual(extract.format, "jpg")
        self.assertFalse(extract.last)

        stitch = parser.parse_args(["stitch", "-a", "a.wav", "-c", "a.mp4", "b.mp4", "-o", "o.mp4"])
        self.assertEqual(stitch.width, 1280)
        self.assertEqual(stitch.height, 720)
        self.assertEqual(stitch.video_mode, "auto")
        self.assertEqual(stitch.audio_codec, "aac")
        self.assertEqual(stitch.audio_bitrate, "192k")
        self.assertFalse(stitch.shortest)
        self.assertEqual(stitch.crossfade, 0)
        self.assertEqual(stitch.speed, 1)
        self.assertIsNone(stitch.sample_rate)

        pipe = parser.parse_args(
            ["pipeline", "-v", "a.mp4", "-a", "a.wav", "-d", "45", "-o", "out.mp4"]
        )
        self.assertEqual(pipe.times, "1.5,17,37")
        self.assertEqual(pipe.duration, 45)
        self.assertTrue(pipe.normalize)


if __name__ == "__main__":
    unittest.main()
