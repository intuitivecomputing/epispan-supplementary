#!/usr/bin/env python3
"""Tests for irr.py: seconds-weighted agreement, Cohen's kappa, and the
disagreement worklist. Stdlib only."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import irr                                               # noqa: E402


def sp(group, label, t0, t1):
    return {"group": group, "label": label, "t0": t0, "t1": t1}


class TestSegments(unittest.TestCase):
    def test_labels_and_gaps(self):
        segs = irr.group_segments([sp("g", "a", 2, 5), sp("g", "b", 7, 9)],
                                  "g", 0, 10)
        self.assertEqual(segs, [(0, 2, None), (2, 5, "a"), (5, 7, None),
                                (7, 9, "b"), (9, 10, None)])

    def test_clipping_and_other_groups(self):
        segs = irr.group_segments([sp("g", "a", -5, 3), sp("OTHER", "z", 0, 10)],
                                  "g", 0, 4)
        self.assertEqual(segs, [(0, 3, "a"), (3, 4, None)])

    def test_adjacent_same_label_merge(self):
        segs = irr.group_segments([sp("g", "a", 0, 3), sp("g", "a", 3, 6)],
                                  "g", 0, 6)
        self.assertEqual(segs, [(0, 6, "a")])

    def test_empty_window(self):
        self.assertEqual(irr.group_segments([sp("g", "a", 0, 3)], "g", 5, 5), [])


class TestTimeConfusion(unittest.TestCase):
    def test_exact_seconds(self):
        a = [sp("g", "alpha", 0, 10)]
        b = [sp("g", "alpha", 0, 8), sp("g", "beta", 8, 12)]
        conf = irr.time_confusion(a, b, "g", 0, 12)
        self.assertAlmostEqual(conf[("alpha", "alpha")], 8)
        self.assertAlmostEqual(conf[("alpha", "beta")], 2)
        self.assertAlmostEqual(conf[(None, "beta")], 2)
        self.assertAlmostEqual(sum(conf.values()), 12)
        obs, pos = irr.agreement(conf)
        self.assertAlmostEqual(obs, 8 / 12)
        self.assertAlmostEqual(pos, 8 / 12)      # no both-uncoded weight here

    def test_both_uncoded_counts_as_observed_not_positive(self):
        a = [sp("g", "x", 0, 5)]
        conf = irr.time_confusion(a, a, "g", 0, 10)
        obs, pos = irr.agreement(conf)
        self.assertAlmostEqual(obs, 1.0)          # includes the shared silence
        self.assertAlmostEqual(pos, 1.0)
        conf2 = irr.time_confusion(a, [sp("g", "x", 0, 4)], "g", 0, 10)
        obs2, pos2 = irr.agreement(conf2)
        self.assertAlmostEqual(obs2, 9 / 10)
        self.assertAlmostEqual(pos2, 4 / 5)       # both-None second excluded


class TestKappa(unittest.TestCase):
    def test_textbook_value(self):
        conf = {("y", "y"): 20, ("y", "n"): 5, ("n", "y"): 10, ("n", "n"): 15}
        self.assertAlmostEqual(irr.kappa(conf), 0.4)

    def test_perfect_and_undefined(self):
        self.assertAlmostEqual(irr.kappa({("a", "a"): 3, ("b", "b"): 7}), 1.0)
        self.assertIsNone(irr.kappa({("a", "a"): 10}))   # both constant: pe = 1
        self.assertIsNone(irr.kappa({}))

    def test_chance_level_is_zero(self):
        # coder A always says "y"; coder B flips a fair coin
        self.assertAlmostEqual(irr.kappa({("y", "y"): 5, ("y", "n"): 5}), 0.0)


class TestDisagreements(unittest.TestCase):
    def test_worklist(self):
        a = [sp("g", "alpha", 0, 10)]
        b = [sp("g", "alpha", 0, 8), sp("g", "beta", 8, 12)]
        out = irr.disagreement_intervals(a, b, "g", 0, 12)
        self.assertEqual(out, [(8, 10, "alpha", "beta"), (10, 12, None, "beta")])

    def test_min_s_filters_slivers(self):
        a = [sp("g", "alpha", 0, 10.1)]
        b = [sp("g", "alpha", 0, 10)]
        self.assertEqual(irr.disagreement_intervals(a, b, "g", 0, 12, min_s=0.25), [])
        self.assertEqual(len(irr.disagreement_intervals(a, b, "g", 0, 12, min_s=0.05)), 1)

    def test_agreeing_coders_have_empty_worklist(self):
        a = [sp("g", "alpha", 1, 4)]
        self.assertEqual(irr.disagreement_intervals(a, list(a), "g", 0, 10), [])


class TestCategorical(unittest.TestCase):
    def test_counts(self):
        conf = irr.categorical_confusion([("solo", "solo"), ("solo", "group"),
                                          ("solo", "solo")])
        self.assertEqual(conf, {("solo", "solo"): 2, ("solo", "group"): 1})


if __name__ == "__main__":
    unittest.main()
