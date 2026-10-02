#!/usr/bin/env python3
"""Tests for the tutorial sandbox builder (scripts/tutorial.py): the sandbox
is complete, seeded with reviewable suggestions, and built WITHOUT reading
the live results/ annotations. Stdlib only."""
import json
import os
import socket
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dataset                                           # noqa: E402
import tutorial                                          # noqa: E402


class TestSandbox(unittest.TestCase):
    def test_build_and_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "sb")
            tutorial.build_sandbox(dest)

            cfg = json.load(open(os.path.join(dest, "config.json")))
            self.assertTrue(cfg["project"].startswith("tutorial-"))
            self.assertIn("event_log", cfg.get("alignment") or {},
                          "the event-log rule must be preconfigured")

            rows = dataset.load_sources(os.path.join(dest, "results", "sources.csv"))
            self.assertEqual(len(rows), 4)
            self.assertEqual({r["source_id"] for r in rows},
                             {"sample-clip", "sample-clip-b", "sample-long",
                              "sample-events"})

            cb = json.load(open(os.path.join(dest, "results", "codebook.json")))
            self.assertTrue(any(l.get("children")
                                for g in cb["groups"]
                                for l in g.get("labels") or []),
                            "the subcode step needs a label with children")

            ann = json.load(open(os.path.join(dest, "results", "annotations.json")))
            self.assertEqual(ann, {"version": 2, "episodes": {}},
                             "the sandbox must start with NO coding (never "
                             "copied from the live results/)")
            self.assertFalse(os.path.exists(
                os.path.join(dest, "results", "ui_settings.json")),
                "no settings: the identity prompt is the tour's first step")
            for name in tutorial.PEAKS:
                self.assertTrue(os.path.exists(
                    os.path.join(dest, "results", "peaks", name)))

            tutorial.seed_episodes(dest)
            eps = json.load(open(os.path.join(dest, "results", "episodes.json")))
            got = {e["episode_id"]: e for e in eps["episodes"]}
            self.assertEqual(len(got), 5)      # 3 auto-wrapped + 2 suggested
            for eid in ("trial_1", "trial_2"):
                self.assertIn(eid, got)
                self.assertTrue(got[eid]["review"])
                self.assertEqual(got[eid]["origin"]["method"], "event_log")
            wrapped = [e for e in got.values()
                       if e["origin"]["method"] == "auto_wrap"]
            self.assertEqual(len(wrapped), 3)
            self.assertTrue(all(not e["review"] for e in wrapped))

    def test_refuses_nonempty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "junk"), "w").close()
            with self.assertRaises(SystemExit):
                tutorial.build_sandbox(tmp)


class TestFreePort(unittest.TestCase):
    def test_port_is_bindable(self):
        port = tutorial.find_free_port()
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))


if __name__ == "__main__":
    unittest.main()
