#!/usr/bin/env python3
"""OPTIONAL: have an LLM apply your codebook to episode transcripts.
Stdlib only; needs OPENAI_API_KEY (any OpenAI-compatible endpoint).

    OPENAI_API_KEY=sk-…  python3 scripts/llm_annotate.py
    … --definitions defs.csv        # richer label definitions (group,label,description)
    … --episodes ep1 ep2 --force    # redo specific episodes

THE MODEL IS JUST ANOTHER ANNOTATOR. Its output goes to a separate blind
channel, results/annotations__llm.json -- never into your own coding -- so
the whole multi-coder toolchain doubles as the review workflow:

    python3 scripts/irr_report.py results/annotations.json results/annotations__llm.json

gives agreement/kappa between you and the model, and irr_disagreements.csv
is the worklist of stretches to audit. Open the channel itself with
    ANNOTATOR=llm python3 serve.py 8001
to inspect or correct its spans in the coder (each carries `why`, the
model's one-line rationale, in the span data).

Only episodes with a timed transcript are coded (this plug-in reads text,
not pixels -- see vlm_labels.py for frames). Proposed spans are validated
against the codebook: unknown labels are dropped and reported, bounds are
clamped to the episode. Re-runs skip episodes already in the channel.

PRIVACY: with a cloud endpoint this sends TRANSCRIPT TEXT (not audio/video).
"""
import argparse
import csv
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402
import transcripts                                       # noqa: E402
import api_common as api                                 # noqa: E402

CHANNEL = os.path.join(OUT, "annotations__llm.json")
MAX_TRANSCRIPT_CHARS = 12000

SYSTEM = (
    "You are a behavioral-coding assistant for interaction research. Apply "
    "the given codebook to the transcript of ONE interaction episode. Use "
    "ONLY the group, label, sub and sub2 names listed (a sub2 belongs to "
    "the sub it is listed under). Times are seconds on the "
    "episode timeline. Spans should cover the stretches where the behavior "
    "occurs; labels in the same group must not overlap each other. If "
    "nothing in a group applies, code nothing for it. Reply with STRICT "
    'JSON: {"spans": [{"group": …, "label": …, "t0": …, "t1": …, '
    '"sub": optional, "sub2": optional, "why": "one short sentence"}], '
    '"episode_labels": {"<episode-scope group>": "<label>"}}. '
    "Omit episode_labels you are unsure about.")


def codebook_text(codebook, defs):
    lines = []
    for g in codebook.get("groups") or []:
        scope = g.get("scope") or "time"
        lines.append(f"GROUP {g.get('name')!r} "
                     f"({'episode-level, pick at most one' if scope == 'episode' else 'time spans'}"
                     f"{', mutually exclusive' if g.get('exclusive', True) else ''}):")
        for l in g.get("labels") or []:
            d = defs.get((g.get("name"), l.get("name"))) or l.get("desc") or ""
            lines.append(f"  - {l.get('name')}" + (f": {d}" if d else ""))
            for c in l.get("children") or []:
                cd = defs.get((g.get("name"), c.get("name"))) or ""
                lines.append(f"      sub: {c.get('name')}" + (f": {cd}" if cd else ""))
                for gc in c.get("children") or []:
                    gd = defs.get((g.get("name"), gc.get("name"))) or ""
                    lines.append(f"          sub2: {gc.get('name')}"
                                 + (f": {gd}" if gd else ""))
    return "\n".join(lines)


def load_defs(path):
    defs = {}
    if not path:
        return defs
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            defs[(r.get("group"), r.get("label"))] = (r.get("description") or "").strip()
    return defs


def episode_transcript(ep, by_src, video_root):
    """The episode's utterances in episode time, or None."""
    tmap = next((m for m in ep.get("sources") or []
                 if m.get("role") == "transcript"), None) \
        or next((m for m in ep.get("sources") or []
                 if m.get("role") == "primary"), None)
    src = by_src.get((tmap or {}).get("source_id") or "", {})
    rel = src.get("transcript_rel") or (
        src.get("path") if src.get("type") == "transcript" else "")
    if not rel or (tmap or {}).get("offset") is None:
        return None
    full = os.path.join(video_root, rel)
    if not os.path.exists(full):
        return None
    try:
        doc = transcripts.parse_transcript(full)
    except Exception:
        return None
    if not doc.get("timed"):
        return None
    t0, t1 = ep.get("t0"), ep.get("t1")
    out = []
    for u in doc["utterances"]:
        a = dataset.src_to_ep(u["t0"], tmap)
        b = dataset.src_to_ep(u["t1"], tmap)
        if t1 is not None and (b < (t0 or 0) or a > t1):
            continue
        who = (u.get("speaker") or "?")
        out.append(f"[{a:.1f}-{b:.1f}] {who}: {u['text']}")
    return "\n".join(out) if out else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--definitions", help="CSV of group,label,description")
    ap.add_argument("--episodes", nargs="*", help="episode ids (default: all)")
    ap.add_argument("--force", action="store_true",
                    help="redo episodes already in the llm channel")
    ap.add_argument("--video-root", default=os.environ.get("VIDEO_ROOT")
                    or os.path.join(ROOT, "media"))
    args = ap.parse_args()

    codebook = dataset.load_json(os.path.join(OUT, "codebook.json"), {"groups": []})
    if not any((g.get("scope") or "time") == "time" and g.get("labels")
               for g in codebook["groups"]):
        raise SystemExit("the codebook has no time-span labels yet - build it "
                         "in the app (+ add label) or copy examples/"
                         "codebook.example.json, then rerun")
    cfg = dataset.load_json(os.path.join(PROJ, "config.json"), {})
    model = args.model or (cfg.get("ai") or {}).get("chat_model") or "gpt-4o-mini"
    defs = load_defs(args.definitions)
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
    egroups = {g["name"]: {l.get("name") for l in g.get("labels") or []}
               for g in codebook["groups"] if g.get("scope") == "episode"}
    scheme_hash = dataset.codebook_hash(codebook)
    cb_text = codebook_text(codebook, defs)

    api.api_key()
    api.privacy_banner(f"transcript text for up to {len(episodes)} episode(s) "
                       f"[model {model}]")

    done = skipped = 0
    for ep in episodes:
        eid = ep["episode_id"]
        if eid in chan["episodes"] and not args.force:
            skipped += 1
            continue
        text = episode_transcript(ep, by_src, args.video_root)
        if not text:
            print(f"  - {eid}: no timed transcript, skipped")
            continue
        if len(text) > MAX_TRANSCRIPT_CHARS:
            print(f"  ! {eid}: transcript truncated to {MAX_TRANSCRIPT_CHARS} chars")
            text = text[:MAX_TRANSCRIPT_CHARS]
        t0 = ep.get("t0") or 0
        t1 = ep.get("t1")
        user = (f"CODEBOOK:\n{cb_text}\n\n"
                f"EPISODE {eid!r}, timeline {t0:.1f}s to "
                f"{('%.1f' % t1) if t1 is not None else '?'}s.\n"
                f"TRANSCRIPT ([start-end] speaker: text):\n{text}")
        print(f"  {eid}: asking {model}…")
        reply = api.chat([{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": user}], model)
        parsed = api.extract_json(reply) or {}
        kept, dropped = api.validate_spans(parsed.get("spans"), codebook, t0,
                                           t1 if t1 is not None else 1e9)
        now = datetime.datetime.now().isoformat(timespec="seconds")
        by = "llm:" + model
        for sp in kept:
            sp["by"], sp["at"] = by, now
        etags = {}
        for g, lab in (parsed.get("episode_labels") or {}).items():
            if g in egroups and lab in egroups[g]:
                etags[g] = {"value": lab, "edited": False}
            elif lab:
                dropped.append(("unknown episode label", {g: lab}))
        chan["episodes"][eid] = {
            "status": "in_progress", "coder": by,
            "provenance": {"annotator": by, "created": now, "modified": now,
                           "scheme_version": 2, "scheme_hash": scheme_hash},
            "note": f"machine-coded from transcript ({model}); review before use",
            "flagged": False, "actors": [], "active_actor": None,
            "spans": kept, "events": [], "tags": {}, "episode_tags": etags,
            "windows": [], "bounds_edited": {},
        }
        done += 1
        print(f"    {len(kept)} spans, {len(etags)} episode labels"
              + (f"; dropped {len(dropped)}: "
                 + "; ".join(sorted({r for r, _ in dropped})) if dropped else ""))

    tmp = CHANNEL + ".tmp"
    with open(tmp, "w") as f:
        json.dump(chan, f, indent=1)
    os.replace(tmp, CHANNEL)
    print(f"\n{done} episodes coded, {skipped} already present -> "
          f"{os.path.relpath(CHANNEL, ROOT)}")
    print("compare against your own coding:\n"
          "  python3 scripts/irr_report.py results/annotations.json "
          "results/annotations__llm.json")


if __name__ == "__main__":
    main()
