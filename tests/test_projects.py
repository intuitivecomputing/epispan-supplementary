#!/usr/bin/env python3
"""Tests for the multi-project backend in serve.py: creation from the landing
page (with and without an uploaded config/codebook), listing, opening, and
the path-safety of project ids. Stdlib only; no server is started."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402
import serve                                             # noqa: E402


class TestProjects(unittest.TestCase):
    def setUp(self):
        self._root = serve.PROJECTS_ROOT
        self._tmp = tempfile.TemporaryDirectory()
        serve.PROJECTS_ROOT = self._tmp.name

    def tearDown(self):
        serve.PROJECTS_ROOT = self._root
        self._tmp.cleanup()

    def test_slug_and_resolve_safety(self):
        self.assertEqual(serve._slugify("My Study 2026!"), "my-study-2026")
        self.assertIsNone(serve._slugify(""))
        self.assertIsNone(serve._slugify("---"))
        self.assertEqual(serve._resolve_project("default"), serve._HERE)
        self.assertIsNone(serve._resolve_project("../evil"))
        self.assertIsNone(serve._resolve_project("a/b"))
        self.assertIsNone(serve._resolve_project("nope"))

    def test_create_sample_template(self):
        pdir, pid = serve._create_project({"name": "Pilot Study"})
        self.assertEqual(pid, "pilot-study")
        cfg = json.load(open(os.path.join(pdir, "config.json")))
        self.assertEqual(cfg["project"], "pilot-study")
        self.assertEqual(cfg["title"], "Pilot Study")
        cb = json.load(open(os.path.join(pdir, "results", "codebook.json")))
        self.assertTrue(cb["groups"], "sample template ships the example codebook")
        ann = json.load(open(os.path.join(pdir, "results", "annotations.json")))
        self.assertEqual(ann, {"version": 2, "episodes": {}})
        self.assertTrue(os.path.exists(os.path.join(pdir, "results", "sources.csv")))
        self.assertTrue(os.listdir(os.path.join(pdir, "results", "peaks")))
        # it shows up in the listing, resolvable by id
        ids = [e["id"] for e in serve._project_entries()]
        self.assertIn("pilot-study", ids)
        self.assertEqual(serve._resolve_project("pilot-study"), pdir)

    def test_create_empty_with_uploaded_config_and_codebook(self):
        up_cfg = {"title": "Lobby 2026", "meta_columns": ["condition"],
                  "video_root": "/data/lobby"}
        up_cb = {"groups": [{"name": "Group A", "labels": [
            {"key": "a", "name": "Main Label A", "kind": "span"}]}]}
        pdir, pid = serve._create_project({"name": "lobby", "template": "empty",
                                           "config": up_cfg, "codebook": up_cb})
        cfg = json.load(open(os.path.join(pdir, "config.json")))
        self.assertEqual(cfg["title"], "Lobby 2026")       # upload wins
        self.assertEqual(cfg["video_root"], "/data/lobby")
        self.assertNotIn("event_log", cfg.get("alignment") or {},
                         "empty template drops the sample-data rule")
        cb = json.load(open(os.path.join(pdir, "results", "codebook.json")))
        self.assertEqual(cb, up_cb)
        rows = open(os.path.join(pdir, "results", "sources.csv")).read().strip()
        self.assertEqual(len(rows.splitlines()), 1, "header only")

    def test_build_sources_project_flag(self):
        """A second dataset goes into its own project in one command."""
        env = dict(os.environ, PROJECTS_ROOT=self._tmp.name)
        env.pop("PROJECT_DIR", None)
        media = os.path.join(ROOT, "media")
        cmd = [sys.executable, os.path.join(ROOT, "scripts", "build_sources.py"),
               media, "--project", "My Field Data"]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        pdir = os.path.join(self._tmp.name, "my-field-data")
        cfg = json.load(open(os.path.join(pdir, "config.json")))
        self.assertEqual(cfg["video_root"], media)
        rows = dataset.load_sources(os.path.join(pdir, "results", "sources.csv"))
        self.assertGreaterEqual(len(rows), 4)
        # a rerun is refused (the inventory now holds rows) with guidance
        r2 = subprocess.run(cmd, env=env, capture_output=True, text=True)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("--force", r2.stderr + r2.stdout)

    def test_build_sources_into_an_existing_empty_project(self):
        """The landing page's "empty" template, filled in afterwards: the
        project must end up pointing at the scanned folder, or the coder
        lists the sources and cannot play any of them."""
        pdir, pid = serve._create_project({"name": "later", "template": "empty"})
        env = dict(os.environ, PROJECTS_ROOT=self._tmp.name)
        env.pop("PROJECT_DIR", None)
        media = os.path.join(ROOT, "media")
        r = subprocess.run([sys.executable,
                            os.path.join(ROOT, "scripts", "build_sources.py"),
                            media, "--project", pid],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(pdir, "config.json")) as f:
            self.assertEqual(json.load(f)["video_root"], media)
        rows = dataset.load_sources(os.path.join(pdir, "results", "sources.csv"))
        self.assertGreaterEqual(len(rows), 4)

    def test_refusals(self):
        serve._create_project({"name": "taken"})
        with self.assertRaises(ValueError):                # duplicate
            serve._create_project({"name": "taken"})
        with self.assertRaises(ValueError):                # unusable name
            serve._create_project({"name": "!!!"})
        with self.assertRaises(ValueError):                # reserved
            serve._create_project({"name": "default"})
        with self.assertRaises(ValueError):                # invalid codebook
            serve._create_project({"name": "badcb", "codebook": {
                "groups": [{"name": "g", "labels": [{"name": "x", "children": [
                    {"name": "sub", "children": [{"name": "deep", "children": [
                        {"name": "deeper"}]}]}]}]}]}})
        self.assertFalse(os.path.exists(os.path.join(serve.PROJECTS_ROOT, "badcb")),
                         "a refused create leaves nothing behind")


class TestExport(unittest.TestCase):
    """export_coding.py picks its project three ways (--project, PROJECT_DIR,
    the tool's own folder) and writes wherever --out says; the server tells
    the UI which command exports the project that is open."""

    def setUp(self):
        self._root = serve.PROJECTS_ROOT
        self._tmp = tempfile.TemporaryDirectory()
        serve.PROJECTS_ROOT = os.path.join(self._tmp.name, "projects")
        os.makedirs(serve.PROJECTS_ROOT)
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import export_coding
        self.export = export_coding
        self.pdir, self.pid = serve._create_project({"name": "Pilot"})

    def tearDown(self):
        serve.PROJECTS_ROOT = self._root
        self._tmp.cleanup()

    def _run(self, *argv):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.export.main(list(argv))
        return buf.getvalue()

    def _rows(self, path):
        import csv
        with open(path, newline="") as f:
            return list(csv.DictReader(f))

    def test_project_and_out(self):
        out = os.path.join(self._tmp.name, "elsewhere", "csv")
        log = self._run("--project", "Pilot", "--out", out)
        self.assertIn(out, log)                       # says where it wrote
        summary = self._rows(os.path.join(out, "episode_summary.csv"))
        self.assertTrue(summary)
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "results", "spans.csv")),
                         "--out leaves the project's results/ alone")
        # default: into the project's own results/
        self._run("--project", "pilot")
        self.assertTrue(os.path.exists(
            os.path.join(self.pdir, "results", "episode_summary.csv")))
        with self.assertRaises(SystemExit):
            self._run("--project", "no-such-project")

    def test_second_level_subcode_columns(self):
        out = os.path.join(self._tmp.name, "csv")
        self._run("--project", "pilot", "--out", out)
        eid = self._rows(os.path.join(out, "episode_summary.csv"))[0]["episode_id"]
        span = {"group": "Group A", "label": "Main Label A", "t0": 1.0, "t1": 3.0,
                "sub": "Sub-Label 1", "sub2": "Sub-Sub-Label 1a"}
        with open(os.path.join(self.pdir, "results", "annotations.json"), "w") as f:
            json.dump({"version": 2, "episodes": {
                eid: {"status": "in_progress", "spans": [span], "events": [
                    {"group": "Group C", "label": "Point Label A", "t": 2.0}]}}}, f)
        self._run("--project", "pilot", "--out", out)
        row = self._rows(os.path.join(out, "spans.csv"))[0]
        self.assertEqual((row["sub"], row["sub2"]), ("Sub-Label 1", "Sub-Sub-Label 1a"))
        # spans and events both say where the moment is in the raw file
        self.assertTrue(row["src_id"])
        self.assertEqual(float(row["t0_src"]), 1.0)
        ev = self._rows(os.path.join(out, "events.csv"))[0]
        self.assertEqual((ev["src_id"], float(ev["t_src"])), (row["src_id"], 2.0))
        full = [r for r in self._rows(os.path.join(out, "episode_summary.csv"))
                if r["episode_id"] == eid and r["window_id"] == "full"][0]
        self.assertEqual(float(full["t_Group A_Main Label A_Sub-Label 1"]), 2.0)
        self.assertEqual(
            float(full["t_Group A_Main Label A_Sub-Label 1_Sub-Sub-Label 1a"]), 2.0)

    def test_episode_without_known_end_still_counts_its_spans(self):
        """No ffprobe -> sources.csv has no durations -> the auto-wrapped
        episode has t1 = None. The coded seconds must still export (they
        were all zero), with only the duration-dependent fields empty."""
        res = os.path.join(self.pdir, "results")
        rows = dataset.load_sources(os.path.join(res, "sources.csv"))
        for r in rows:
            r["duration"] = ""
        dataset.write_sources(os.path.join(res, "sources.csv"), rows)
        eid = next(r["source_id"] for r in rows
                   if (r.get("type") or "video") == "video")
        spans = [{"group": "Group A", "label": "Main Label A", "t0": 2.0, "t1": 8.0},
                 {"group": "Group A", "label": "Main Label B", "t0": 8.0, "t1": 9.0}]
        with open(os.path.join(res, "annotations.json"), "w") as f:
            json.dump({"version": 2, "episodes": {
                eid: {"status": "in_progress", "spans": spans, "events": []}}}, f)
        out = os.path.join(self._tmp.name, "csv")
        log = self._run("--project", "pilot", "--out", out)
        full = [r for r in self._rows(os.path.join(out, "episode_summary.csv"))
                if r["episode_id"] == eid and r["window_id"] == "full"][0]
        self.assertEqual(full["window_duration"], "")
        self.assertEqual(float(full["t_Group A_Main Label A"]), 6.0)
        self.assertEqual(full["p_Group A_Main Label A"], "1")
        self.assertEqual(full["f_Group A_Main Label A"], "")    # needs a duration
        self.assertEqual(full["Group A_dominant"], "Main Label A")
        self.assertEqual(full["Group A_switches"], "1")
        self.assertEqual(float(full["coded_seconds"]), 7.0)
        self.assertEqual(full["coded_fraction"], "")
        self.assertIn("no known length", log)

    def test_export_command_names_the_open_project(self):
        keep = serve.PROJECT_DIR
        try:
            serve.PROJECT_DIR = serve._HERE
            self.assertEqual(serve._export_command(),
                             "python3 scripts/export_coding.py")
            serve.PROJECT_DIR = self.pdir
            self.assertEqual(serve._export_command(),
                             "python3 scripts/export_coding.py --project pilot")
            serve.PROJECT_DIR = self._tmp.name            # pinned somewhere else
            self.assertIn("PROJECT_DIR=", serve._export_command())
        finally:
            serve.PROJECT_DIR = keep


if __name__ == "__main__":
    unittest.main()
