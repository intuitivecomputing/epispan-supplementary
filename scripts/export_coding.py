#!/usr/bin/env python3
"""Flatten episode annotations into analysis-ready CSVs. Stdlib only.

    python3 scripts/export_coding.py                        # the default project
    python3 scripts/export_coding.py --project my-study     # projects/my-study
    python3 scripts/export_coding.py --project my-study --out /path/to/folder

Which project: --project NAME (a project created from the landing page, i.e.
projects/NAME), else PROJECT_DIR, else the folder this tool lives in. The
coder's "export" button runs this same script for the project that is open.

Writes into the project's results/ (or --out, any folder you like):
  spans.csv            one row per coded span (subcodes, actor, provenance,
                       plus a source-local locator for finding the raw moment)
  events.csv           one row per point event, with the same locator
  episode_summary.csv  ONE ROW PER EPISODE x ANALYSIS WINDOW (the implicit
                       `full` window plus any named windows): per-label
                       presence / seconds / fraction, per-subcode (both
                       levels) and per-actor seconds, dominant label, switch counts,
                       verdicts, episode-level labels, flags, provenance
  utterances.csv       every timed transcript row with per-label overlap
                       seconds, so speech and codes cross without joins

Times are relative to each episode's start (t - t0), so episodes constructed
anywhere in a long recording export identically. The dominant-label tie
policy comes from config.json "export": {"dominant_ties": "null"|"first"}
and is printed with every run. The measures live in measures.py, mirrored by
JS twins in the UI, so the live summary can never disagree with this export.
"""
import argparse
import csv
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

sys.path.insert(0, ROOT)
import dataset                                           # noqa: E402
import measures                                          # noqa: E402
import transcripts                                       # noqa: E402


def resolve_project(name):
    """The project directory to export: --project NAME (under the server's
    projects folder), else PROJECT_DIR, else the tool's own folder."""
    if not name:
        return os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
    import serve
    slug = serve._slugify(name)
    pdir = os.path.join(serve.PROJECTS_ROOT, slug) if slug else None
    if not pdir or not os.path.isdir(pdir):
        have = sorted(n for n in os.listdir(serve.PROJECTS_ROOT)
                      if os.path.isdir(os.path.join(serve.PROJECTS_ROOT, n))) \
            if os.path.isdir(serve.PROJECTS_ROOT) else []
        raise SystemExit(f"no project named '{name}' under {serve.PROJECTS_ROOT}\n"
                         f"  projects: {', '.join(have) or '(none yet)'}")
    return pdir


def default_video_root(proj, cfg):
    """Where the project's media lives, resolved the way the server does:
    VIDEO_ROOT, else config "video_root", else the project's own media/,
    else the tool's media/ (the sample data)."""
    if os.environ.get("VIDEO_ROOT"):
        return os.environ["VIDEO_ROOT"]
    vr = cfg.get("video_root")
    if vr:
        return vr if os.path.isabs(vr) else os.path.join(proj, vr)
    own = os.path.join(proj, "media")
    return own if os.path.isdir(own) else os.path.join(ROOT, "media")


def load_json(path, default=None):
    if not os.path.exists(path):
        if default is None:
            raise SystemExit(f"missing {path}")
        return default
    with open(path) as f:
        return json.load(f)


def write_csv(path, cols, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)
    return len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", metavar="NAME",
                    help="export projects/NAME (a project made on the landing "
                         "page); default: PROJECT_DIR, else this tool's folder")
    ap.add_argument("--out", metavar="FOLDER",
                    help="folder to write the CSVs into, created if missing "
                         "(default: the project's results/)")
    ap.add_argument("--annotations", metavar="FILE",
                    help="annotations file to read (default: the project's "
                         "results/annotations.json; pass annotations__NAME.json "
                         "for another coder's channel)")
    ap.add_argument("--video-root", metavar="FOLDER",
                    help="where the media and transcripts live (default: the "
                         "project's configured media folder)")
    args = ap.parse_args(argv)

    PROJ = resolve_project(args.project)
    results = os.path.join(PROJ, "results")
    CODEBOOK = os.path.join(results, "codebook.json")
    SOURCES_CSV = os.path.join(results, "sources.csv")
    EPISODES = os.path.join(results, "episodes.json")
    cfg = load_json(os.path.join(PROJ, "config.json"), {})
    args.annotations = args.annotations or os.path.join(results, "annotations.json")
    args.out = os.path.abspath(args.out or results)
    args.video_root = args.video_root or default_video_root(PROJ, cfg)
    os.makedirs(args.out, exist_ok=True)

    ann = load_json(args.annotations, {"episodes": {}})
    if "items" in ann:
        raise SystemExit("annotations are v1 — open the project in the coder once "
                         "(or run scripts/migrate_v1.py) to convert, then export.")
    records = ann.get("episodes") or {}
    codebook = load_json(CODEBOOK, {"groups": []})
    sources = dataset.load_sources(SOURCES_CSV)
    by_src = {s["source_id"]: s for s in sources}
    # dataset.load_json returns the default when the file is absent; the local
    # load_json would abort — and no episodes.json (auto-wrap) is a normal state
    eps_doc = dataset.load_json(EPISODES, None) \
        or dataset.wrap_sources_as_episodes(sources, record_ids=records.keys())
    episodes = [e for e in eps_doc.get("episodes") or [] if not e.get("deleted")]
    episodes.sort(key=lambda e: e.get("order") or 0)

    tie_policy = ((cfg.get("export") or {}).get("dominant_ties") or "null")
    print(f"dominant-label tie policy: {tie_policy!r} "
          f"(ties/uncoded -> {'first-ranked label' if tie_policy == 'first' else 'empty'})")

    tgroups = [g for g in codebook["groups"] if (g.get("scope") or "time") == "time"]
    egroups = [g for g in codebook["groups"] if g.get("scope") == "episode"]
    labels = [(g["name"], l["name"]) for g in tgroups for l in g["labels"]]
    time_cols = [f"t_{g}_{l}" for g, l in labels]

    # meta passthrough: the union of episode meta keys, in first-seen order
    meta_keys = []
    for ep in episodes:
        for k in (ep.get("meta") or {}):
            if k not in meta_keys:
                meta_keys.append(k)

    def ident_of(ep, r):
        d = {"episode_id": ep["episode_id"], "name": ep.get("name") or "",
             "status": (r or {}).get("status", "new"),
             "flagged": (r or {}).get("flagged", False)}
        for k in meta_keys:
            d[k] = (ep.get("meta") or {}).get(k, "")
        return d

    ident_cols = ["episode_id", "name"] + meta_keys + ["status", "flagged"]

    span_rows, event_rows, summ_rows, utter_rows = [], [], [], []
    sub_cols, actor_cols = set(), set()
    overrides = defaultdict(lambda: [0, 0])
    open_ended = set()        # coded episodes with no known start or end
    n_eps = n_win = 0

    for ep in episodes:
        r = records.get(ep["episode_id"])
        eid = ep["episode_id"]
        t0, t1 = ep.get("t0"), ep.get("t1")
        prim = dataset_primary(ep)
        prim_src = by_src.get((prim or {}).get("source_id"), {})
        rel = lambda t: round(float(t) - (t0 or 0), 3)
        n_eps += 1
        if not r:
            # never-opened episodes still get a summary row for the full window
            row = ident_of(ep, None)
            row.update(window_fields("full", "full", t0, t1, t0, t1))
            summ_rows.append(row)
            n_win += 1
            continue
        ident = ident_of(ep, r)
        actors = {a.get("id"): a for a in r.get("actors") or []}
        aname = lambda x: (actors.get(x.get("actor")) or {}).get("name", "") \
            if x.get("actor") else ""

        for sp in r.get("spans") or []:
            if sp.get("t1") is None:
                continue
            span_rows.append(dict(
                ident, group=sp["group"], label=sp["label"], sub=sp.get("sub", ""),
                sub2=sp.get("sub2", "") if sp.get("sub") else "",
                actor=sp.get("actor", ""), actor_name=aname(sp),
                t0=rel(sp["t0"]), t1=rel(sp["t1"]),
                duration=round(float(sp["t1"]) - float(sp["t0"]), 3),
                post_window=(t1 is not None and float(sp["t0"]) >= float(t1)),
                by=sp.get("by", ""), at=sp.get("at", ""),
                src_id=prim_src.get("source_id", ""),
                t0_src=round(dataset.ep_to_src(float(sp["t0"]), prim), 3),
            ))
        for ev in r.get("events") or []:
            event_rows.append(dict(
                ident, group=ev["group"], label=ev["label"],
                actor=ev.get("actor", ""), actor_name=aname(ev),
                t=rel(ev["t"]),
                post_window=(t1 is not None and float(ev["t"]) >= float(t1)),
                by=ev.get("by", ""), at=ev.get("at", ""),
                src_id=prim_src.get("source_id", ""),
                t_src=round(dataset.ep_to_src(float(ev["t"]), prim), 3),
            ))

        # ---- one summary row per window (full + named) ----
        wins = [("full", "full", t0, t1)]
        for w in r.get("windows") or []:
            wins.append((w.get("id") or w.get("name"), w.get("name") or "", w["t0"], w["t1"]))
        spans = [s for s in r.get("spans") or [] if s.get("t1") is not None]
        sync_confs = [m.get("sync", {}).get("confidence")
                      for m in ep.get("sources") or []
                      if m.get("sync", {}).get("confidence") is not None]
        for wid, wname, w0, w1 in wins:
            n_win += 1
            row = dict(ident)
            row.update(window_fields(wid, wname, w0, w1, t0, t1))
            # An episode whose end was never measured (sources.csv has no
            # duration when ffprobe is absent, and nothing wrote the bounds
            # the coder adopted from the video) is open-ended: its spans
            # still count in full. Only the fractions, which need a
            # duration, stay empty.
            if w0 is None or w1 is None:
                open_ended.add(eid)
            c0 = float("-inf") if w0 is None else w0
            c1 = float("inf") if w1 is None else w1
            coded = 0.0
            for g in tgroups:
                per_label, per_sub, per_actor = measures.label_seconds(
                    spans, g["name"], c0, c1)
                for _, l in [(g["name"], l["name"]) for l in g["labels"]]:
                    s = per_label.get(l, 0.0)
                    row[f"t_{g['name']}_{l}"] = round(s, 3)
                    row[f"f_{g['name']}_{l}"] = round(s / (w1 - w0), 3) \
                        if (w0 is not None and w1 is not None and w1 > w0) else ""
                    row[f"p_{g['name']}_{l}"] = 1 if s > 0 else 0
                for (l, sub), s in per_sub.items():
                    c = f"t_{g['name']}_{l}_{sub}"
                    row[c] = round(s, 3)
                    sub_cols.add(c)
                for (l, sub, sub2), s in measures.sub2_seconds(
                        spans, g["name"], c0, c1).items():
                    c = f"t_{g['name']}_{l}_{sub}_{sub2}"
                    row[c] = round(s, 3)
                    sub_cols.add(c)
                for (l, act), s in per_actor.items():
                    an = (actors.get(act) or {}).get("name", act)
                    c = f"t_{g['name']}__{an}"
                    row[c] = round(row.get(c, 0.0) + s, 3)
                    actor_cols.add(c)
                row[f"{g['name']}_dominant"] = measures.dominant_label(
                    per_label, tie_policy) or ""
                row[f"{g['name']}_switches"] = measures.switch_count(
                    spans, g["name"], c0, c1)
                coded += sum(per_label.values())
            row["coded_seconds"] = round(coded, 3)
            row["coded_fraction"] = round(coded / (w1 - w0), 3) \
                if (w0 is not None and w1 is not None and w1 > w0) else ""
            if wid == "full":                     # verdicts + episode labels once
                for g in tgroups:
                    tg = (r.get("tags") or {}).get(g["name"]) or {}
                    row[f"{g['name']}_tag"] = tg.get("value") or ""
                    row[f"{g['name']}_auto"] = tg.get("auto") or ""
                    row[f"{g['name']}_edited"] = tg.get("edited", False)
                    overrides[g["name"]][1] += 1
                    if tg.get("edited"):
                        overrides[g["name"]][0] += 1
                for g in egroups:
                    et = (r.get("episode_tags") or {}).get(g["name"]) or {}
                    row[g["name"]] = et.get("value") or ""
            prov = r.get("provenance") or {}
            row.update(n_events=len(r.get("events") or []),
                       n_spans=len(spans),
                       n_sources=len(ep.get("sources") or []),
                       sync_min_confidence=round(min(sync_confs), 2) if sync_confs else "",
                       flags=";".join(ep.get("flags") or []),
                       review=bool(ep.get("review")),
                       origin_method=(ep.get("origin") or {}).get("method", ""),
                       annotator=prov.get("annotator", ""),
                       modified=prov.get("modified", ""),
                       scheme_hash=prov.get("scheme_hash", ""),
                       note=r.get("note") or "")
            summ_rows.append(row)

        # ---- utterances joined to codes ----
        tmap = next((m for m in ep.get("sources") or []
                     if m.get("role") == "transcript"), None) or prim
        tsrc = by_src.get((tmap or {}).get("source_id"), {})
        trel = tsrc.get("transcript_rel") or (
            tsrc.get("path") if tsrc.get("type") == "transcript" else "")
        tpath = os.path.join(args.video_root, trel) if trel else ""
        if trel and os.path.exists(tpath) and tmap.get("offset") is not None:
            try:
                tdoc = transcripts.parse_transcript(tpath)
            except Exception as e:
                print(f"  ! {eid}: transcript unreadable ({e})", file=sys.stderr)
                tdoc = None
            if tdoc and tdoc["timed"]:
                for u in tdoc["utterances"]:
                    ut0 = dataset.src_to_ep(u["t0"], tmap)    # into episode time
                    ut1 = dataset.src_to_ep(u["t1"], tmap)
                    if t0 is not None and t1 is not None and (ut1 < t0 or ut0 > t1):
                        continue                              # outside the episode
                    urow = dict(ident, utt_index=u["i"],
                                t0=rel(ut0), t1=rel(ut1),
                                speaker=u["speaker"], text=u["text"])
                    n_over = 0
                    per = defaultdict(float)
                    for sp in spans:
                        a = max(float(sp["t0"]), ut0)
                        b = min(float(sp["t1"]), ut1)
                        if b > a:
                            n_over += 1
                            per[(sp["group"], sp["label"])] += b - a
                    for g, l in labels:
                        urow[f"t_{g}_{l}"] = round(per.get((g, l), 0.0), 3)
                    urow["n_overlapping_spans"] = n_over
                    utter_rows.append(urow)

    span_cols = ident_cols + ["group", "label", "sub", "sub2", "actor", "actor_name",
                              "t0", "t1", "duration", "post_window",
                              "by", "at", "src_id", "t0_src"]
    event_cols = ident_cols + ["group", "label", "actor", "actor_name", "t",
                               "post_window", "by", "at", "src_id", "t_src"]
    summ_cols = (ident_cols
                 + ["window_id", "window_name", "window_t0", "window_t1",
                    "window_duration"]
                 + [f"{p}_{g}_{l}" for g, l in labels for p in ("t", "f", "p")]
                 + sorted(sub_cols) + sorted(actor_cols)
                 + [f"{g['name']}_{s}" for g in tgroups
                    for s in ("dominant", "switches", "tag", "auto", "edited")]
                 + [g["name"] for g in egroups]
                 + ["coded_seconds", "coded_fraction", "n_spans", "n_events",
                    "n_sources", "sync_min_confidence", "flags", "review",
                    "origin_method", "annotator", "modified", "scheme_hash", "note"])
    utter_cols = (ident_cols + ["utt_index", "t0", "t1", "speaker", "text"]
                  + time_cols + ["n_overlapping_spans"])

    n1 = write_csv(os.path.join(args.out, "spans.csv"), span_cols, span_rows)
    n2 = write_csv(os.path.join(args.out, "events.csv"), event_cols, event_rows)
    n3 = write_csv(os.path.join(args.out, "episode_summary.csv"), summ_cols, summ_rows)
    n4 = write_csv(os.path.join(args.out, "utterances.csv"), utter_cols, utter_rows) \
        if utter_rows else 0

    print(f"exported {n_eps} episodes / {n_win} window rows")
    print(f"  into {args.out}")
    print(f"  {n1:5d} spans      -> spans.csv")
    print(f"  {n2:5d} events     -> events.csv")
    print(f"  {n3:5d} rows       -> episode_summary.csv")
    if n4:
        print(f"  {n4:5d} utterances -> utterances.csv")
    if open_ended:
        print(f"  note: {len(open_ended)} coded episode(s) have no known length "
              f"({', '.join(sorted(open_ended)[:4])}"
              f"{', ...' if len(open_ended) > 4 else ''}): their seconds are "
              f"exported, their fractions and durations are left empty. Set the "
              f"episode end in the coder (go to the end, press the set-end key), "
              f"or install ffmpeg and rebuild sources.csv, to fill them in.")
    if any(t for _, t in overrides.values()):
        print("  verdict override rate (coder vs majority-span):")
        for g, (o, t) in overrides.items():
            print(f"    {g:12s} {o}/{t}" + (f"  ({100*o/t:.0f}%)" if t else ""))


def window_fields(wid, wname, w0, w1, t0, t1):
    dur = round(float(w1) - float(w0), 3) if (w0 is not None and w1 is not None) else ""
    return {"window_id": wid, "window_name": wname,
            "window_t0": round(float(w0) - float(t0), 3) if (w0 is not None and t0 is not None) else "",
            "window_t1": round(float(w1) - float(t0), 3) if (w1 is not None and t0 is not None) else "",
            "window_duration": dur}


def dataset_primary(ep):
    return next((m for m in ep.get("sources") or [] if m.get("role") == "primary"), None)


if __name__ == "__main__":
    main()
