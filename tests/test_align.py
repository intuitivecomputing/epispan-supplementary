#!/usr/bin/env python3
"""Tests for align.py: lag recovery, confidence gating. Stdlib only."""
import math
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import align                                             # noqa: E402

PPS = 50


def pulse_train(seconds, seed=1):
    """A spiky synthetic peaks list: distinctive bursts over silence."""
    rnd = random.Random(seed)
    n = seconds * PPS
    env = [0.02] * n
    t = 0
    while t < n:
        t += rnd.randint(PPS // 2, PPS * 3)
        width = rnd.randint(2, 10)
        amp = rnd.uniform(0.4, 1.0)
        for i in range(t, min(n, t + width)):
            env[i] = amp * (0.5 + 0.5 * math.sin(i))
    return [[-e, e] for e in env]


def delayed(peaks, delay_s):
    pad = [[0.0, 0.0]] * int(delay_s * PPS)
    return pad + peaks


class TestBestLag(unittest.TestCase):
    def test_recovers_known_delay(self):
        a = pulse_train(30)
        for d in (1.5, 4.0, 0.0):
            b = delayed(a, d)
            res = align.best_lag(a, b, PPS, max_lag_s=20)
            self.assertIsNotNone(res, f"delay {d}")
            lag, conf, _ = res
            self.assertAlmostEqual(lag, d, delta=1.0 / PPS + 0.001,
                                   msg=f"delay {d} -> lag {lag}")
            self.assertGreater(conf, 1.5, f"delay {d} should be confident")

    def test_negative_lag(self):
        a = pulse_train(30, seed=2)
        b = delayed(a, 2.0)
        # swap the roles: now a is 2 s BEHIND b
        res = align.best_lag(b, a, PPS, max_lag_s=20)
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res[0], -2.0, delta=1.0 / PPS + 0.001)

    def test_flat_audio_is_not_confident(self):
        flat = [[-0.1, 0.1]] * (20 * PPS)
        res = align.best_lag(flat, flat, PPS, max_lag_s=10)
        # perfectly flat envelopes have no structure: either no result at all
        # or a low-confidence one -- never a confident lag
        if res is not None:
            self.assertLess(res[1], 2.0)

    def test_unrelated_audio(self):
        a = pulse_train(20, seed=3)
        b = pulse_train(20, seed=4)
        res = align.best_lag(a, b, PPS, max_lag_s=10)
        if res is not None:
            self.assertLess(res[1], 2.0, "unrelated audio must not be confident")

    def test_empty(self):
        self.assertIsNone(align.best_lag([], [], PPS))


class TestEnvelope(unittest.TestCase):
    def test_envelope_and_decimate(self):
        env = align.envelope_from_peaks([[-0.5, 0.2], [-0.1, 0.8]])
        self.assertAlmostEqual(env[0] + env[1], 0.0)     # mean-subtracted
        self.assertEqual(len(align.decimate(list(range(10)), 5)), 2)
        self.assertEqual(align.decimate([1, 2, 3], 1), [1, 2, 3])


class TestActiveRegions(unittest.TestCase):
    """Silence-based segmentation (build_episodes.py --suggest-quiet)."""

    def peaks(self, loud_stretches, total_s, pps=10):
        pk = [[0.0, 0.0]] * (total_s * pps)
        for a, b in loud_stretches:
            for i in range(int(a * pps), int(b * pps)):
                pk[i] = [-0.8, 0.8]
        return pk

    def test_two_encounters_split_at_silence(self):
        pk = self.peaks([(2, 10), (15, 22)], 25)
        self.assertEqual(align.active_regions(pk, 10, min_quiet_s=2.0),
                         [(2.0, 10.0), (15.0, 22.0)])

    def test_short_gaps_are_bridged(self):
        pk = self.peaks([(2, 5), (6, 9)], 12)          # 1 s pause mid-encounter
        self.assertEqual(align.active_regions(pk, 10, min_quiet_s=2.0),
                         [(2.0, 9.0)])

    def test_blips_are_dropped(self):
        pk = self.peaks([(2, 2.3), (10, 15)], 20)
        self.assertEqual(align.active_regions(pk, 10, min_active_s=1.0),
                         [(10.0, 15.0)])

    def test_silence_and_empty(self):
        self.assertEqual(align.active_regions([[0.0, 0.0]] * 100, 10), [])
        self.assertEqual(align.active_regions([], 10), [])


class TestEpisodesFromLog(unittest.TestCase):
    """build_episodes.py --from-log: one suggested episode per log row, with
    times either local to the media (seconds) or wall-clock timestamps."""

    def _run(self, rows, time_base, start_utc=""):
        import argparse
        import csv
        import tempfile
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import build_episodes
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "log.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["id", "s", "e"])
                w.writerows(rows)
            sources = [{"source_id": "log", "type": "event_log", "path": "log.csv"},
                       {"source_id": "cam", "type": "video", "path": "cam.mp4",
                        "start_utc": start_utc}]
            eps = {"episodes": []}
            args = argparse.Namespace(from_log="log", media="cam", id_col="id",
                                      start_col="s", end_col="e",
                                      time_base=time_base, video_root=tmp)
            build_episodes.from_log(args, {}, sources, eps)
            return eps["episodes"]

    def test_source_seconds(self):
        eps = self._run([["t1", "12.5", "40"], ["bad", "x", "y"]], "source")
        self.assertEqual(len(eps), 1)                  # the unparseable row is skipped
        self.assertEqual((eps[0]["t1"], eps[0]["sources"][0]["offset"]), (27.5, 12.5))
        self.assertTrue(eps[0]["review"])

    def test_wall_clock_timestamps(self):
        # timestamps are not numbers: this path used to reject every row
        eps = self._run([["o1", "2026-01-01T10:00:30.500", "2026-01-01T10:01:30.500"],
                         ["o2", "2026-01-01T09:59:50", "2026-01-01T10:00:10"],
                         ["bad", "nonsense", ""]],
                        "utc", start_utc="2026-01-01T10:00:00")
        self.assertEqual([e["episode_id"] for e in eps], ["o1", "o2"])
        self.assertEqual((eps[0]["t1"], eps[0]["sources"][0]["offset"]), (60.0, 30.5))
        # an order logged before the camera started: negative offset, kept
        self.assertEqual(eps[1]["sources"][0]["offset"], -10.0)


if __name__ == "__main__":
    unittest.main()
