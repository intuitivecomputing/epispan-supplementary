#!/usr/bin/env python3
"""Inter-rater reliability report over two coders' annotation files.

    python3 scripts/irr_report.py results/annotations.json results/annotations__blue.json

The second coder's file comes from the multi-coder workflow:
    ANNOTATOR=blue python3 serve.py 8001
codes blind into results/annotations__blue.json against the same episodes,
sources and codebook (the project must already be v2).

Writes results/irr/:
  irr_summary.csv        one row per (scope, group): observed and positive
                         agreement, Cohen's kappa, and how much data it rests
                         on. Time groups are seconds-weighted over each
                         episode's full window; episode labels and verdicts
                         are count-based over episodes both coders assigned.
  irr_disagreements.csv  the ADJUDICATION WORKLIST: every stretch where the
                         two coders' labels differ (episode, group, t0, t1,
                         each coder's label, seconds), episode-relative and
                         seekable in the coder.

The math lives in irr.py (pure, tested by tests/test_irr.py).
"""
import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402
import irr                                               # noqa: E402


def load_ann(path):
    with open(path) as f:
        doc = json.load(f)
    if "items" in doc:
        raise SystemExit(f"{path} is a v1 file — open it in the coder once "
                         "(or run scripts/migrate_v1.py) to convert first.")
    return doc.get("episodes") or {}


def annotator_of(records, fallback):
    for r in records.values():
        name = (r.get("provenance") or {}).get("annotator")
        if name:
            return name
    return fallback


def fmtv(x):
    return "" if x is None else f"{x:.3f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file_a", help="first coder's annotations .json")
    ap.add_argument("file_b", help="second coder's annotations .json")
    ap.add_argument("--min-disagreement", type=float, default=0.25,
                    help="drop differing stretches shorter than this (s)")
    ap.add_argument("--out", default=os.path.join(OUT, "irr"))
    args = ap.parse_args()

    ann_a, ann_b = load_ann(args.file_a), load_ann(args.file_b)
    name_a = annotator_of(ann_a, os.path.basename(args.file_a))
    name_b = annotator_of(ann_b, os.path.basename(args.file_b))
    if name_a == name_b:                # same identity in both files: the
        name_a += " (a)"                # worklist columns must still differ
        name_b += " (b)"
    codebook = dataset.load_json(os.path.join(OUT, "codebook.json"), {"groups": []})
    eps_doc = dataset.load_json(os.path.join(OUT, "episodes.json"), None)
    if eps_doc is None:
        sources = dataset.load_sources(os.path.join(OUT, "sources.csv"))
        eps_doc = dataset.wrap_sources_as_episodes(sources)
    episodes = [e for e in eps_doc.get("episodes") or [] if not e.get("deleted")]

    def coded(records, eid):
        r = records.get(eid)
        return bool(r) and not dataset.is_empty_record_v2(r)

    both = [ep for ep in episodes
            if coded(ann_a, ep["episode_id"]) and coded(ann_b, ep["episode_id"])]
    print(f"comparing {name_a!r} vs {name_b!r}: "
          f"{len(both)} episodes coded by both (of {len(episodes)})")
    if not both:
        raise SystemExit("nothing to compare — no episode is coded in both files.")

    tgroups = [g["name"] for g in codebook["groups"]
               if (g.get("scope") or "time") == "time"]
    egroups = [g["name"] for g in codebook["groups"] if g.get("scope") == "episode"]

    summary, worklist = [], []

    for g in tgroups:
        conf, secs = {}, 0.0
        for ep in both:
            eid = ep["episode_id"]
            ra, rb = ann_a[eid], ann_b[eid]
            w0, w1 = ep.get("t0"), ep.get("t1")
            c = irr.time_confusion(ra.get("spans"), rb.get("spans"), g, w0, w1)
            for k, v in c.items():
                conf[k] = conf.get(k, 0.0) + v
            secs += sum(c.values())
            for a, b, la, lb in irr.disagreement_intervals(
                    ra.get("spans"), rb.get("spans"), g, w0, w1,
                    args.min_disagreement):
                worklist.append({
                    "episode_id": eid, "group": g,
                    "t0": round(a - (w0 or 0), 3), "t1": round(b - (w0 or 0), 3),
                    "seconds": round(b - a, 3),
                    name_a: la or "", name_b: lb or ""})
        obs, pos = irr.agreement(conf)
        summary.append({"scope": "time", "group": g,
                        "n_episodes": len(both), "weight": round(secs, 1),
                        "observed_agreement": fmtv(obs),
                        "positive_agreement": fmtv(pos),
                        "kappa": fmtv(irr.kappa(conf))})

    def categorical(scope, g, get):
        pairs = []
        for ep in both:
            va = get(ann_a[ep["episode_id"]])
            vb = get(ann_b[ep["episode_id"]])
            if va or vb:
                pairs.append((va or None, vb or None))
        conf = irr.categorical_confusion(pairs)
        obs, pos = irr.agreement(conf)
        summary.append({"scope": scope, "group": g,
                        "n_episodes": len(pairs), "weight": len(pairs),
                        "observed_agreement": fmtv(obs),
                        "positive_agreement": fmtv(pos),
                        "kappa": fmtv(irr.kappa(conf))})

    for g in egroups:
        categorical("episode", g,
                    lambda r, g=g: ((r.get("episode_tags") or {}).get(g) or {}).get("value"))
    for g in tgroups:
        categorical("verdict", g,
                    lambda r, g=g: ((r.get("tags") or {}).get(g) or {}).get("value"))

    os.makedirs(args.out, exist_ok=True)
    sum_cols = ["scope", "group", "n_episodes", "weight",
                "observed_agreement", "positive_agreement", "kappa"]
    with open(os.path.join(args.out, "irr_summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sum_cols)
        w.writeheader()
        w.writerows(summary)
    work_cols = ["episode_id", "group", "t0", "t1", "seconds", name_a, name_b]
    with open(os.path.join(args.out, "irr_disagreements.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=work_cols)
        w.writeheader()
        w.writerows(worklist)

    print()
    print(f"  {'scope':8s} {'group':16s} {'n':>4s} {'weight':>8s} "
          f"{'obs':>6s} {'pos':>6s} {'kappa':>6s}")
    for row in summary:
        print(f"  {row['scope']:8s} {row['group']:16.16s} {row['n_episodes']:>4d} "
              f"{row['weight']:>8} {row['observed_agreement']:>6s} "
              f"{row['positive_agreement']:>6s} {row['kappa']:>6s}")
    print(f"\n  {len(worklist)} disagreement stretches -> "
          f"{os.path.relpath(os.path.join(args.out, 'irr_disagreements.csv'), ROOT)}"
          f"  (the adjudication worklist)")
    print(f"  summary -> {os.path.relpath(os.path.join(args.out, 'irr_summary.csv'), ROOT)}")


if __name__ == "__main__":
    main()
