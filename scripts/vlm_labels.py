#!/usr/bin/env python3
"""OPTIONAL: have a vision model suggest EPISODE-LEVEL labels from sampled
video frames. Stdlib only + ffmpeg; needs OPENAI_API_KEY.

    OPENAI_API_KEY=sk-…  python3 scripts/vlm_labels.py
    … --frames 6 --episodes ep1 --force

For each episode, a few frames are sampled evenly across its primary source
and sent to a vision-capable chat model together with the codebook's
episode-scope groups (the per-episode categoricals). Suggestions land in
their own blind annotator channel, results/annotations__vlm.json -- never in
your coding. Review them exactly like a second coder:

    python3 scripts/irr_report.py results/annotations.json results/annotations__vlm.json
    ANNOTATOR=vlm python3 serve.py 8001      # inspect / correct in the app

Span-level coding from video is deliberately not attempted here -- frame
samples cannot time behavior; see llm_annotate.py for transcript spans.

PRIVACY: with a cloud endpoint this uploads VIDEO FRAMES of participants.
Set OPENAI_BASE_URL to a local server to keep them on this machine.
"""
import argparse
import base64
import datetime
import json
import os
import subprocess
import sys
import tempfile
from shutil import which

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402
import api_common as api                                 # noqa: E402

CHANNEL = os.path.join(OUT, "annotations__vlm.json")

SYSTEM = (
    "You label ONE interaction episode from a few video frames sampled "
    "across it. For each listed group pick AT MOST one of its labels; omit "
    "a group when the frames do not clearly decide it. Reply with STRICT "
    'JSON: {"episode_labels": {"<group>": "<label>"}, '
    '"why": "one short sentence"}.')


def grab_frame(ffmpeg, media, src_t):
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as t:
        tmp = t.name
    try:
        r = subprocess.run([ffmpeg, "-y", "-ss", f"{max(0, src_t):.2f}",
                            "-i", media, "-frames:v", "1",
                            "-vf", "scale=640:-2", "-q:v", "6", tmp],
                           capture_output=True)
        if r.returncode != 0 or not os.path.getsize(tmp):
            return None
        with open(tmp, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--frames", type=int, default=4)
    ap.add_argument("--episodes", nargs="*")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--video-root", default=os.environ.get("VIDEO_ROOT")
                    or os.path.join(ROOT, "media"))
    args = ap.parse_args()

    ffmpeg = which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is needed to sample frames (brew/apt install ffmpeg)")
    codebook = dataset.load_json(os.path.join(OUT, "codebook.json"), {"groups": []})
    egroups = {g["name"]: [l.get("name") for l in g.get("labels") or []]
               for g in codebook["groups"]
               if g.get("scope") == "episode" and g.get("labels")}
    if not egroups:
        raise SystemExit(
            'the codebook has no episode-scope groups (per-episode '
            'categoricals) - add one, e.g. {"name": "Episode Group A", '
            '"scope": "episode", "labels": [...]}, then rerun')
    cfg = dataset.load_json(os.path.join(PROJ, "config.json"), {})
    model = args.model or (cfg.get("ai") or {}).get("vision_model") or "gpt-4o-mini"
    sources = dataset.load_sources(os.path.join(OUT, "sources.csv"))
    by_src = {s["source_id"]: s for s in sources}
    eps_doc = dataset.load_json(os.path.join(OUT, "episodes.json"), None) \
        or dataset.wrap_sources_as_episodes(sources)
    episodes = [e for e in eps_doc.get("episodes") or [] if not e.get("deleted")]
    if args.episodes:
        missing = set(args.episodes) - {e["episode_id"] for e in episodes}
        if missing:
            raise SystemExit("unknown episodes: " + ", ".join(sorted(missing)))
        episodes = [e for e in episodes if e["episode_id"] in args.episodes]

    chan = dataset.load_json(CHANNEL, {"version": 2, "episodes": {}})
    scheme_hash = dataset.codebook_hash(codebook)
    groups_text = "\n".join(f"GROUP {g!r}: " + ", ".join(labs)
                            for g, labs in egroups.items())

    api.api_key()
    api.privacy_banner(f"video frames from up to {len(episodes)} episode(s) "
                       f"[model {model}]")

    done = skipped = 0
    for ep in episodes:
        eid = ep["episode_id"]
        if eid in chan["episodes"] and not args.force:
            skipped += 1
            continue
        prim = next((m for m in ep.get("sources") or []
                     if m.get("role") == "primary"), None)
        src = by_src.get((prim or {}).get("source_id") or "")
        if not src or (src.get("type") or "video") != "video":
            print(f"  - {eid}: no primary video, skipped")
            continue
        media = os.path.join(args.video_root, src["path"])
        if not os.path.exists(media):
            print(f"  ! {eid}: file missing: {media}", file=sys.stderr)
            continue
        t0 = ep.get("t0") or 0
        t1 = ep.get("t1") if ep.get("t1") is not None else \
            dataset.src_to_ep(src.get("duration") or t0 + 1, prim)
        n = max(1, args.frames)
        times = [t0 + (t1 - t0) * (i + 0.5) / n for i in range(n)]
        content = [{"type": "text", "text":
                    f"{groups_text}\n\nEpisode {eid!r}: {n} frames sampled "
                    f"start to end follow."}]
        got = 0
        for t in times:
            jpg = grab_frame(ffmpeg, media, dataset.ep_to_src(t, prim))
            if jpg:
                got += 1
                content.append({"type": "image_url", "image_url": {
                    "url": "data:image/jpeg;base64,"
                           + base64.b64encode(jpg).decode()}})
        if not got:
            print(f"  ! {eid}: could not extract frames, skipped", file=sys.stderr)
            continue
        print(f"  {eid}: {got} frames -> {model}…")
        reply = api.chat([{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": content}], model)
        parsed = api.extract_json(reply) or {}
        etags, bad = {}, []
        for g, lab in (parsed.get("episode_labels") or {}).items():
            if g in egroups and lab in egroups[g]:
                etags[g] = {"value": lab, "edited": False}
            elif lab:
                bad.append(f"{g}={lab}")
        now = datetime.datetime.now().isoformat(timespec="seconds")
        by = "vlm:" + model
        chan["episodes"][eid] = {
            "status": "in_progress", "coder": by,
            "provenance": {"annotator": by, "created": now, "modified": now,
                           "scheme_version": 2, "scheme_hash": scheme_hash},
            "note": (f"machine-labeled from {got} frames ({model}); review "
                     f"before use. " + (parsed.get("why") or ""))[:300].strip(),
            "flagged": False, "actors": [], "active_actor": None,
            "spans": [], "events": [], "tags": {}, "episode_tags": etags,
            "windows": [], "bounds_edited": {},
        }
        done += 1
        print("    " + (", ".join(f"{g}: {v['value']}" for g, v in etags.items())
                        or "no confident labels")
              + (f"  (dropped unknown: {', '.join(bad)})" if bad else ""))

    tmp = CHANNEL + ".tmp"
    with open(tmp, "w") as f:
        json.dump(chan, f, indent=1)
    os.replace(tmp, CHANNEL)
    print(f"\n{done} episodes labeled, {skipped} already present -> "
          f"{os.path.relpath(CHANNEL, ROOT)}")


if __name__ == "__main__":
    main()
