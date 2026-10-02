#!/usr/bin/env python3
"""Entity-candidate plug-in: propose that actors in DIFFERENT episodes are
the same person, for manual review in the episodes view. Stdlib only.

    python3 scripts/suggest_entities.py [--annotations results/annotations.json]

This is the reference implementation of the ENTITY PLUG-IN CONTRACT: any
external tool -- face clustering, speaker diarization, a hand-made spreadsheet
-- participates by writing the same structures into results/entities.json:

  {"version": 1,
   "entities":   [{"entity_id", "kind", "name", "episode_id", "meta": {}}],
   "candidates": [{"id", "a", "b", "score", "method", "note",
                   "status": "pending"}]}

A candidate proposes that entity `b` is the same real-world entity as `a`.
The episodes view lists pending candidates; accepting one records
`merged_into` on the losing entity (nothing is deleted, decisions stamp who/
when), rejecting keeps it as a tombstone. The core system is agnostic to how
candidates were generated -- `method` and `score` are provenance, not logic.

This built-in plug-in needs no dependencies: it makes one entity per
(episode, actor) from the annotations and suggests merging actors whose
names match case-insensitively across episodes (transcript speaker names
travel with recurring participants surprisingly often). Re-running is
idempotent: existing entities and decided candidates are left alone.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402

ENTITIES = os.path.join(OUT, "entities.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--annotations", default=os.path.join(OUT, "annotations.json"))
    args = ap.parse_args()

    ann = dataset.load_json(args.annotations, {"episodes": {}})
    if "items" in ann:
        raise SystemExit("annotations are v1 - open the project in the coder "
                         "once (or run scripts/migrate_v1.py) first")
    doc = dataset.load_json(ENTITIES, {"version": 1, "entities": [], "candidates": []})
    known = {e["entity_id"] for e in doc["entities"]}
    decided = {c["id"] for c in doc["candidates"]}

    # one entity per (episode, actor) that carries a name
    added_e = 0
    for eid, r in sorted((ann.get("episodes") or {}).items()):
        for a in r.get("actors") or []:
            name = (a.get("name") or "").strip()
            if not name:
                continue
            ent_id = f"{eid}:{a.get('id')}"
            if ent_id in known:
                continue
            doc["entities"].append({"entity_id": ent_id, "kind": "person",
                                    "name": name, "episode_id": eid,
                                    "meta": {"actor_id": a.get("id")}})
            known.add(ent_id)
            added_e += 1

    # candidates: same normalized name in different episodes
    by_name = {}
    for e in doc["entities"]:
        by_name.setdefault((e.get("name") or "").strip().lower(), []).append(e)
    added_c = 0
    for name, ents in sorted(by_name.items()):
        if not name or len(ents) < 2:
            continue
        first = ents[0]
        for other in ents[1:]:
            if other.get("episode_id") == first.get("episode_id"):
                continue                     # same-episode duplicates are the coder's call
            cid = f"{first['entity_id']}__{other['entity_id']}"
            if cid in decided:
                continue
            doc["candidates"].append({
                "id": cid, "a": first["entity_id"], "b": other["entity_id"],
                "score": 1.0, "method": "name-match",
                "note": f"actor name {first.get('name')!r} appears in both",
                "status": "pending"})
            decided.add(cid)
            added_c += 1

    tmp = ENTITIES + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=1)
    os.replace(tmp, ENTITIES)
    pending = sum(1 for c in doc["candidates"]
                  if (c.get("status") or "pending") == "pending")
    print(f"entities: +{added_e} (now {len(doc['entities'])})   "
          f"candidates: +{added_c} ({pending} pending)")
    print("review them in the episodes view (sources panel, bottom)")


if __name__ == "__main__":
    main()
