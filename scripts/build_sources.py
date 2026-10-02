#!/usr/bin/env python3
"""Build results/sources.csv from folders of media and data files. Stdlib only.

    python3 scripts/build_sources.py                     # scans ./media
    python3 scripts/build_sources.py /path/to/data
    python3 scripts/build_sources.py /path --project my-study   # own project
    python3 scripts/build_sources.py /path --meta extra.csv

Each PROJECT has exactly one results/sources.csv (that is what the app
loads), so a second dataset belongs in its own project, not in a second
csv: --project NAME writes into projects/NAME, creating it first when
needed (with video_root pointing at the data folder). The landing page's
"new project" form does the same thing without a terminal.

One row per file the tool can use as a SOURCE: videos, standalone audio,
standalone transcripts, and event logs (any .csv whose header matches the
configured event-log columns, or named *events*.csv). Sidecar audio and
transcripts that share a video's filename stem are NOT separate sources --
they attach to the video row as `audio_rel` / `transcript_rel`, exactly like
v1. Durations via ffprobe when available.

Episodes are built separately (scripts/build_episodes.py) or by hand in the
episodes view; a fresh sources.csv with no episodes.json makes the server
auto-wrap each video as one episode so the tool is usable immediately.

--meta CSV joins extra columns by source_id; columns named like source
columns (start_utc, clock, device, ...) land in place, everything else is
carried through to exports.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
from shutil import which

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402

VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi")
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".flac", ".ogg")
TRANSCRIPT_EXT = (".csv", ".srt", ".vtt", ".txt")


def probe_duration(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
            capture_output=True, text=True, timeout=30)
        return round(float(json.loads(out.stdout)["format"]["duration"]), 3)
    except Exception:
        return None


def walk(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            out.append(rel)
    return out


def has_rows(path):
    """True when the csv holds actual data rows (a header alone is not an
    inventory worth protecting — empty-template projects ship one)."""
    try:
        with open(path, newline="") as f:
            return any(True for _ in csv.DictReader(f))
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("data_root", nargs="?")
    ap.add_argument("--project", metavar="NAME",
                    help="write into projects/NAME (created if missing, with "
                         "video_root set to the data folder)")
    ap.add_argument("--meta", help="CSV of extra columns, joined on source_id")
    ap.add_argument("--meta-key", default="source_id")
    ap.add_argument("--id", choices=["stem", "relpath"], default="stem")
    ap.add_argument("--out", help="explicit output path (default: the "
                    "project's results/sources.csv)")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    created = repoint = None
    if args.project:
        import serve
        slug = serve._slugify(args.project)
        if not slug:
            raise SystemExit("--project needs a usable name (letters, digits, - or _)")
        pdir = os.path.join(serve.PROJECTS_ROOT, slug)
        if not os.path.isdir(pdir):
            if not args.data_root:
                raise SystemExit("creating a new project needs the data folder: "
                                 f"build_sources.py /path/to/data --project {slug}")
            pdir, slug = serve._create_project({
                "name": args.project, "template": "empty",
                "config": {"video_root": os.path.abspath(args.data_root)}})
            created = slug
        else:
            cfg_path = os.path.join(pdir, "config.json")
            cfg = dataset.load_json(cfg_path, {})
            own = os.path.join(pdir, "media")
            vr = cfg.get("video_root")
            # where the server will look for this project's media: its
            # video_root, else its own media/ folder
            serving = (vr if os.path.isabs(vr) else os.path.join(pdir, vr)) if vr \
                else (own if os.path.isdir(own) else None)
            if not args.data_root:
                args.data_root = serving
            elif os.path.abspath(args.data_root) != os.path.abspath(serving or ""):
                # sources.csv paths are relative to the scanned folder, so an
                # existing project (one made "empty" on the landing page) has
                # to be pointed there too, or every video 404s in the coder
                repoint = (cfg_path, cfg, os.path.abspath(args.data_root))
        args.out = args.out or os.path.join(pdir, "results", "sources.csv")

    args.data_root = args.data_root or os.path.join(ROOT, "media")
    args.out = args.out or os.path.join(PROJ, "results", "sources.csv")

    if not os.path.isdir(args.data_root):
        raise SystemExit(f"not a directory: {args.data_root}")
    if os.path.exists(args.out) and has_rows(args.out) and not args.force:
        raise SystemExit(
            f"{args.out} already exists.\n"
            "  Replacing THIS project's inventory:   add --force  "
            "(episodes.json and annotations are not touched)\n"
            "  A new dataset alongside the old one:  add --project NAME  "
            "— every project has its own sources.csv,\n"
            "  or create the project on the landing page "
            "(http://localhost:8000/) with the media-folder field.")

    rels = walk(args.data_root)
    stems = {}                       # dir/stem -> {ext: rel}
    for rel in rels:
        d, base = os.path.split(rel)
        stem, ext = os.path.splitext(base)
        stems.setdefault(os.path.join(d, stem), {})[ext.lower()] = rel

    have_ffprobe = bool(which("ffprobe"))
    rows, seen = [], {}

    def sid_for(rel):
        stem = os.path.splitext(os.path.basename(rel))[0]
        sid = os.path.splitext(rel)[0].replace("/", "__") if args.id == "relpath" else stem
        if sid in seen:
            seen[sid] += 1
            sid = f"{sid}__{seen[sid]}"
            print(f"  ! duplicate stem, renamed to {sid} — consider --id relpath",
                  file=sys.stderr)
        else:
            seen[sid] = 1
        return sid

    claimed = set()
    # videos first: they claim their stem's sidecars
    for key, exts in sorted(stems.items()):
        vid = next((exts[e] for e in VIDEO_EXT if e in exts), None)
        if not vid:
            continue
        audio = next((exts[e] for e in AUDIO_EXT if e in exts), "")
        txt = next((exts[e] for e in TRANSCRIPT_EXT if e in exts), "")
        claimed.update(x for x in (vid, audio, txt) if x)
        rows.append({"source_id": sid_for(vid), "type": "video", "path": vid,
                     "duration": probe_duration(os.path.join(args.data_root, vid))
                     if have_ffprobe else None,
                     "start_utc": "", "clock": "", "device": "",
                     "audio_rel": audio, "transcript_rel": txt, "notes": ""})
    # everything unclaimed becomes its own source
    for rel in rels:
        if rel in claimed:
            continue
        ext = os.path.splitext(rel)[1].lower()
        base = os.path.basename(rel).lower()
        if ext in AUDIO_EXT:
            typ = "audio"
        elif ext in (".srt", ".vtt"):
            typ = "transcript"
        elif ext == ".csv":
            typ = "event_log" if "event" in base else "transcript"
        elif ext == ".txt":
            typ = "transcript"
        elif ext in (".json", ".jsonl"):
            typ = "event_log"
        else:
            continue                     # not a source kind we inventory
        rows.append({"source_id": sid_for(rel), "type": typ, "path": rel,
                     "duration": probe_duration(os.path.join(args.data_root, rel))
                     if (have_ffprobe and typ == "audio") else None,
                     "start_utc": "", "clock": "", "device": "",
                     "audio_rel": "", "transcript_rel": "", "notes": ""})

    if args.meta:
        with open(args.meta, newline="") as f:
            meta = {m[args.meta_key]: m for m in csv.DictReader(f)}
        hit = 0
        for r in rows:
            m = meta.get(r["source_id"])
            if m:
                hit += 1
                for c, val in m.items():
                    if c != args.meta_key:
                        r[c] = val
        print(f"  metadata matched {hit}/{len(rows)} sources")

    if not rows:
        raise SystemExit(f"no usable sources under {args.data_root}")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    dataset.write_sources(args.out, rows)
    kinds = {}
    for r in rows:
        kinds[r["type"]] = kinds.get(r["type"], 0) + 1
    print(f"wrote {len(rows)} sources -> {args.out}  "
          + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())))
    if repoint:
        cfg_path, cfg, root = repoint
        cfg["video_root"] = root
        with open(cfg_path, "w") as f:
            json.dump(cfg, f, indent=1)
        print(f"  project media folder (video_root) set to {root}")
    if created:
        print(f"project '{created}' created — open http://localhost:8000/ and "
              f"pick it there (or via the project menu in the coder's top-left)")


if __name__ == "__main__":
    main()
