#!/usr/bin/env python3
"""Tests for measures.py (window clipping, dominant label, switches)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import measures                                          # noqa: E402

SPANS = [
    {"group": "g", "label": "a", "t0": 0, "t1": 40},
    {"group": "g", "label": "b", "t0": 40, "t1": 60},
    {"group": "g", "label": "a", "t0": 60, "t1": 62, "sub": "s1", "actor": "p1"},
    {"group": "h", "label": "x", "t0": 10, "t1": 90},
]


class TestWindowClip(unittest.TestCase):
    def test_straddling_edges(self):
        clipped = measures.window_clip(SPANS, 30, 61)
        self.assertEqual([(sp["label"], a, b) for sp, a, b in clipped],
                         [("a", 30, 40), ("b", 40, 60), ("a", 60, 61), ("x", 30, 61)])

    def test_zero_length_window(self):
        self.assertEqual(measures.window_clip(SPANS, 30, 30), [])
        self.assertEqual(measures.window_clip(SPANS, None, 30), [])

    def test_open_span_ignored(self):
        self.assertEqual(measures.window_clip([{"t0": 1, "t1": None}], 0, 10), [])


class TestLabelSeconds(unittest.TestCase):
    def test_rollups(self):
        per_label, per_sub, per_actor = measures.label_seconds(SPANS, "g", 0, 100)
        self.assertEqual(per_label, {"a": 42.0, "b": 20.0})
        self.assertEqual(per_sub, {("a", "s1"): 2.0})
        self.assertEqual(per_actor, {("a", "p1"): 2.0})

    def test_second_level(self):
        spans = SPANS + [
            {"group": "g", "label": "a", "t0": 70, "t1": 75, "sub": "s1", "sub2": "d1"},
            {"group": "g", "label": "a", "t0": 80, "t1": 81, "sub2": "orphan"}]
        self.assertEqual(measures.sub2_seconds(spans, "g", 0, 100),
                         {("a", "s1", "d1"): 5.0})
        self.assertEqual(measures.sub2_seconds(spans, "g", 72, 100),
                         {("a", "s1", "d1"): 3.0})
        _, per_sub, _ = measures.label_seconds(spans, "g", 0, 100)
        self.assertEqual(per_sub, {("a", "s1"): 7.0})   # first level includes it

    def test_other_group_excluded(self):
        per_label, _, _ = measures.label_seconds(SPANS, "h", 0, 100)
        self.assertEqual(per_label, {"x": 80.0})


class TestDominant(unittest.TestCase):
    def test_majority_and_ties(self):
        self.assertEqual(measures.dominant_label({"a": 42.0, "b": 20.0}), "a")
        self.assertIsNone(measures.dominant_label({}))
        self.assertIsNone(measures.dominant_label({"a": 5.0, "b": 5.0}),
                          "tie -> None under the default policy")
        self.assertIn(measures.dominant_label({"a": 5.0, "b": 5.0}, "first"),
                      ("a", "b"))


class TestSwitches(unittest.TestCase):
    def test_switches(self):
        self.assertEqual(measures.switch_count(SPANS, "g", 0, 100), 2)  # a->b->a
        self.assertEqual(measures.switch_count(SPANS, "g", 0, 41), 1)   # a->b
        self.assertEqual(measures.switch_count(SPANS, "g", 0, 10), 0)
        same = [{"group": "g", "label": "a", "t0": 0, "t1": 10},
                {"group": "g", "label": "a", "t0": 20, "t1": 30}]
        self.assertEqual(measures.switch_count(same, "g", 0, 100), 0,
                         "same-label adjacency is not a switch; gaps do not reset")


if __name__ == "__main__":
    unittest.main()
