#!/usr/bin/env python3
"""Migrate a v1 project (queue.csv + item/interaction annotations) to the v2
episode model. Stdlib only.

    python3 scripts/migrate_v1.py --dry-run     # print the episode table
    python3 scripts/migrate_v1.py               # write v2, archive v1

Writes results/sources.csv, results/episodes.json and a v2
results/annotations.json; the v1 originals are MOVED to results/v1/ first,
never edited. Refuses to run when v2 files already exist.

The conversion is deterministic and lossless: offsets are 0, episode bounds
keep former video time, every span/event/tag value is copied verbatim. Each
v1 item with N interactions becomes N episodes (ids `item` or `item__intN`).

The server performs this same conversion in memory when it finds only v1
files, so running this script is optional for casual use -- it exists so a
real study migration is explicit, inspectable and versioned in git.
"""
import argparse
import csv
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402

OUT = os.path.join(PROJ, "results")
V1DIR = os.path.join(OUT, "v1")

QUEUE = os.path.join(OUT, "queue.csv")
ANN = os.path.join(OUT, "annotations.json")
SOURCES = os.path.join(OUT, "sources.csv")
EPISODES = os.path.join(OUT, "episodes.json")

_QUEUE_FLOATS = ("duration", "auto_start", "auto_end", "coverage",
                 "alt_duration", "alt_coverage", "alt_start", "alt_end")


def load_queue():
    rows = []
    if not os.path.exists(QUEUE):
        return rows
    with open(QUEUE, newline="") as f:
        for r in csv.DictReader(f):
            for c in _QUEUE_FLOATS:
                if c in r:
                    r[c] = float(r[c]) if r.get(c) not in (None, "") else None
            rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print, write nothing")
    ap.add_argument("--name", default=None, help="dataset name (default: folder name)")
    args = ap.parse_args()

    for p in (SOURCES, EPISODES):
        if os.path.exists(p):
            raise SystemExit(f"{p} already exists — this project looks migrated. "
                             "Remove the v2 files first if you really mean to redo it.")
    queue = load_queue()
    ann1 = dataset.load_json(ANN, {"version": 1, "items": {}})
    if ann1.get("version", 1) >= 2 or "episodes" in ann1:
        raise SystemExit("annotations.json is already v2; nothing to migrate.")
    if not queue and not ann1.get("items"):
        raise SystemExit("nothing to migrate: no queue.csv rows and no v1 annotations.")

    name = args.name or os.path.basename(ROOT)
    sources, eps_doc, ann2 = dataset.v1_to_v2(queue, ann1, dataset_name=name)
    eps_doc["dataset"]["created"] = datetime.datetime.now().isoformat(timespec="seconds")

    n_coded = sum(1 for r in ann2["episodes"].values()
                  if not dataset.is_empty_record_v2(r))
    print(f"{len(queue)} queue rows + {len(ann1.get('items', {}))} coded items")
    print(f"  -> {len(sources)} sources, {len(eps_doc['episodes'])} episodes, "
          f"{n_coded} coded records")
    for ep in eps_doc["episodes"]:
        srcs = "+".join(m["source_id"] for m in ep["sources"])
        print(f"  {ep['episode_id']:30s} [{ep['t0']}, {ep['t1']}]  {srcs}")
    if args.dry_run:
        print("(dry run: nothing written)")
        return

    os.makedirs(V1DIR, exist_ok=True)
    for p in (QUEUE, ANN):
        if os.path.exists(p):
            shutil.move(p, os.path.join(V1DIR, os.path.basename(p)))
    dataset.write_sources(SOURCES, sources)
    for path, doc in ((EPISODES, eps_doc), (ANN, ann2)):
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, path)
    print(f"v1 originals archived to {V1DIR}")
    print("migrated. Start the server and check the episodes view.")


if __name__ == "__main__":
    main()
