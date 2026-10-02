#!/usr/bin/env python3
"""The v2 (episode-first) data model: loaders, validation, and the one
v1 -> v2 conversion. Stdlib only.

Shared by serve.py, scripts/migrate_v1.py and the tests, so there is exactly
one implementation of every schema rule.

Core model: every episode has its own timeline; a source mapping
{source_id, offset, sync:{drift}} means
    source_local_time = episode_time * (1 + drift) + offset
(drift defaults to 0). Annotations live in episode time.

Files (all under results/):
  sources.csv        one row per raw file (hand-editable)
  episodes.json      episodes + their source mappings (tool-owned)
  annotations.json   v2: keyed by episode_id, times episode-relative
  codebook.json      v2: groups may have scope "time"|"episode";
                     labels may have children (subcodes, up to two levels)

When sources.csv / episodes.json are absent but a v1 queue.csv exists, the
server synthesizes them in memory via v1_to_v2(), so a v1 project opens in
the v2 tool with no migration step; the first save materializes v2 files
(after archiving the v1 originals to results/v1/).
"""
import csv
import hashlib
import io
import json
import os

SOURCE_COLUMNS = ["source_id", "type", "path", "duration", "start_utc", "clock",
                  "device", "audio_rel", "transcript_rel", "notes"]
SOURCE_FLOATS = ("duration",)
VIDEO_ROLES_MAX = 4          # at most this many video mappings per episode


# ---------------------------------------------------------------- time mapping
# THE core convention, mirrored by epToSrc / srcToEp in
# static/episode_logic.js (paired fixture tables in test_dataset.py and
# test_coder_logic.js -- change all four places together):
#     source_local_time = episode_time * (1 + sync.drift) + offset
# drift defaults to 0, where the mapping is exactly src = ep + offset.
def _drift(mapping):
    return ((mapping or {}).get("sync") or {}).get("drift") or 0


def ep_to_src(t, mapping):
    return t * (1 + _drift(mapping)) + ((mapping or {}).get("offset") or 0)


def src_to_ep(t, mapping):
    return (t - ((mapping or {}).get("offset") or 0)) / (1 + _drift(mapping))


# ---------------------------------------------------------------- loading
def load_sources(path, extra_floats=()):
    """sources.csv -> list of dicts, floats coerced, passthrough kept."""
    rows = []
    if not os.path.exists(path):
        return rows
    with io.open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            for c in tuple(SOURCE_FLOATS) + tuple(extra_floats):
                if c in r:
                    r[c] = float(r[c]) if r.get(c) not in (None, "") else None
            rows.append(r)
    return rows


def write_sources(path, rows):
    """Atomic sources.csv write preserving known-column order + passthrough."""
    extras = []
    for r in rows:
        for c in r:
            if c not in SOURCE_COLUMNS and c not in extras:
                extras.append(c)
    cols = SOURCE_COLUMNS + extras
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r.get(c, "")) for c in cols})
    os.replace(tmp, path)


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path) as f:
            return json.load(f)
    except (ValueError, OSError):
        return default


# ---------------------------------------------------------------- codebook v2
def codebook_hash(codebook):
    """Stable 8-hex fingerprint of the codebook, for provenance stamping."""
    canon = json.dumps(codebook, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:8]


def validate_hierarchy(codebook):
    """None when the codebook is well-formed, else a human-readable reason.
    Mirrors validateHierarchy() in static/coder_logic.js -- keep in step."""
    if not isinstance(codebook, dict) or not isinstance(codebook.get("groups"), list):
        return "codebook must be an object with a groups list"
    for g in codebook["groups"]:
        scope = g.get("scope", "time")
        if scope not in ("time", "episode"):
            return f"group '{g.get('name')}': scope must be 'time' or 'episode'"
        for l in g.get("labels") or []:
            if scope == "episode" and l.get("kind") == "point":
                return (f"group '{g.get('name')}': episode-scope groups cannot "
                        f"hold point labels")
            kids = l.get("children")
            if kids is None:
                continue
            if scope == "episode":
                return f"label '{l.get('name')}': episode-scope labels cannot have subcodes"
            err = _validate_subcode_list(kids, f"label '{l.get('name')}'")
            if err:
                return err
            # Both levels are live at once inside the parent span, so a
            # second-level key that repeats a first-level key of the same
            # label could never fire.
            level1 = {(c.get("key") or "").lower() for c in kids} - {""}
            for c in kids:
                grand = c.get("children")
                if grand is None:
                    continue
                for gc in grand:
                    if gc.get("children"):
                        return (f"subcode '{gc.get('name')}': subcodes cannot "
                                f"nest further than two levels")
                err = _validate_subcode_list(grand, f"subcode '{c.get('name')}'")
                if err:
                    return err
                for gc in grand:
                    k = (gc.get("key") or "").lower()
                    if k and k in level1:
                        return (f"subcode '{c.get('name')}': key '{k}' is already "
                                f"a first-level subcode key of '{l.get('name')}'")
    return None


def _validate_subcode_list(kids, owner):
    """One sibling list of subcodes: names required and unique, keys unique.
    Mirrors validateSubcodeList() in static/coder_logic.js."""
    seen_k, seen_n = set(), set()
    for c in kids:
        k = (c.get("key") or "").lower()
        n = c.get("name") or ""
        if not n:
            return f"{owner}: a subcode needs a name"
        if k:
            if k in seen_k:
                return f"{owner}: duplicate subcode key '{k}'"
            seen_k.add(k)
        if n in seen_n:
            return f"{owner}: duplicate subcode name '{n}'"
        seen_n.add(n)
    return None


# ---------------------------------------------------------------- episodes doc
def validate_episodes(doc, sources):
    """None or a reason. Checks: unique ids, one primary per episode, at most
    VIDEO_ROLES_MAX video mappings, mappings reference known sources."""
    if not isinstance(doc, dict) or not isinstance(doc.get("episodes"), list):
        return "episodes document must hold an episodes list"
    by_id = {s["source_id"]: s for s in sources}
    seen = set()
    for ep in doc["episodes"]:
        eid = ep.get("episode_id")
        if not eid:
            return "an episode is missing episode_id"
        if eid in seen:
            return f"duplicate episode_id '{eid}'"
        seen.add(eid)
        if ep.get("deleted"):
            continue
        prim = [m for m in ep.get("sources") or [] if m.get("role") == "primary"]
        if len(prim) != 1:
            return f"episode '{eid}': needs exactly one primary source (has {len(prim)})"
        n_vid = 0
        for m in ep.get("sources") or []:
            sid = m.get("source_id")
            if sid not in by_id:
                return f"episode '{eid}': unknown source '{sid}'"
            if (by_id[sid].get("type") or "video") == "video":
                n_vid += 1
        if n_vid > VIDEO_ROLES_MAX:
            return f"episode '{eid}': more than {VIDEO_ROLES_MAX} video sources"
    return None


def real_episode_ids(doc):
    return {ep["episode_id"] for ep in (doc.get("episodes") or [])
            if not ep.get("deleted")}


# ---------------------------------------------------------------- emptiness v2
def is_empty_record_v2(r):
    """A v2 annotation record holding no coder work. Mirrors isEmptyRecord()
    in static/coder_ui.js -- the two must agree (paired fixture tables in
    tests/test_server_logic.py and tests/test_coder_logic.js).
    Provenance fields are ignored: stamps alone are not work."""
    if not isinstance(r, dict) or r.get("status") != "new" or r.get("flagged") or r.get("note"):
        return False
    if r.get("active_actor"):
        return False
    for a in r.get("actors") or []:
        if a.get("source") != "transcript" or a.get("interest"):
            return False
    if (r.get("spans") or r.get("events") or r.get("windows")):
        return False
    be = r.get("bounds_edited") or {}
    if be.get("t0") or be.get("t1"):
        return False
    for t in (r.get("tags") or {}).values():
        if t and (t.get("edited") or t.get("value")):
            return False
    for t in (r.get("episode_tags") or {}).values():
        if t and (t.get("edited") or t.get("value")):
            return False
    return True


# ---------------------------------------------------------------- synthesis
def wrap_sources_as_episodes(sources, dataset_name="dataset", record_ids=()):
    """sources.csv without episodes.json: every video source becomes one
    episode covering the whole file — the tool is usable before any episode
    work has happened, and a single-camera study never needs the editor.

    `record_ids` are the ids of existing annotation records. A record keyed
    `<source>__intN` (a multi-interaction id from the v1 migration) gets its
    own full-file episode too, so coded work is never orphaned: without it,
    the server's cross-file guard would rightly refuse every episodes save,
    and the coding would be invisible in the UI."""
    eps = []
    order = 0

    def add(eid, name, s):
        nonlocal order
        order += 1
        eps.append({"episode_id": eid, "name": name,
                    "order": order, "t0": 0, "t1": s.get("duration"),
                    "t1_post": None,
                    "sources": [{"source_id": s["source_id"], "role": "primary",
                                 "offset": 0, "sync": {"method": "assumed"}}],
                    "origin": {"method": "auto_wrap"}, "review": False,
                    "flags": [], "meta": {}})

    for s in sources:
        if (s.get("type") or "video") != "video":
            continue
        sid = s["source_id"]
        add(sid, sid, s)
        for rid in sorted(record_ids):
            if rid.startswith(sid + "__int"):
                add(rid, f"{sid} ({rid[len(sid) + 2:]})", s)
    return {"version": 2, "dataset": {"name": dataset_name, "created": None},
            "episodes": eps}


def episodes_to_queue(episodes_doc, sources):
    """Legacy v1 `queue` rows synthesized from the episode model, for the v1
    client during the transition. One row per non-deleted episode; the
    primary source supplies the media columns."""
    by_id = {s["source_id"]: s for s in sources}
    rows = []
    for ep in episodes_doc.get("episodes") or []:
        if ep.get("deleted"):
            continue
        prim = next((m for m in ep.get("sources") or []
                     if m.get("role") == "primary"), None)
        s = by_id.get((prim or {}).get("source_id")) or {}
        rows.append({
            "item_id": ep["episode_id"],
            "display_name": ep.get("name") or "",
            "source": s.get("device") or "",
            "src_rel": s.get("path") or "",
            "duration": s.get("duration"),
            "audio_rel": s.get("audio_rel") or "",
            "transcript_rel": s.get("transcript_rel") or "",
            "auto_start": ep.get("t0"), "auto_end": ep.get("t1"),
            "start_src": (ep.get("origin") or {}).get("start_src", ""),
            "end_src": (ep.get("origin") or {}).get("end_src", ""),
            "coverage": (ep.get("origin") or {}).get("coverage"),
            "note": "",
        })
    return rows


# ---------------------------------------------------------------- v1 -> v2
def _v1_interactions(item_id, rec, qrow):
    """The interactions to derive episodes from: the record's, or one pseudo-
    interaction from the queue row when the item was never opened."""
    if rec and rec.get("interactions"):
        return rec["interactions"]
    q = qrow or {}
    start = q.get("auto_start")
    end = q.get("auto_end") if q.get("auto_end") is not None else q.get("duration")
    return [{"id": 1, "start": start if start is not None else 0, "end": end,
             "start_src": q.get("start_src") or "", "end_src": q.get("end_src") or "",
             "start_edited": False, "end_edited": False, "end_post": None,
             "tags": {}, "note": "", "spans": [], "events": []}]


def v1_to_v2(queue_rows, ann1, dataset_name="dataset"):
    """(sources_rows, episodes_doc, annotations_v2) from a v1 project.

    Deterministic and lossless: offsets are 0, episode bounds keep former
    video time, span/event/tag values are copied verbatim (no arithmetic),
    so a round-trip comparison is strict equality.
    """
    items = (ann1 or {}).get("items") or {}
    qby = {r["item_id"]: r for r in queue_rows}

    sources, src_seen = [], set()

    def add_source(sid, row):
        if sid in src_seen:
            return
        src_seen.add(sid)
        sources.append(row)

    for q in queue_rows:
        row = {"source_id": q["item_id"], "type": "video", "path": q.get("src_rel", ""),
               "duration": q.get("duration"), "start_utc": "", "clock": "",
               "device": q.get("source") or "", "audio_rel": q.get("audio_rel") or "",
               "transcript_rel": q.get("transcript_rel") or "",
               "notes": q.get("note") or ""}
        for k, v in q.items():
            if k not in row and not k.startswith("alt_") and k not in (
                    "item_id", "src_rel", "display_name", "auto_start", "auto_end",
                    "start_src", "end_src", "coverage", "note", "source"):
                row[k] = v
        add_source(q["item_id"], row)
        if q.get("alt_src_rel"):
            add_source(q["item_id"] + "__alt", {
                "source_id": q["item_id"] + "__alt", "type": "video",
                "path": q["alt_src_rel"], "duration": q.get("alt_duration"),
                "start_utc": "", "clock": "", "device": q.get("alt_source") or "",
                "audio_rel": "", "transcript_rel": "", "notes": ""})

    # Items coded but missing from the queue still deserve a source.
    for iid, rec in items.items():
        if iid not in src_seen and rec.get("src_video"):
            add_source(iid, {"source_id": iid, "type": "video",
                             "path": rec["src_video"], "duration": None,
                             "start_utc": "", "clock": "", "device": rec.get("source") or "",
                             "audio_rel": "", "transcript_rel": "", "notes": ""})

    episodes, ann2 = [], {}
    order = 0
    all_ids = [q["item_id"] for q in queue_rows] + [i for i in items if i not in qby]
    for iid in all_ids:
        q, rec = qby.get(iid), items.get(iid)
        inters = _v1_interactions(iid, rec, q)
        multi = len(inters) > 1
        for it in inters:
            order += 1
            eid = f"{iid}__int{it.get('id', 1)}" if multi else iid
            # An accepted alternate recording means the record's src_video IS
            # the alt file: that source becomes primary, the original secondary.
            primary_sid = iid
            secondary = []
            if q and q.get("alt_src_rel"):
                alt_sid = iid + "__alt"
                if rec and rec.get("alt_accepted"):
                    primary_sid, secondary = alt_sid, [iid]
                else:
                    secondary = [alt_sid]
            maps = [{"source_id": primary_sid, "role": "primary", "offset": 0,
                     "sync": {"method": "assumed"}}]
            for sid in secondary:
                maps.append({"source_id": sid, "role": "secondary", "offset": 0,
                             "sync": {"method": "assumed"}})
            name = (q or {}).get("display_name") or iid
            if multi:
                name += f" (int {it.get('id', 1)})"
            episodes.append({
                "episode_id": eid, "name": name, "order": order,
                "t0": it.get("start", 0), "t1": it.get("end"),
                "t1_post": it.get("end_post"),
                "sources": maps,
                "origin": {"method": "migrated_v1", "item_id": iid,
                           "interaction_id": it.get("id", 1),
                           "start_src": it.get("start_src", ""),
                           "end_src": it.get("end_src", ""),
                           "coverage": (q or {}).get("coverage")},
                "review": False, "flags": [],
                "meta": {k: (q or {}).get(k) for k in ("display_name", "condition")
                         if (q or {}).get(k)},
            })
            if rec:
                ann2[eid] = {
                    "status": rec.get("status", "new"),
                    "coder": rec.get("coder", ""),
                    "provenance": {"annotator": rec.get("coder", ""),
                                   "created": rec.get("updated"),
                                   "modified": rec.get("updated"),
                                   "scheme_version": 2, "scheme_hash": ""},
                    "note": it.get("note") or rec.get("note") or "",
                    "flagged": bool(rec.get("flagged")),
                    "actors": rec.get("actors") or [],
                    "active_actor": rec.get("active_actor"),
                    "spans": it.get("spans") or [],
                    "events": it.get("events") or [],
                    "tags": it.get("tags") or {},
                    "episode_tags": {},
                    "windows": [],
                    "bounds_edited": {"t0": bool(it.get("start_edited")),
                                      "t1": bool(it.get("end_edited"))},
                }
    episodes_doc = {"version": 2,
                    "dataset": {"name": dataset_name, "created": None},
                    "episodes": episodes}
    ann_doc = {"version": 2, "episodes": ann2}
    return sources, episodes_doc, ann_doc
