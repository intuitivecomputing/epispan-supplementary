#!/usr/bin/env python3
"""Construct episode SUGGESTIONS from logs, filenames and timestamps.
Stdlib only. Nothing here overwrites a confirmed episode: everything this
script creates carries `review: true` and is accepted or rejected in the
episodes view.

    python3 scripts/build_episodes.py --from-log sample-events --media sample-long
    python3 scripts/build_episodes.py --filename-times      # regex -> start_utc
    python3 scripts/build_episodes.py --suggest-overlaps    # same-clock overlap
    python3 scripts/build_episodes.py --suggest-quiet SRC   # split at silence

Rules (config.json "alignment" block supplies defaults):

  from-log        one episode per row of an event-log CSV. Columns via
                  --id-col/--start-col/--end-col (defaults trial_id/t_start/
                  t_end). time_base "source": times are local to --media;
                  episodes get t0=0, t1=end-start, offset=start.
  filename-times  fill sources.csv start_utc from a filename regex
                  ("alignment": {"filename_time": {"pattern", "format"}}).
  suggest-overlaps  sources sharing a `clock` with known start_utc whose
                  intervals overlap >= overlap_min_s become one suggested
                  multi-source episode (longest video = primary; offsets
                  from the clock arithmetic, sync method "assumed").
  suggest-quiet   split one recording at silence: each stretch of audible
                  activity in its precomputed waveform (results/peaks/) is
                  suggested as an episode. Thresholds from config.json
                  "alignment": {"quiet": {"min_quiet_s": 2, "min_active_s": 1,
                  "threshold": 0.1}}. Needs build_peaks.py to have run.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import align                                             # noqa: E402
import dataset                                           # noqa: E402

# PROJECT_DIR points this script at another project's config + results/,
# exactly as it does for serve.py (multi-study setups, the tutorial sandbox).
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
SOURCES = os.path.join(OUT, "sources.csv")
EPISODES = os.path.join(OUT, "episodes.json")


def load_cfg():
    cfg = dataset.load_json(os.path.join(PROJ, "config.json"), {})
    return cfg.get("alignment") or {}


def load_project():
    if not os.path.exists(SOURCES):
        raise SystemExit(f"no {SOURCES} - run scripts/build_sources.py first")
    sources = dataset.load_sources(SOURCES)
    eps = dataset.load_json(EPISODES, None)
    if eps is None:
        eps = dataset.wrap_sources_as_episodes(sources)
    return sources, eps


def write_episodes(eps):
    tmp = EPISODES + ".tmp"
    with open(tmp, "w") as f:
        json.dump(eps, f, indent=1)
    os.replace(tmp, EPISODES)


def parse_utc(s):
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def from_log(args, cfg, sources, eps):
    lg = cfg.get("event_log") or {}
    log_id = args.from_log or lg.get("source_id")
    media_id = args.media or lg.get("media")
    id_col = args.id_col or lg.get("id") or "trial_id"
    start_col = args.start_col or lg.get("start") or "t_start"
    end_col = args.end_col or lg.get("end") or "t_end"
    time_base = args.time_base or lg.get("time_base") or "source"
    by_id = {s["source_id"]: s for s in sources}
    log = by_id.get(log_id)
    media = by_id.get(media_id)
    if not log:
        raise SystemExit(f"unknown event-log source '{log_id}'")
    if not media:
        raise SystemExit(f"unknown media source '{media_id}' (--media)")
    path = os.path.join(args.video_root, log["path"])
    if not os.path.exists(path):
        raise SystemExit(f"log file missing: {path}")
    existing = {e["episode_id"] for e in eps["episodes"]}
    made = 0
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            # with time_base "utc" the columns hold timestamps, parsed below;
            # only source-local seconds are numbers
            t0s = t1s = None
            if time_base != "utc":
                try:
                    t0s, t1s = float(row[start_col]), float(row[end_col])
                except (KeyError, TypeError, ValueError):
                    print(f"  ! skipping unparseable row: {row}", file=sys.stderr)
                    continue
            eid = str(row.get(id_col) or f"log-{made + 1}")
            if eid in existing:
                print(f"  = {eid}: already exists, left alone")
                continue
            if time_base == "utc":
                anchor = parse_utc(media.get("start_utc") or "")
                r0 = parse_utc(str(row.get(start_col) or ""))
                r1 = parse_utc(str(row.get(end_col) or ""))
                if not (anchor and r0 and r1):
                    print(f"  ! {eid}: utc times unparseable, skipped", file=sys.stderr)
                    continue
                t0s = (r0 - anchor).total_seconds()
                t1s = (r1 - anchor).total_seconds()
            eps["episodes"].append({
                "episode_id": eid, "name": eid,
                "order": len(eps["episodes"]) + 1,
                "t0": 0, "t1": round(t1s - t0s, 3), "t1_post": None,
                "sources": [{"source_id": media_id, "role": "primary",
                             "offset": round(t0s, 3), "sync": {"method": "assumed"}}],
                "origin": {"method": "event_log", "source_id": log_id, "row_id": eid},
                "review": True, "flags": [], "meta": {},
            })
            existing.add(eid)
            made += 1
            print(f"  + {eid}: [{t0s}, {t1s}] on {media_id}  (review)")
    return made


def filename_times(args, cfg, sources):
    ft = cfg.get("filename_time") or {}
    pattern, fmt = ft.get("pattern"), ft.get("format")
    if not pattern or not fmt:
        raise SystemExit('config.json needs "alignment": {"filename_time": '
                         '{"pattern": "...", "format": "..."}}')
    rx = re.compile(pattern)
    changed = 0
    for s in sources:
        if s.get("start_utc"):
            continue
        m = rx.search(s["path"])
        if not m:
            continue
        try:
            dt = datetime.datetime.strptime(m.group("ts" if "ts" in rx.groupindex else 0),
                                            fmt)
        except ValueError:
            continue
        s["start_utc"] = dt.isoformat(timespec="seconds")
        changed += 1
        print(f"  {s['source_id']}: start_utc <- {s['start_utc']}")
    return changed


def suggest_overlaps(cfg, sources, eps):
    min_ov = float(cfg.get("overlap_min_s") or 5)
    timed = []
    for s in sources:
        if (s.get("type") or "video") not in ("video", "audio"):
            continue
        t = parse_utc(s.get("start_utc") or "")
        if t is None or s.get("duration") in (None, ""):
            continue
        timed.append({"s": s, "t0": t,
                      "t1": t + datetime.timedelta(seconds=float(s["duration"]))})
    timed.sort(key=lambda x: x["t0"])
    groups, cur = [], []
    for x in timed:
        if cur and (x["t0"] - max(c["t1"] for c in cur)).total_seconds() < -min_ov \
           and x["s"].get("clock") == cur[0]["s"].get("clock"):
            cur.append(x)
        else:
            if len(cur) > 1:
                groups.append(cur)
            cur = [x]
    if len(cur) > 1:
        groups.append(cur)
    existing = {e["episode_id"] for e in eps["episodes"]}
    made = 0
    for grp in groups:
        prim = max(grp, key=lambda x: float(x["s"]["duration"]))
        eid = "sug-" + prim["s"]["source_id"]
        if eid in existing:
            continue
        dur = float(prim["s"]["duration"])
        maps = []
        for x in grp:
            off = (x["t0"] - prim["t0"]).total_seconds() * -1
            maps.append({"source_id": x["s"]["source_id"],
                         "role": "primary" if x is prim else "secondary",
                         "offset": round(-off if x is prim else off, 3) if x is not prim else 0,
                         "sync": {"method": "assumed"}})
        eps["episodes"].append({
            "episode_id": eid, "name": eid, "order": len(eps["episodes"]) + 1,
            "t0": 0, "t1": dur, "t1_post": None, "sources": maps,
            "origin": {"method": "rule:overlap"}, "review": True,
            "flags": [], "meta": {}})
        made += 1
        print(f"  + {eid}: {len(grp)} overlapping sources  (review)")
    return made


def suggest_quiet(args, cfg, sources, eps):
    q = cfg.get("quiet") or {}
    sid = args.suggest_quiet
    by_id = {s["source_id"]: s for s in sources}
    if sid not in by_id:
        raise SystemExit(f"unknown source '{sid}'")
    pk = dataset.load_json(os.path.join(OUT, "peaks", sid + ".json"), None)
    if not pk or not pk.get("peaks"):
        raise SystemExit(f"no peaks for '{sid}' - run scripts/build_peaks.py first")
    regions = align.active_regions(
        pk["peaks"], pk.get("pps") or 50,
        min_quiet_s=float(q.get("min_quiet_s") or 2.0),
        min_active_s=float(q.get("min_active_s") or 1.0),
        threshold=float(q.get("threshold") or 0.1))
    dur = by_id[sid].get("duration") or (len(pk["peaks"]) / (pk.get("pps") or 50))
    if len(regions) < 2 and regions and regions[0][1] - regions[0][0] > 0.9 * dur:
        print(f"  {sid}: audio is active nearly end to end - nothing to split")
        return 0
    existing = {e["episode_id"] for e in eps["episodes"]}
    made = 0
    for i, (a, b) in enumerate(regions):
        eid = f"{sid}-act{i + 1:02d}"
        if eid in existing:
            print(f"  = {eid}: already exists, left alone")
            continue
        eps["episodes"].append({
            "episode_id": eid, "name": eid,
            "order": len(eps["episodes"]) + 1,
            "t0": 0, "t1": round(b - a, 3), "t1_post": None,
            "sources": [{"source_id": sid, "role": "primary",
                         "offset": round(a, 3), "sync": {"method": "assumed"}}],
            "origin": {"method": "rule:quiet", "source_id": sid},
            "review": True, "flags": [], "meta": {}})
        existing.add(eid)
        made += 1
        print(f"  + {eid}: [{a:.1f}, {b:.1f}]s of {sid}  (review)")
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-log", metavar="SOURCE_ID")
    ap.add_argument("--media", metavar="SOURCE_ID")
    ap.add_argument("--id-col")
    ap.add_argument("--start-col")
    ap.add_argument("--end-col")
    ap.add_argument("--time-base", choices=["source", "utc"])
    ap.add_argument("--filename-times", action="store_true")
    ap.add_argument("--suggest-overlaps", action="store_true")
    ap.add_argument("--suggest-quiet", metavar="SOURCE_ID")
    ap.add_argument("--video-root", default=os.environ.get("VIDEO_ROOT")
                    or os.path.join(ROOT, "media"))
    args = ap.parse_args()

    cfg = load_cfg()
    sources, eps = load_project()
    did = False
    if args.filename_times:
        did = True
        if filename_times(args, cfg, sources):
            dataset.write_sources(SOURCES, sources)
    if args.from_log or (cfg.get("event_log") and not args.suggest_overlaps
                         and not args.filename_times and not args.suggest_quiet):
        did = True
        if from_log(args, cfg, sources, eps):
            write_episodes(eps)
    if args.suggest_overlaps:
        did = True
        if suggest_overlaps(cfg, sources, eps):
            write_episodes(eps)
    if args.suggest_quiet:
        did = True
        if suggest_quiet(args, cfg, sources, eps):
            write_episodes(eps)
    if not did:
        ap.print_help()
        raise SystemExit(1)
    print("done — review the suggestions in the episodes view")


if __name__ == "__main__":
    main()
