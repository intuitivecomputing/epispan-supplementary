#!/usr/bin/env python3
"""Tests for the pure parts of the AI-assist plumbing (scripts/api_common.py):
multipart encoding, segment parsing, JSON extraction from model replies, and
span validation against the codebook. No network, no key."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import api_common as api                                 # noqa: E402

CODEBOOK = {"groups": [
    {"name": "Group A", "exclusive": True, "labels": [
        {"key": "a", "name": "Main Label A",
         "children": [{"key": "1", "name": "Sub-Label 1", "children": [
             {"key": "j", "name": "Sub-Sub-Label 1a"}]}]},
        {"key": "b", "name": "Main Label B"}]},
    {"name": "Episode Group A", "scope": "episode",
     "labels": [{"name": "Episode Label A"}]},
]}


class TestMultipart(unittest.TestCase):
    def test_shape(self):
        body, boundary = api.encode_multipart(
            {"model": "whisper-1"}, "file", "a.wav", b"RIFFdata", "audio/wav")
        self.assertIn(b"--" + boundary.encode(), body)
        self.assertIn(b'name="model"\r\n\r\nwhisper-1', body)
        self.assertIn(b'filename="a.wav"', body)
        self.assertIn(b"RIFFdata", body)
        self.assertTrue(body.endswith(b"--" + boundary.encode() + b"--\r\n"))


class TestSegments(unittest.TestCase):
    def test_parse(self):
        rows = api.parse_segments({"segments": [
            {"start": 0.5, "end": 1.4, "text": " hi "},
            {"start": 2.0, "end": 2.0, "text": "zero-length"},
            {"start": 3.0, "end": 4.0, "text": "  "},
            {"start": 5.0, "end": 6.5, "text": "bye"}]})
        self.assertEqual(rows, [{"t0": 0.5, "t1": 1.4, "text": "hi"},
                                {"t0": 5.0, "t1": 6.5, "text": "bye"}])
        self.assertEqual(api.parse_segments({}), [])


class TestExtractJson(unittest.TestCase):
    def test_forms(self):
        want = {"spans": []}
        self.assertEqual(api.extract_json('{"spans": []}'), want)
        self.assertEqual(api.extract_json('Sure!\n```json\n{"spans": []}\n```'), want)
        self.assertEqual(api.extract_json('note {"spans": []} done'), want)
        self.assertEqual(api.extract_json('{"a": "brace } in string"}'),
                         {"a": "brace } in string"})
        self.assertIsNone(api.extract_json("no json at all"))
        self.assertIsNone(api.extract_json("{broken"))


class TestValidateSpans(unittest.TestCase):
    def test_keep_clamp_drop(self):
        kept, dropped = api.validate_spans([
            {"group": "Group A", "label": "Main Label A", "t0": -2, "t1": 5,
             "sub": "Sub-Label 1", "why": "w"},
            {"group": "Group A", "label": "Nope", "t0": 0, "t1": 1},
            {"group": "Episode Group A", "label": "Episode Label A", "t0": 0, "t1": 1},
            {"group": "Group A", "label": "Main Label B", "t0": 8, "t1": "x"},
            {"group": "Group A", "label": "Main Label B", "t0": 20, "t1": 30},
        ], CODEBOOK, 0, 10)
        self.assertEqual([s["label"] for s in kept], ["Main Label A"])
        self.assertEqual((kept[0]["t0"], kept[0]["t1"]), (0, 5))
        self.assertEqual(kept[0]["sub"], "Sub-Label 1")
        self.assertEqual(kept[0]["why"], "w")
        self.assertEqual(len(dropped), 4)   # unknown, episode-scope, bad, outside

    def test_unknown_sub_kept_without(self):
        kept, dropped = api.validate_spans(
            [{"group": "Group A", "label": "Main Label A", "t0": 1, "t1": 2,
              "sub": "made-up"}], CODEBOOK, 0, 10)
        self.assertEqual(len(kept), 1)
        self.assertNotIn("sub", kept[0])
        self.assertEqual(len(dropped), 1)

    def test_second_level(self):
        base = {"group": "Group A", "label": "Main Label A", "t0": 1, "t1": 2}
        kept, dropped = api.validate_spans(
            [dict(base, sub="Sub-Label 1", sub2="Sub-Sub-Label 1a"),
             dict(base, sub="Sub-Label 1", sub2="made-up"),
             dict(base, sub2="Sub-Sub-Label 1a")], CODEBOOK, 0, 10)
        self.assertEqual(kept[0]["sub2"], "Sub-Sub-Label 1a")
        self.assertEqual(kept[1].get("sub"), "Sub-Label 1")
        self.assertNotIn("sub2", kept[1])          # unknown second level dropped
        self.assertNotIn("sub2", kept[2])          # no first level: nothing to hang it on
        self.assertEqual(len(dropped), 1)

    def test_empty(self):
        self.assertEqual(api.validate_spans(None, CODEBOOK, 0, 10), ([], []))


if __name__ == "__main__":
    unittest.main()
