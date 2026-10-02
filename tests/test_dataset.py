#!/usr/bin/env python3
"""Tests for the v2 episode model (dataset.py): v1->v2 conversion fidelity,
synthesis, validation. Stdlib only."""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402


def q_row(item_id, **kw):
    r = {"item_id": item_id, "display_name": "", "source": "", "src_rel": item_id + ".mp4",
         "duration": 100.0, "audio_rel": "", "transcript_rel": "", "auto_start": None,
         "auto_end": None, "start_src": "", "end_src": "", "coverage": None,
         "alt_source": "", "alt_src_rel": "", "alt_duration": None, "note": ""}
    r.update(kw)
    return r


def v1_item(**kw):
    it = {"id": 1, "start": 10.5, "end": 90.25, "end_post": None,
          "start_src": "greeting", "end_src": "farewell",
          "start_edited": False, "end_edited": True,
          "tags": {"g": {"value": "a", "auto": "a", "edited": False}},
          "note": "", "spans": [{"group": "g", "label": "a", "t0": 12.345,
                                 "t1": 33.008, "actor": "p1"}],
          "events": [{"group": "m", "label": "x", "t": 20.001}]}
    rec = {"status": "in_progress", "coder": "c1", "updated": "2026-01-01T00:00:00Z",
           "src_video": "one.mp4", "source": "", "coverage": None,
           "alt_accepted": False, "note": "item note", "flagged": False,
           "actors": [{"id": "p1", "name": "P1", "initials": "P1", "color": "#123456",
                       "source": "transcript", "interest": False}],
           "active_actor": None, "interactions": [it]}
    rec.update(kw)
    return rec


class TestV1ToV2(unittest.TestCase):
    def test_values_survive_verbatim(self):
        queue = [q_row("one")]
        ann1 = {"version": 1, "items": {"one": v1_item()}}
        src, eps, ann2 = dataset.v1_to_v2(queue, ann1)
        ep = eps["episodes"][0]
        self.assertEqual(ep["episode_id"], "one")            # single interaction: id stable
        self.assertEqual((ep["t0"], ep["t1"]), (10.5, 90.25))
        self.assertEqual(ep["sources"][0], {"source_id": "one", "role": "primary",
                                            "offset": 0, "sync": {"method": "assumed"}})
        r = ann2["episodes"]["one"]
        it = ann1["items"]["one"]["interactions"][0]
        self.assertEqual(r["spans"], it["spans"])            # strict equality, no arithmetic
        self.assertEqual(r["events"], it["events"])
        self.assertEqual(r["tags"], it["tags"])
        self.assertEqual(r["actors"], ann1["items"]["one"]["actors"])
        self.assertEqual(r["bounds_edited"], {"t0": False, "t1": True})
        self.assertEqual(r["note"], "item note")             # interaction note empty -> item note

    def test_multi_interaction_splits(self):
        rec = v1_item()
        it2 = copy.deepcopy(rec["interactions"][0])
        it2["id"] = 2
        it2["start"], it2["end"] = 100.0, 150.0
        rec["interactions"].append(it2)
        _, eps, ann2 = dataset.v1_to_v2([q_row("one")], {"items": {"one": rec}})
        ids = [e["episode_id"] for e in eps["episodes"]]
        self.assertEqual(ids, ["one__int1", "one__int2"])
        self.assertEqual(set(ann2["episodes"]), set(ids))
        # item-level fields duplicated onto each derived episode
        self.assertTrue(all(ann2["episodes"][i]["actors"] for i in ids))

    def test_alt_recording_roles(self):
        q = q_row("one", alt_src_rel="one_alt.mp4", alt_duration=99.0)
        # not accepted: original primary, alt secondary
        _, eps, _ = dataset.v1_to_v2([q], {"items": {}})
        roles = {m["source_id"]: m["role"] for m in eps["episodes"][0]["sources"]}
        self.assertEqual(roles, {"one": "primary", "one__alt": "secondary"})
        # accepted: alt primary
        _, eps, _ = dataset.v1_to_v2([q], {"items": {"one": v1_item(
            alt_accepted=True, src_video="one_alt.mp4")}})
        roles = {m["source_id"]: m["role"] for m in eps["episodes"][0]["sources"]}
        self.assertEqual(roles["one__alt"], "primary")
        self.assertEqual(roles["one"], "secondary")

    def test_never_opened_item_uses_queue_bounds(self):
        _, eps, ann2 = dataset.v1_to_v2(
            [q_row("one", auto_start=5.0, auto_end=50.0)], {"items": {}})
        self.assertEqual((eps["episodes"][0]["t0"], eps["episodes"][0]["t1"]), (5.0, 50.0))
        self.assertEqual(ann2["episodes"], {})               # no record fabricated


class TestSynthesis(unittest.TestCase):
    SRC = [{"source_id": "a", "type": "video", "path": "a.mp4", "duration": 60.0},
           {"source_id": "t", "type": "transcript", "path": "t.srt", "duration": None}]

    def test_wrap_reconciles_coded_interaction_ids(self):
        src = [{"source_id": "clipA", "type": "video", "duration": 30.0}]
        doc = dataset.wrap_sources_as_episodes(
            src, record_ids=["clipA__int1", "clipA__int2", "unrelated"])
        ids = [e["episode_id"] for e in doc["episodes"]]
        self.assertEqual(ids, ["clipA", "clipA__int1", "clipA__int2"],
                         "coded __intN records must get episodes, or every "
                         "episodes save is refused as orphaning them")
        self.assertEqual(doc["episodes"][1]["t1"], 30.0)

    def test_wrap_sources(self):
        eps = dataset.wrap_sources_as_episodes(self.SRC)
        self.assertEqual(len(eps["episodes"]), 1)            # only the video wraps
        ep = eps["episodes"][0]
        self.assertEqual((ep["episode_id"], ep["t0"], ep["t1"]), ("a", 0, 60.0))

    def test_episodes_to_queue(self):
        eps = dataset.wrap_sources_as_episodes(self.SRC)
        rows = dataset.episodes_to_queue(eps, self.SRC)
        self.assertEqual(rows[0]["item_id"], "a")
        self.assertEqual(rows[0]["src_rel"], "a.mp4")
        self.assertEqual(rows[0]["auto_end"], 60.0)


class TestValidation(unittest.TestCase):
    def test_hierarchy(self):
        ok = {"groups": [{"name": "g", "labels": [
            {"key": "v", "name": "V", "kind": "span",
             "children": [{"key": "1", "name": "sub1"}, {"key": "2", "name": "sub2"}]}]}]}
        self.assertIsNone(dataset.validate_hierarchy(ok))
        two = copy.deepcopy(ok)
        two["groups"][0]["labels"][0]["children"][0]["children"] = [
            {"key": "j", "name": "x"}, {"key": "k", "name": "y"}]
        self.assertIsNone(dataset.validate_hierarchy(two))
        deep = copy.deepcopy(two)
        deep["groups"][0]["labels"][0]["children"][0]["children"][0]["children"] = [
            {"name": "z"}]
        self.assertIn("nest", dataset.validate_hierarchy(deep))
        clash = copy.deepcopy(two)
        clash["groups"][0]["labels"][0]["children"][0]["children"][0]["key"] = "2"
        self.assertIn("first-level subcode key", dataset.validate_hierarchy(clash))
        dup2 = copy.deepcopy(two)
        dup2["groups"][0]["labels"][0]["children"][0]["children"][1]["name"] = "x"
        self.assertIn("duplicate subcode name", dataset.validate_hierarchy(dup2))
        dup = copy.deepcopy(ok)
        dup["groups"][0]["labels"][0]["children"][1]["key"] = "1"
        self.assertIn("duplicate subcode key", dataset.validate_hierarchy(dup))
        ep_pt = {"groups": [{"name": "e", "scope": "episode",
                             "labels": [{"name": "solo", "kind": "point"}]}]}
        self.assertIn("point", dataset.validate_hierarchy(ep_pt))

    def test_episodes(self):
        src = [{"source_id": s, "type": "video"} for s in "abcde"]
        good = {"episodes": [{"episode_id": "e1", "sources": [
            {"source_id": "a", "role": "primary", "offset": 0}]}]}
        self.assertIsNone(dataset.validate_episodes(good, src))
        two_prim = copy.deepcopy(good)
        two_prim["episodes"][0]["sources"].append({"source_id": "b", "role": "primary"})
        self.assertIn("exactly one primary", dataset.validate_episodes(two_prim, src))
        five_vid = {"episodes": [{"episode_id": "e1", "sources": [
            {"source_id": s, "role": "primary" if s == "a" else "secondary"}
            for s in "abcde"]}]}
        self.assertIn("more than 4", dataset.validate_episodes(five_vid, src))
        unknown = copy.deepcopy(good)
        unknown["episodes"][0]["sources"][0]["source_id"] = "zz"
        self.assertIn("unknown source", dataset.validate_episodes(unknown, src))
        deleted_ok = {"episodes": [{"episode_id": "e1", "deleted": True, "sources": []}]}
        self.assertIsNone(dataset.validate_episodes(deleted_ok, src))


class TestTimeMapping(unittest.TestCase):
    """Fixtures MIRRORED by the drift block in test_coder_logic.js
    (epToSrc / srcToEp in static/episode_logic.js) -- change both together."""

    def test_offset_only_is_exact(self):
        m = {"offset": 12.5}
        self.assertEqual(dataset.ep_to_src(10, m), 22.5)
        self.assertEqual(dataset.src_to_ep(22.5, m), 10)
        for t in (0, 1.25, 99.9):
            self.assertEqual(dataset.src_to_ep(dataset.ep_to_src(t, m), m), t)
        self.assertEqual(dataset.ep_to_src(7, {"offset": 0}), 7)
        self.assertEqual(dataset.ep_to_src(7, None), 7)
        self.assertEqual(dataset.ep_to_src(7, {"offset": 12.5, "sync": {}}), 19.5)

    def test_drift(self):
        md = {"offset": 10, "sync": {"drift": 0.001}}
        self.assertAlmostEqual(dataset.ep_to_src(100, md), 110.1, places=9)
        self.assertAlmostEqual(dataset.src_to_ep(110.1, md), 100, places=9)
        self.assertAlmostEqual(
            dataset.ep_to_src(50, {"offset": -5, "sync": {"drift": -0.002}}),
            44.9, places=9)
        # the fitted map through the two JS-fixture anchors
        fit = {"offset": 1.49, "sync": {"drift": 0.001}}
        self.assertAlmostEqual(dataset.ep_to_src(10, fit), 11.5, places=9)
        self.assertAlmostEqual(dataset.ep_to_src(610, fit), 612.1, places=9)


if __name__ == "__main__":
    unittest.main()
