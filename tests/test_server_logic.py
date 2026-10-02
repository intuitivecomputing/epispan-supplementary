#!/usr/bin/env python3
"""Python-side tests: transcript parsers, peak binning, and the empty-record
mirror. Stdlib only.

    python3 -m unittest scripts.test_server_logic      (from the project root)
    python3 scripts/run_tests.py                       (runs this + the JS suite)
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import transcripts                                     # noqa: E402
import serve                                           # noqa: E402
import dataset                                         # noqa: E402
from build_peaks import bin_peaks                      # noqa: E402


def _parse(name, text):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return transcripts.parse_transcript(p)


class TestTimestamps(unittest.TestCase):
    def test_forms(self):
        f = transcripts._ts_to_seconds
        self.assertEqual(f("00:00:01,500"), 1.5)
        self.assertEqual(f("00:01:00.250"), 60.25)
        self.assertEqual(f("01:02:03,000"), 3723.0)
        self.assertEqual(f("02:03.5"), 123.5)          # MM:SS.frac, no hours
        self.assertIsNone(f("nonsense"))


class TestCSV(unittest.TestCase):
    def test_basic(self):
        d = _parse("t.csv", "start,end,speaker,text\n1.0,2.5,P1,hello\n2.5,4.0,robot,beep\n")
        self.assertTrue(d["timed"])
        self.assertEqual(d["format"], "csv")
        self.assertEqual(d["speakers"], ["P1", "robot"])
        self.assertEqual(d["utterances"][0],
                         {"i": 0, "t0": 1.0, "t1": 2.5, "speaker": "P1", "text": "hello"})

    def test_bom_crlf_malformed_and_order(self):
        text = "﻿start,end,speaker,text\r\n5,6,P1,late\r\nbad,row,x,skipped\r\n1,2,P1,early\r\n"
        d = _parse("t.csv", text)
        self.assertEqual([u["text"] for u in d["utterances"]], ["early", "late"])

    def test_no_speaker_column(self):
        d = _parse("t.csv", "start,end,text\n0,1,hi\n")
        self.assertEqual(d["utterances"][0]["speaker"], "")
        self.assertEqual(d["speakers"], [])

    def test_wrong_shape_is_empty(self):
        d = _parse("t.csv", "a,b\n1,2\n")
        self.assertEqual(d["utterances"], [])
        self.assertFalse(d["timed"])


class TestSRT(unittest.TestCase):
    SRT = ("1\n00:00:01,000 --> 00:00:02,500\nP1: hello there\n\n"
           "2\n00:00:02,500 --> 00:00:04,000\nrobot: beep boop\n\n"
           "3\n00:00:05,000 --> 00:00:06,000\nno speaker here\n")

    def test_basic(self):
        d = _parse("t.srt", self.SRT)
        self.assertTrue(d["timed"])
        self.assertEqual(d["speakers"], ["P1", "robot"])
        u = d["utterances"]
        self.assertEqual(u[0]["speaker"], "P1")
        self.assertEqual(u[0]["text"], "hello there")
        self.assertEqual(u[2]["speaker"], "")
        self.assertEqual(u[2]["text"], "no speaker here")

    def test_crlf_and_multiline_cues(self):
        text = "1\r\n00:00:01,000 --> 00:00:02,000\r\nline one\r\nline two\r\n\r\n"
        d = _parse("t.srt", text)
        self.assertEqual(d["utterances"][0]["text"], "line one line two")

    def test_missing_index_lines(self):
        d = _parse("t.srt", "00:00:01,000 --> 00:00:02,000\nhi\n")
        self.assertEqual(len(d["utterances"]), 1)


class TestVTT(unittest.TestCase):
    VTT = ("WEBVTT\n\nNOTE this block is ignored\nstill ignored\n\n"
           "cue-1\n00:00:01.000 --> 00:00:02.000 align:start position:0%\n"
           "<v P1>hello <b>there</b></v>\n\n"
           "00:00:02.000 --> 00:00:03.000\nrobot: beep\n")

    def test_basic(self):
        d = _parse("t.vtt", self.VTT)
        self.assertTrue(d["timed"])
        u = d["utterances"]
        self.assertEqual(u[0]["speaker"], "P1")
        self.assertEqual(u[0]["text"], "hello there")   # tags stripped
        self.assertEqual(u[1]["speaker"], "robot")      # prefix fallback


class TestPlain(unittest.TestCase):
    def test_untimed(self):
        d = _parse("t.txt", "first line\n\nsecond line\n")
        self.assertFalse(d["timed"])
        self.assertEqual(d["format"], "plain")
        self.assertEqual([u["text"] for u in d["utterances"]], ["first line", "second line"])
        self.assertIsNone(d["utterances"][0]["t0"])


class TestBinPeaks(unittest.TestCase):
    def test_bins_and_normalization(self):
        sr, pps = 100, 2                                # 50 samples per bin
        samples = [0] * 100
        samples[10] = 32767                             # a spike in the first bin
        samples[60] = -16384                            # a dip in the second
        peaks = bin_peaks(samples, sr, pps)
        self.assertEqual(len(peaks), 2)
        self.assertAlmostEqual(peaks[0][1], 1.0, places=1)
        self.assertAlmostEqual(peaks[1][0], -0.5, places=1)

    def test_empty(self):
        self.assertEqual(bin_peaks([], 8000, 50), [])


# MIRRORED in scripts/test_coder_logic.js ("empty-record mirror"): the same
# records must get the same verdict from _coder_is_empty (serve.py) and
# isEmptyRecord (static/coder_ui.js). Change BOTH files together.
def _empty_it():
    return {"spans": [], "events": [], "note": "", "start_edited": False,
            "end_edited": False, "end_post": None, "tags": {}}


def _base():
    return {"status": "new", "flagged": False, "note": "",
            "actors": [], "active_actor": None, "interactions": [_empty_it()]}


class TestEmptyRecordMirror(unittest.TestCase):
    def cases(self):
        yield "merely opened", _base(), True
        r = _base()
        r["actors"] = [{"id": "p1", "name": "P1", "source": "transcript", "interest": False}]
        yield "transcript-seeded roster only", r, True
        r = _base()
        r["actors"] = [{"id": "x", "name": "X", "source": "manual", "interest": False}]
        yield "manually added actor", r, False
        r = _base()
        r["actors"] = [{"id": "p1", "name": "P1", "source": "transcript", "interest": True}]
        yield "person of interest marked", r, False
        r = _base()
        r["actors"] = [{"id": "p1", "name": "P1", "source": "transcript", "interest": False}]
        r["active_actor"] = "p1"
        yield "active actor chosen", r, False
        r = _base()
        r["interactions"][0]["spans"].append({"group": "g", "label": "l", "t0": 1, "t1": 2})
        yield "a coded span", r, False
        r = _base()
        r["status"] = "done"
        yield "status done", r, False

    def test_mirror(self):
        for what, rec, want in self.cases():
            self.assertEqual(serve._coder_is_empty(rec), want, what)


# MIRRORED in scripts/test_coder_logic.js ("empty-record mirror (v2)"): the
# same v2 records must get the same verdict from dataset.is_empty_record_v2
# and isEmptyRecord (static/coder_ui.js). Change BOTH files together.
def _base_v2():
    return {"status": "new", "flagged": False, "note": "",
            "actors": [], "active_actor": None,
            "spans": [], "events": [], "tags": {}, "episode_tags": {},
            "windows": [], "bounds_edited": {"t0": False, "t1": False},
            "provenance": {"annotator": "c1", "created": "x", "modified": "y"}}


class TestEmptyRecordMirrorV2(unittest.TestCase):
    def cases(self):
        yield "merely opened (provenance stamps alone are not work)", _base_v2(), True
        r = _base_v2()
        r["actors"] = [{"id": "p1", "name": "P1", "source": "transcript", "interest": False}]
        yield "transcript-seeded roster only", r, True
        r = _base_v2()
        r["actors"] = [{"id": "x", "name": "X", "source": "manual", "interest": False}]
        yield "manually added actor", r, False
        r = _base_v2()
        r["actors"] = [{"id": "p1", "name": "P1", "source": "transcript", "interest": True}]
        yield "person of interest marked", r, False
        r = _base_v2()
        r["active_actor"] = "p1"
        yield "active actor chosen", r, False
        r = _base_v2()
        r["spans"].append({"group": "g", "label": "l", "t0": 1, "t1": 2})
        yield "a coded span", r, False
        r = _base_v2()
        r["windows"].append({"id": "w1", "name": "post", "t0": 1, "t1": 2})
        yield "a named window", r, False
        r = _base_v2()
        r["bounds_edited"]["t1"] = True
        yield "edited bounds", r, False
        r = _base_v2()
        r["episode_tags"] = {"fmt": {"value": "solo", "edited": True}}
        yield "episode tag set", r, False
        r = _base_v2()
        r["status"] = "done"
        yield "status done", r, False

    def test_mirror(self):
        for what, rec, want in self.cases():
            self.assertEqual(dataset.is_empty_record_v2(rec), want, what)


class TestErrorReplies(unittest.TestCase):
    """The page shows an API error's body to the user, so it must be the
    reason itself, not an HTML error page with the reason buried in it."""

    def _reply(self, path, code, message):
        import io
        h = serve.Handler.__new__(serve.Handler)
        h.path, h.command = path, "POST"
        h.request_version = "HTTP/1.1"
        h.requestline = "POST %s HTTP/1.1" % path
        h.client_address = ("127.0.0.1", 0)
        h.wfile = io.BytesIO()
        h.close_connection = False
        h._ar_sent = False
        h.log_message = lambda *a: None
        h.send_error(code, message)
        head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
        return head.decode("latin-1"), body.decode("utf-8")

    def test_api_errors_are_plain_text(self):
        msg = 'invalid episodes: episode "e1" — needs exactly one primary source'
        head, body = self._reply("/api/episodes?x=1", 400, msg)
        self.assertTrue(head.startswith("HTTP/1.0 400"), head)
        self.assertIn("text/plain", head)
        self.assertEqual(body, msg)          # the whole reason, dash intact

    def test_other_errors_keep_the_html_page(self):
        head, body = self._reply("/missing.mp4", 404, "no such file — moved?")
        self.assertIn("text/html", head)
        self.assertIn("no such file ? moved?", body)   # status line stays ASCII


if __name__ == "__main__":
    unittest.main()
