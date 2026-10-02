#!/usr/bin/env python3
"""Guided tour of the whole tool, in a THROWAWAY sandbox. Stdlib only.

    python3 scripts/tutorial.py

Builds a disposable project (a temp directory: sample sources, a placeholder
codebook, machine-suggested episodes from the sample event log), starts the
server against it, and opens the coder with ?tour=1 -- an in-app spotlight
walkthrough that highlights each feature and advances as you actually do it:
identity, adding labels, coding spans, verdicts, subcodes, analysis windows,
the episodes view, accepting suggestions, attaching and syncing a second
camera, and side-by-side playback.

Your real project is never touched: everything happens under a fresh
PROJECT_DIR whose path is printed at exit. The sandbox is safe to delete
(and safe to keep, if you want to poke around).

    --port N        serve here instead of probing from 8010
    --sandbox DIR   build the sandbox here (must not exist, or be empty)
    --no-browser    just print the URL
"""
import argparse
import datetime
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402

# The sample inventory, embedded rather than copied from results/ -- the live
# results/ may hold real coding and is never read or written by the tutorial.
SOURCE_ROWS = [
    {"source_id": "sample-clip", "type": "video", "path": "sample-clip.mp4",
     "duration": 5.0, "audio_rel": "sample-clip.wav",
     "transcript_rel": "sample-clip.csv"},
    {"source_id": "sample-clip-b", "type": "video", "path": "sample-clip-b.mp4",
     "duration": 6.5},
    {"source_id": "sample-long", "type": "video", "path": "sample-long.mp4",
     "duration": 12.0},
    {"source_id": "sample-events", "type": "event_log", "path": "sample-events.csv"},
]
PEAKS = ["sample-clip.json", "sample-clip-b.json", "sample-long.json"]


def build_sandbox(dest, repo_root=ROOT):
    """A fresh tutorial project under `dest` (created; must be empty)."""
    os.makedirs(os.path.join(dest, "results", "peaks"), exist_ok=True)
    if os.listdir(dest) != ["results"]:
        raise SystemExit(f"sandbox dir is not empty: {dest}")

    cfg = dataset.load_json(os.path.join(repo_root, "config.json"), {})
    cfg["project"] = "tutorial-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    cfg["title"] = "EpiSpan — tutorial"
    with open(os.path.join(dest, "config.json"), "w") as f:
        json.dump(cfg, f, indent=1)

    rows = []
    for r in SOURCE_ROWS:
        row = {c: "" for c in dataset.SOURCE_COLUMNS}
        row.update(r)
        rows.append(row)
    dataset.write_sources(os.path.join(dest, "results", "sources.csv"), rows)

    shutil.copy2(os.path.join(repo_root, "examples", "codebook.example.json"),
                 os.path.join(dest, "results", "codebook.json"))
    with open(os.path.join(dest, "results", "annotations.json"), "w") as f:
        json.dump({"version": 2, "episodes": {}}, f)
    # NO ui_settings.json: the who-is-coding prompt is the tour's first step.

    for name in PEAKS:
        src = os.path.join(repo_root, "results", "peaks", name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest, "results", "peaks", name))
        else:
            print(f"  (no {name} in results/peaks/ -- waveforms will be "
                  f"empty; run scripts/build_peaks.py to fix)", file=sys.stderr)
    return dest


def seed_episodes(dest, repo_root=ROOT):
    """Pre-run the event-log rule so trial_1/trial_2 await review in the
    tour's suggestion step (config.json's alignment.event_log drives it)."""
    env = dict(os.environ,
               PROJECT_DIR=dest,
               VIDEO_ROOT=os.path.join(repo_root, "media"))
    subprocess.check_call(
        [sys.executable, os.path.join(HERE, "build_episodes.py")],
        env=env, stdout=subprocess.DEVNULL)


def find_free_port(start=8010, tries=50):
    for port in range(start, start + tries):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"no free port in {start}..{start + tries}")


def wait_ready(url, seconds=6.0):
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            urllib.request.urlopen(url, timeout=1).read(64)
            return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.15)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int)
    ap.add_argument("--sandbox", help="build the sandbox here "
                    "(default: a fresh temp directory)")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.sandbox:
        dest = os.path.abspath(args.sandbox)
        if os.path.exists(dest) and os.listdir(dest):
            raise SystemExit(f"--sandbox must be a new or empty dir: {dest}")
    else:
        dest = tempfile.mkdtemp(prefix="epispan-tutorial-")

    print(f"sandbox: {dest}")
    build_sandbox(dest)
    seed_episodes(dest)

    port = args.port or find_free_port()
    url = f"http://localhost:{port}/coder?tour=1"
    env = dict(os.environ,
               PROJECT_DIR=dest,
               VIDEO_ROOT=os.path.join(ROOT, "media"))
    env.pop("ANNOTATOR", None)
    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "serve.py"),
                               str(port)], env=env)
    try:
        if not wait_ready(f"http://127.0.0.1:{port}/api/state"):
            raise SystemExit("the tutorial server did not come up - see above")
        print(f"\n  tutorial: {url}\n  (Ctrl-C here when you're done)\n")
        if not args.no_browser:
            import webbrowser
            webbrowser.open(url)
        server.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
    print(f"\ntutorial over. The sandbox is still at\n  {dest}\n"
          f"It is disposable (delete it whenever); your real results/ was "
          f"not touched.")


if __name__ == "__main__":
    main()
