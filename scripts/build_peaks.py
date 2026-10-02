#!/usr/bin/env python3
"""Precompute waveform peaks for every source. Stdlib + ffmpeg on PATH.

    python3 scripts/build_peaks.py                 # all items missing peaks
    python3 scripts/build_peaks.py --force         # recompute everything
    python3 scripts/build_peaks.py --pps 25

Writes results/peaks/<item_id>.json:

    {"version": 1, "item_id": "clip-01", "source_rel": "clip-01.wav",
     "duration": 312.4, "pps": 50, "peaks": [[-0.31, 0.42], ...]}

`peaks` holds `pps` [min, max] pairs per second, in [-1, 1]. The coder serves
these via GET /api/peaks/<item_id> and draws the strip instantly for any clip
length; without them it falls back to decoding short clips in the browser.
A video with no audio stream gets `{"peaks": []}` so the client collapses the
strip instead of retrying the decode.

Audio is taken from the item's linked `audio_rel` when the queue has one,
else from the video itself.
"""
import argparse
import array
import csv
import json
import os
import subprocess
import sys
from shutil import which

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results", "peaks")
SOURCES = os.path.join(PROJ, "results", "sources.csv")
QUEUE = os.path.join(PROJ, "results", "queue.csv")     # v1 fallback

SR = 8000          # decode rate: plenty for a min/max envelope


def bin_peaks(samples, sr, pps):
    """[[min, max], ...] with `pps` bins per second over int16 `samples`.

    Pure so the tests can pin it: bins cover ceil(len/sr*pps) slots, each
    normalized to [-1, 1]; a bin with no samples is [0, 0].
    """
    n = len(samples)
    if n == 0:
        return []
    total = max(1, -(-n * pps // sr))          # ceil(n / sr * pps)
    per = max(1, n // total)
    out = []
    for i in range(total):
        a = i * per
        b = min(n, a + per)
        if a >= n:
            out.append([0.0, 0.0])
            continue
        mn = mx = 0
        for j in range(a, b):
            s = samples[j]
            if s < mn:
                mn = s
            if s > mx:
                mx = s
        out.append([round(mn / 32768.0, 2), round(mx / 32768.0, 2)])
    return out


def decode(path):
    """Mono int16 samples at SR via ffmpeg, or None when there is no audio.

    `aresample=async=1:first_pts=0` keeps the samples on the recording's own
    timeline: field recordings often have dropped audio packets (or audio
    that starts late), and without it ffmpeg just concatenates what is there
    -- a 200 s file with half its audio missing would decode as 100 s, and
    every waveform position and auto-align lag after the first gap would be
    wrong. Gaps become silence instead."""
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-map", "a:0?",
         "-af", "aresample=async=1:first_pts=0",
         "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
        capture_output=True)
    if p.returncode != 0 or not p.stdout:
        return None
    samples = array.array("h")
    samples.frombytes(p.stdout[: len(p.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pps", type=int, default=50, help="peak pairs per second (default 50)")
    ap.add_argument("--force", action="store_true", help="recompute existing peaks too")
    ap.add_argument("--video-root", default=os.environ.get("VIDEO_ROOT")
                    or os.path.join(ROOT, "media"))
    args = ap.parse_args()

    if not which("ffmpeg"):
        raise SystemExit("ffmpeg not found on PATH. Peaks are optional: without them the "
                         "coder decodes short clips in the browser instead.")
    # Peaks are keyed by SOURCE id. The v1 queue works too (item == source).
    if os.path.exists(SOURCES):
        with open(SOURCES, newline="") as f:
            rows = [{"id": r["source_id"], "rel": r.get("audio_rel") or r["path"]}
                    for r in csv.DictReader(f)
                    if (r.get("type") or "video") in ("video", "audio")]
    elif os.path.exists(QUEUE):
        with open(QUEUE, newline="") as f:
            rows = [{"id": r["item_id"], "rel": r.get("audio_rel") or r["src_rel"]}
                    for r in csv.DictReader(f)]
    else:
        raise SystemExit(f"no {SOURCES} - run scripts/build_sources.py first")

    os.makedirs(OUT, exist_ok=True)
    n_done = n_skip = n_silent = 0
    for r in rows:
        iid = r["id"]
        dst = os.path.join(OUT, iid + ".json")
        if os.path.exists(dst) and not args.force:
            n_skip += 1
            continue
        rel = r["rel"]
        src = os.path.join(args.video_root, rel)
        if not os.path.exists(src):
            print(f"  ! {iid}: missing {rel}", file=sys.stderr)
            continue
        samples = decode(src)
        doc = {"version": 1, "item_id": iid, "source_rel": rel,
               "duration": round(len(samples) / SR, 3) if samples else 0,
               "pps": args.pps,
               "peaks": bin_peaks(samples, SR, args.pps) if samples else []}
        tmp = dst + ".tmp"
        with open(tmp, "w") as g:
            json.dump(doc, g)
        os.replace(tmp, dst)
        if samples:
            n_done += 1
            print(f"  {iid}: {doc['duration']:.1f}s -> {len(doc['peaks'])} bins")
        else:
            n_silent += 1
            print(f"  {iid}: no audio stream (strip will collapse)")
    print(f"peaks: {n_done} computed, {n_silent} silent, {n_skip} already present -> {OUT}")


if __name__ == "__main__":
    main()
