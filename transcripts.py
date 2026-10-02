#!/usr/bin/env python3
"""Transcript parsers: CSV / SRT / WebVTT / plain text -> one utterance model.

Shared by serve.py (GET /api/transcript/<item_id>) and
scripts/export_coding.py (the utterances export), so there is exactly one
parser implementation. Stdlib only.

The unified model:

    {"format": "csv" | "srt" | "vtt" | "plain",
     "timed": bool,                       # False for plain text
     "speakers": ["P1", "robot", ...],    # order of first appearance
     "utterances": [{"i": 0, "t0": 1.2, "t1": 3.4, "speaker": "P1",
                     "text": "hello"}]}   # t0/t1 None when untimed

Formats:
  .csv        header start,end,speaker,text (case-insensitive; `speaker` may be
              absent). Times in seconds. Malformed rows are skipped.
  .srt        standard SubRip. "HH:MM:SS,mmm --> HH:MM:SS,mmm" cues. A leading
              "Name:" on a cue's text is treated as the speaker (the common
              diarization convention); otherwise speaker is "".
  .vtt        WebVTT. Cue ids and settings are ignored; <v Speaker> voice tags
              set the speaker and are stripped from the text.
  anything    else: plain text, one utterance per non-blank line, untimed.
"""
import csv
import io
import os
import re

_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_ARROW = re.compile(r"^\s*(\S+)\s+-->\s+(\S+)")
_VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>", re.I)
_TAGS = re.compile(r"</?[^>]+>")
_SPEAKER_PREFIX = re.compile(r"^([A-Za-z0-9 _.\-]{1,24}):\s+(.*)$", re.S)


def _ts_to_seconds(s):
    """'HH:MM:SS,mmm' / 'MM:SS.mmm' -> seconds, or None if unparseable."""
    m = _TS.match(s.strip())
    if not m:
        return None
    h, mnt, sec, frac = m.groups()
    ms = float("0." + frac)
    return (int(h or 0)) * 3600 + int(mnt) * 60 + int(sec) + ms


def _read(path):
    # utf-8-sig eats a BOM if present; errors are replaced rather than fatal
    # because a transcript with one bad byte should still open.
    with io.open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def parse_csv(text):
    out = []
    rd = csv.DictReader(io.StringIO(text))
    cols = {(c or "").strip().lower(): c for c in (rd.fieldnames or [])}
    if "start" not in cols or "end" not in cols or "text" not in cols:
        return []                       # not our CSV shape
    for r in rd:
        try:
            t0, t1 = float(r[cols["start"]]), float(r[cols["end"]])
        except (TypeError, ValueError, KeyError):
            continue                    # malformed row: skip, keep the rest
        txt = (r.get(cols["text"]) or "").strip()
        if not txt or t1 < t0:
            continue
        spk = (r.get(cols.get("speaker", ""), "") or "").strip() if "speaker" in cols else ""
        out.append({"t0": round(t0, 3), "t1": round(t1, 3), "speaker": spk, "text": txt})
    out.sort(key=lambda u: u["t0"])
    return out


def _parse_cues(lines, vtt):
    """Shared SRT/VTT cue walker: yields (t0, t1, [text lines])."""
    i, n = 0, len(lines)
    while i < n:
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        m = _ARROW.match(lines[i])
        if not m and i + 1 < n:
            # an index line (SRT) or cue id (VTT) precedes the arrow line
            m = _ARROW.match(lines[i + 1])
            if m:
                i += 1
        if not m:
            i += 1
            continue
        t0, t1 = _ts_to_seconds(m.group(1)), _ts_to_seconds(m.group(2))
        i += 1
        text = []
        while i < n and lines[i].strip():
            text.append(lines[i].strip())
            i += 1
        if t0 is not None and t1 is not None and text:
            yield t0, t1, text


def parse_srt(text):
    out = []
    for t0, t1, tl in _parse_cues(text.splitlines(), vtt=False):
        joined = " ".join(tl)
        spk = ""
        m = _SPEAKER_PREFIX.match(joined)
        if m:
            spk, joined = m.group(1).strip(), m.group(2).strip()
        joined = _TAGS.sub("", joined).strip()
        if joined:
            out.append({"t0": round(t0, 3), "t1": round(t1, 3), "speaker": spk, "text": joined})
    return out


def parse_vtt(text):
    lines = text.splitlines()
    if lines and lines[0].strip().upper().startswith("WEBVTT"):
        lines = lines[1:]
    # drop NOTE/STYLE blocks wholesale
    cleaned, skip = [], False
    for ln in lines:
        s = ln.strip()
        if s.startswith(("NOTE", "STYLE", "REGION")):
            skip = True
        elif not s:
            skip = False
        if not skip:
            cleaned.append(ln)
    out = []
    for t0, t1, tl in _parse_cues(cleaned, vtt=True):
        joined = " ".join(tl)
        spk = ""
        mv = _VOICE.search(joined)
        if mv:
            spk = mv.group(1).strip()
        joined = _TAGS.sub("", joined).strip()
        if not spk:
            m = _SPEAKER_PREFIX.match(joined)
            if m:
                spk, joined = m.group(1).strip(), m.group(2).strip()
        if joined:
            out.append({"t0": round(t0, 3), "t1": round(t1, 3), "speaker": spk, "text": joined})
    return out


def parse_plain(text):
    return [{"t0": None, "t1": None, "speaker": "", "text": ln.strip()}
            for ln in text.splitlines() if ln.strip()]


def speakers_of(utts):
    seen, out = set(), []
    for u in utts:
        s = (u.get("speaker") or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def parse_transcript(path):
    """Parse `path` by extension into the unified model dict."""
    ext = os.path.splitext(path)[1].lower()
    text = _read(path)
    if ext == ".csv":
        utts, fmt = parse_csv(text), "csv"
    elif ext == ".srt":
        utts, fmt = parse_srt(text), "srt"
    elif ext == ".vtt":
        utts, fmt = parse_vtt(text), "vtt"
    else:
        utts, fmt = parse_plain(text), "plain"
    timed = bool(utts) and utts[0]["t0"] is not None
    for i, u in enumerate(utts):
        u["i"] = i
    return {"format": fmt, "timed": timed,
            "speakers": speakers_of(utts), "utterances": utts}
