#!/usr/bin/env python3
"""OPTIONAL: transcribe study audio through a speech-to-text API, writing
ordinary transcript sidecars the tool links automatically. Stdlib only.

    OPENAI_API_KEY=sk-…  python3 scripts/transcribe_api.py            # all untranscribed
    OPENAI_API_KEY=sk-…  python3 scripts/transcribe_api.py cam-a cam-b

For each video/audio source with no transcript yet, this sends its audio to
the transcription endpoint (default model whisper-1, which returns segment
timestamps) and writes `<media stem>.csv` (start,end,speaker,text) next to
the media file, then records it in sources.csv (transcript_rel). The
speaker column is left blank: diarization is out of scope -- name speakers
in the coder (actors) or in the CSV by hand.

Files over the API's 25 MB cap are re-encoded to 16 kHz mono when ffmpeg is
available, else skipped with a message. Existing transcripts are never
overwritten (--force re-does named sources).

PRIVACY: with a cloud endpoint this uploads participant AUDIO. Set
OPENAI_BASE_URL to a local OpenAI-compatible server to keep data on this
machine. Model via --model or config.json "ai": {"transcribe_model": …}.
"""
import argparse
import csv
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.abspath(os.environ.get("PROJECT_DIR") or ROOT)
OUT = os.path.join(PROJ, "results")
sys.path.insert(0, ROOT)

import dataset                                           # noqa: E402
import api_common as api                                 # noqa: E402

MAX_BYTES = 25 * 1024 * 1024
AUDIO_CTYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
                ".mp4": "audio/mp4", ".webm": "audio/webm", ".ogg": "audio/ogg",
                ".flac": "audio/flac", ".mov": "video/quicktime",
                ".mkv": "video/x-matroska", ".m4v": "video/mp4",
                ".avi": "video/x-msvideo"}


def which_ffmpeg():
    from shutil import which
    return which("ffmpeg")


def shrink(path):
    """Re-encode to 16 kHz mono m4a under the size cap. Returns bytes."""
    ff = which_ffmpeg()
    if not ff:
        return None
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as t:
        tmp = t.name
    try:
        r = subprocess.run([ff, "-y", "-i", path, "-vn", "-ac", "1",
                            "-ar", "16000", "-b:a", "48k", tmp],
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
    ap.add_argument("sources", nargs="*", help="source ids (default: every "
                    "video/audio source with no transcript)")
    ap.add_argument("--model")
    ap.add_argument("--language", help="ISO code hint, e.g. en")
    ap.add_argument("--force", action="store_true",
                    help="re-transcribe named sources over an existing sidecar")
    ap.add_argument("--video-root", default=os.environ.get("VIDEO_ROOT")
                    or os.path.join(ROOT, "media"))
    args = ap.parse_args()

    cfg = dataset.load_json(os.path.join(PROJ, "config.json"), {})
    model = args.model or (cfg.get("ai") or {}).get("transcribe_model") or "whisper-1"
    src_path = os.path.join(OUT, "sources.csv")
    sources = dataset.load_sources(src_path)
    if not sources:
        raise SystemExit("no results/sources.csv - run scripts/build_sources.py first")

    todo = []
    for s in sources:
        if (s.get("type") or "video") not in ("video", "audio"):
            continue
        if args.sources and s["source_id"] not in args.sources:
            continue
        if s.get("transcript_rel") and not (args.force and args.sources):
            if args.sources:
                print(f"  = {s['source_id']}: transcript exists (--force to redo)")
            continue
        todo.append(s)
    for sid in args.sources:
        if not any(s["source_id"] == sid for s in sources):
            raise SystemExit(f"unknown source '{sid}'")
    if not todo:
        print("nothing to transcribe - every eligible source has a transcript")
        return

    api.api_key()                                # fail early, before any work
    api.privacy_banner(f"audio from {len(todo)} source(s) [model {model}]")

    changed = False
    for s in todo:
        media = os.path.join(args.video_root, s.get("audio_rel") or s["path"])
        if not os.path.exists(media):
            print(f"  ! {s['source_id']}: file missing: {media}", file=sys.stderr)
            continue
        rel_csv = os.path.splitext(s["path"])[0] + ".csv"
        out_csv = os.path.join(args.video_root, rel_csv)
        if os.path.exists(out_csv) and not args.force:
            print(f"  ! {s['source_id']}: {rel_csv} already exists - not touching it")
            continue
        data = None
        if os.path.getsize(media) <= MAX_BYTES:
            with open(media, "rb") as f:
                data = f.read()
            name, ctype = os.path.basename(media), AUDIO_CTYPES.get(
                os.path.splitext(media)[1].lower(), "application/octet-stream")
        else:
            print(f"  {s['source_id']}: over 25 MB, extracting audio…")
            data = shrink(media)
            name, ctype = "audio.m4a", "audio/mp4"
            if data is None or len(data) > MAX_BYTES:
                print(f"  ! {s['source_id']}: cannot get under the 25 MB cap "
                      f"(ffmpeg {'failed' if data else 'not found'}) - skipped",
                      file=sys.stderr)
                continue
        fields = {"model": model, "response_format": "verbose_json"}
        if args.language:
            fields["language"] = args.language
        print(f"  {s['source_id']}: transcribing ({len(data) // 1024} KB)…")
        resp = api.post_multipart("/audio/transcriptions", fields, name, data, ctype)
        rows = api.parse_segments(resp)
        if not rows:
            print(f"  ! {s['source_id']}: no timed segments returned - skipped",
                  file=sys.stderr)
            continue
        with open(out_csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["start", "end", "speaker", "text"])
            for u in rows:
                w.writerow([u["t0"], u["t1"], "", u["text"]])
        s["transcript_rel"] = rel_csv
        changed = True
        print(f"  + {s['source_id']}: {len(rows)} segments -> {rel_csv}")

    if changed:
        dataset.write_sources(src_path, sources)
        print("sources.csv updated - reload the coder to see the transcripts")


if __name__ == "__main__":
    main()
