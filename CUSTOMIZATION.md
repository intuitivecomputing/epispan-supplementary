# Customizing the coder for your study

New here? `python3 scripts/tutorial.py` walks you through every feature
below interactively, in a throwaway sandbox (add `?tour=1` to the coder URL
to run the same tour on any project).

On Windows, commands here translate as described in README.md § Windows:
`python3 scripts/x.py` becomes `run_windows.bat scripts\x.py`, and a leading
`NAME=value` becomes its own `set NAME=value` line.

Everything a study needs lives in data files: `results/sources.csv`,
`results/episodes.json` (usually built in the app), `results/codebook.json`,
and `config.json`. `examples/` holds a filled-in reference set.

The fastest setup is the **landing page** (`http://localhost:8000/`): name a
new project and upload one filled-in `examples/project.example.json` —
its `config` and `codebook` halves populate the project in one step (a plain
config.json or a plain codebook upload also works). Each project is a folder
under `projects/`; the name menu in the coder's top-left switches between
them, and the server keeps a stale page from ever saving into the wrong
project.

---

## 1. The codebook

Ships empty; build it with **+ add label** in the app (span and point
labels, subcodes at either level, episode labels) or copy
`examples/codebook.example.json`.

```json
{"groups": [
  {"name": "Group A", "exclusive": true, "labels": [
     {"key": "a", "name": "Main Label A", "kind": "span", "color": "#E45756",
      "children": [{"key": "1", "name": "Sub-Label 1",
                    "children": [{"key": "j", "name": "Sub-Sub-Label 1a"},
                                 {"key": "k", "name": "Sub-Sub-Label 1b"}]},
                   {"key": "2", "name": "Sub-Label 2"},
                   {"key": "3", "name": "Sub-Label 3"}]},
     {"key": "b", "name": "Main Label B", "kind": "span", "color": "#54A24B"}]},
  {"name": "Episode Group A", "scope": "episode", "exclusive": true,
   "labels": [{"name": "Episode Label A"}, {"name": "Episode Label B"}]}]}
```

Every name here is a placeholder — replace them with your own study's
groups and labels; nothing in the tool assumes any particular vocabulary.

- **Groups** are independent timeline tracks; `exclusive: true` (default)
  makes a group's spans partition time. `kind: "point"` stamps instants.
- **Subcodes** (`children`, up to two levels: a subcode may have `children`
  of its own, and no deeper): keys live in a per-parent namespace — active
  only while the parent span is open or under the playhead (the panel shows
  them lighting up), so digits and repeated keys across parents are fine;
  they may not shadow a top-level label or tool key. A second-level key
  becomes live once the span carries its first-level subcode, and must
  differ from the first-level keys of the same label (both are live
  together). Changing or clearing the first level clears the second. A span
  stores them as `sub` and `sub2`. Code them live, or press `↻` next to the
  parent for **second-pass review**: every parent span plays in turn and one
  keypress assigns + advances; a subcode that has a second level keeps the
  span up for that choice. `Enter` next, `Backspace` back, `Space` replays
  the current span, `Esc` (or the bar's *exit review* button) leaves.
- **`scope: "episode"`** groups are **episode labels**: per-episode
  categoricals with no timing (no timeline track). Set one by pressing the
  group's digit — they share the digit-key space after the time groups — or
  by clicking its row under *episode labels* in the side panel; each exports
  as one column.
- **Remapping is safe mid-study** (controls ▸ keys): spans store label
  *names*, never keys. Only ever **add** labels mid-study; the codebook
  fingerprint is stamped on records for provenance.

## 2. Sources: the inventory

```bash
python3 scripts/build_sources.py /path/to/data --project my-study
```

`--project` gives the dataset its own project (created on the spot, with
`video_root` pointing at the folder) — each project has exactly one
`sources.csv`, which is why a second dataset gets a second project rather
than a second csv. The landing page's *media folder* field does the same.
Without `--project`, the scan targets the current `PROJECT_DIR` (default:
this folder) and refuses to overwrite a non-empty inventory unless you
pass `--force`.

One `sources.csv` row per usable file: videos, standalone audio, standalone
transcripts (`.srt`/`.vtt`/loose `.csv`), event logs (`*events*.csv`).
Sidecars sharing a video's filename stem attach to it (`audio_rel`,
`transcript_rel`) — the single-camera case needs zero ceremony. Columns
`start_utc`, `clock`, `device` feed the alignment rules; extra columns pass
through. Hand-editing the CSV is fine. Use coded participant IDs, never
names — sources and episode metadata repeat on every exported row.

Transcript formats: CSV (`start,end,speaker,text`, seconds), SRT (leading
`Name:` = speaker), WebVTT (`<v Speaker>`), plain text (display-only).
Waveforms: `python3 scripts/build_peaks.py` precomputes instantly-drawn
envelopes (any clip length) that also power auto-alignment; without them,
clips ≤ `waveform.client_decode_max_s` decode in the browser.

## 3. Episodes: construction and alignment

Open the **episodes view** (`e`). Five ways to create episodes:

1. **Manual**: `n` at the playhead; drag the ruler grips. Pressing `n`
   repeatedly while auditioning a long recording slices it (chaptering).
2. **From your event log**: `python3 scripts/build_episodes.py --from-log
   <log-source> --media <video-source>` (column names via `--id-col`
   `--start-col` `--end-col`, or preconfigure the `alignment.event_log`
   block). One suggested episode per row.
3. **From timestamps**: `--filename-times` fills `start_utc` from a filename
   regex; `--suggest-overlaps` turns same-clock overlapping recordings into
   suggested multi-source episodes.
4. **From silence**: `--suggest-quiet <video-source>` splits a long recording
   wherever the audio goes quiet (thresholds under `alignment.quiet`), using
   the precomputed waveform — one suggested episode per stretch of activity.
5. **Migration**: every v1 item/interaction became an episode automatically.

Suggestions are marked `? suggested`: accept (`a`) or reject (`x`, kept as a
tombstone with your reason). Nothing machine-made overwrites human work.

**Attaching more sources**: *+ attach source*, then align it —
- *Auto-align*: cross-correlates the two waveforms; shows lag + confidence;
  low-confidence results are flagged and never auto-applied.
- *Bookmark* (`m`): mark one instant on an aligned source, find the same
  instant in the new source (it plays in its own local time), `m` again.
  Verify by flipping sources with `` ` ``; `←/→` nudge a selected lane.
- *Clock drift*: recordings whose clocks tick at slightly different rates
  (consumer cameras drift tens of ms per minute) stay synced via a per-lane
  drift term: `src = ep × (1 + drift) + offset`. Right-click a bookmarked
  lane → *Add drift anchor* and place a second bookmark pair far from the
  first — the line through both gives offset and drift together (implausible
  fits over 5% are refused as mis-marked anchors). Or enter a measured value
  with *Set clock drift…* (ms per minute). The lane pill shows it.
- Lanes show each source's coverage on the episode timeline, hatch coverage
  gaps, and carry the sync method + confidence pill. `★` marks the primary
  (timeline axis + default playback); right-click to change roles.
- **Side-by-side while aligning**: `~` (or the *grid* button) shows up to
  four aligned videos at once, time-locked, right in the editor — flip with
  `` ` `` or watch them together to judge a sync by eye. The same grid works
  in the coder view while coding.

**Flags** (`missing_video`, `split_recording`, `partial_coverage`,
`timestamp_uncertain`, `manually_corrected`) are chips on the episode;
coverage-derived ones appear automatically as dashed "auto" chips. The
episode list filter (`exceptions / flagged / unaligned`) is the review queue.

Deleting a coded episode tombstones it (`"deleted": true` in episodes.json)
so its annotations are never orphaned; the server refuses saves that would.

## 4. `config.json` reference

| key | default | effect |
|---|---|---|
| `project`, `title` | — | localStorage namespace; tab title |
| `meta_columns` | `[]` | episode/source metadata shown as header pills |
| `float_columns` | `[]` | extra numeric sources.csv columns |
| `coverage_warn` | `0.9` | exception threshold |
| `reaction_offset_ms` | `0` | subtracted from keypress stamps |
| `keys` | `{}` | tool-key overrides (`{"m": "done", "d": ""}`) |
| `waveform` | `{pps:50, client_decode_max_s:480}` | peaks resolution / decode cap |
| `transcript` | `{autoscroll, show_speakers, font_px}` | pane defaults |
| `audio` | `{source:"video"}` | `"linked"` plays the sidecar audio file |
| `alignment.filename_time` | — | `{pattern, format}` regex → `start_utc` |
| `alignment.event_log` | — | `{source_id, media, id, start, end, time_base}` |
| `alignment.overlap_min_s` | `5` | overlap-rule threshold |
| `alignment.max_lag_s` / `confidence_min` | `600` / `2.0` | correlation search window / gate |
| `alignment.quiet` | `{min_quiet_s:2, min_active_s:1, threshold:0.1}` | silence-split rule |
| `ai` | `{transcribe_model:"whisper-1", chat_model, vision_model}` | §9 model choices |
| `export.dominant_ties` | `"null"` | `"first"` breaks ties instead of leaving empty |

Coder preferences (keys/playback/audio/text tabs + identity) persist
separately in `results/ui_settings.json`. Tool actions for `keys`:
`setstart setend setpost reset undo skip done flag gostart goend addwindow
addlabel view prev next`. Fixed: space, arrows, `, . < >`, digits (verdicts +
episode labels), `Tab`/`0` (actors), `` ` ``/`~` (sources/grid), `m n a x`
(episodes view), review-mode keys.

## 5. Several studies, one copy

```bash
PROJECT_DIR=/path/to/studyA VIDEO_ROOT=/data/studyA python3 serve.py 8001
```

`PROJECT_DIR` holds `config.json` + `results/`; media can live anywhere.
Every `scripts/` tool honors the same two variables, so builds, exports,
IRR and the AI assists all target the project you point them at.

## 6. Exports

The **export** button in the app, or `python3 scripts/export_coding.py`.
Options: `--project NAME` exports `projects/NAME` (without it the script
exports `PROJECT_DIR`, else the default project in this folder — not
whatever is open in the browser); `--out FOLDER` writes the CSVs anywhere
(default: the project's `results/`); `--annotations FILE` picks a coder's
channel; `--video-root FOLDER` overrides where transcripts are read from
(default: the project's configured media folder).
`episode_summary.csv` is the analysis entry point:
one row per episode × window (`full` + named windows), with per-label
`t_`/`f_`/`p_` (seconds / fraction-of-window / presence), `t_<g>_<l>_<sub>`
per used subcode and `t_<g>_<l>_<sub>_<sub2>` per used second level (the
first-level column includes its second-level time), `t_<g>__<actor>` per
attributed actor, `<g>_dominant`
(tie policy printed with every run), `<g>_switches`, verdict trio, episode
labels, `flags`, `origin_method`, `annotator`, `sync_min_confidence`, and
the codebook fingerprint. Span rows carry `sub`/`sub2` and `src_id`/`t0_src`,
and event rows `src_id`/`t_src`, so any coded moment can be found in the raw
footage.

## 7. Multiple coders and inter-rater reliability

Each coder gets an **annotator channel**: their own annotations file (and UI
settings), while episodes, sources and codebook stay shared.

```bash
python3 serve.py 8000                      # first coder -> annotations.json
ANNOTATOR=blue python3 serve.py 8001       # second     -> annotations__blue.json
```

Channels are blind — neither coder sees the other's work — and each gets its
own localStorage fallback, so two coders can share one browser. The identity
prompt pre-fills with the channel name. (Channels need a v2 project; the
server says so otherwise.)

Compare any two files afterwards:

```bash
python3 scripts/irr_report.py results/annotations.json results/annotations__blue.json
```

`results/irr/irr_summary.csv` holds, per coding dimension: observed
agreement, positive agreement (both-uncoded time excluded), and **Cohen's
kappa** — seconds-weighted for time groups over each episode's full window,
count-based for episode labels and verdicts. `irr_disagreements.csv` is the
**adjudication worklist**: every stretch where the coders' labels differ
(episode-relative, seekable in the coder). Export a single coder's view with
`export_coding.py --annotations results/annotations__blue.json`.

## 8. Entity review (plug-in contract)

The generalized form of "candidates produced automatically, reviewed
manually" (face clustering, speaker matching, repeat-visitor detection —
the tool is agnostic to the method). Everything lives in
`results/entities.json`:

```json
{"version": 1,
 "entities":   [{"entity_id": "epA:a1", "kind": "person", "name": "P01",
                 "episode_id": "epA", "meta": {}}],
 "candidates": [{"id": "…", "a": "epA:a1", "b": "epB:a2", "score": 0.9,
                 "method": "your-plugin", "status": "pending"}]}
```

Any external tool that writes this shape participates; `score` and `method`
are provenance, not logic. Pending candidates appear in the episodes view
(sources panel): ✓ merges (`merged_into` on the losing entity — nothing is
deleted, every decision stamps who/when), ✗ keeps a rejected tombstone.
`scripts/suggest_entities.py` is the built-in reference plug-in: it proposes
merging actors whose names match across episodes, and is idempotent.

## 9. AI assistance (optional, needs an API key)

Three adjunct scripts use an LLM/STT/VLM API. **The tool itself never needs
them** — they activate only when `OPENAI_API_KEY` is set, call the API with
the Python stdlib (still nothing to install), and write into files you
already review. Any OpenAI-compatible endpoint works: set
`OPENAI_BASE_URL=http://localhost:11434/v1` (Ollama, LM Studio, …) and **no
participant data leaves your machine**. With a cloud endpoint, each script
prints what it is about to transmit (audio / transcript text / video
frames) before doing so — check your IRB and consent terms first.

```bash
export OPENAI_API_KEY=sk-…                       # enables all three

python3 scripts/transcribe_api.py                # speech-to-text: writes
#  <media stem>.csv sidecars (start,end,speaker,text) + links them in
#  sources.csv. Speaker column left blank (no diarization) — name speakers
#  as actors in the coder. Files >25MB are shrunk via ffmpeg.

python3 scripts/llm_annotate.py [--definitions defs.csv]
#  applies your codebook to episode transcripts. Add label definitions in
#  the codebook ("desc" on a label) or a CSV (group,label,description).

python3 scripts/vlm_labels.py [--frames 6]       # episode-level labels from
#  sampled video frames (needs ffmpeg + episode-scope groups).
```

**The machine is just another annotator.** Its output lands in blind
channels (`annotations__llm.json`, `annotations__vlm.json`), never in your
coding, with provenance `llm:<model>` and a `why` rationale on every span.
Unknown labels are dropped and reported; bounds are clamped; re-runs skip
episodes already done (`--force` redoes). Review it with the §7 tools:

```bash
python3 scripts/irr_report.py results/annotations.json results/annotations__llm.json
ANNOTATOR=llm python3 serve.py 8001     # open the machine's coding in the app
```

Models: `--model`, or config.json
`"ai": {"transcribe_model", "chat_model", "vision_model"}`.

---

## 10. If you edit the code: invariants and sharp edges

```bash
python3 scripts/run_tests.py
```

- **One time convention**: `source_local = episode_time × (1 + drift) +
  offset` (drift defaults to 0), crossed only through `epToSrc`/`srcToEp`
  (episode_logic.js) and `ep_to_src`/`src_to_ep` (dataset.py) — sign and
  drift fixtures pinned by paired tables in both suites. A single source at
  offset 0 must stay bit-identical to v1 behavior.
- **The JS suite extracts functions by name** from `coder.html` +
  `static/*.js`; keep new decision logic as uniquely-named top-level pure
  functions, no DOM, no template literals containing `}`.
- **Mirrors that must move in lockstep** (paired fixture tables in
  `tests/test_coder_logic.js` and `tests/test_server_logic.py` /
  `test_measures.py`): `isEmptyRecord` ↔ `dataset.is_empty_record_v2`;
  `validateHierarchy` ↔ `dataset.validate_hierarchy` (fixtures in
  `test_dataset.py`); `windowClip/dominantLabel/switchCount` ↔ `measures.py`.
- **Subcode invariants**: `sub2` only ever exists beside the `sub` it belongs
  to — every write goes through `setSub` (coder_logic.js), and every path
  that closes an open span goes through `spanFromOpen`, so neither level can
  be dropped or orphaned.
- **Two-document safety**: annotations and episodes save whole-document,
  debounced, separately. The server refuses annotation saves that shrink the
  coded count past tolerance, refuses episode saves that orphan coded
  records, refuses source saves that drop referenced ids — and backs up each
  family. The client only flushes on unload when something changed
  (`S.dirty`) and never before boot completes: that pair of guards is what
  prevents a stale or half-loaded page from overwriting real work.
- **localStorage fallback**: the richer copy wins at boot; v2 uses its own
  cache key.
- **Per-frame work**: everything the rAF loop touches is a cached ref or a
  class toggle; the transcript pane and waveform draw once per item;
  renderTimeline runs on edits, never on playback.
- **Side-by-side sync is best-effort**: slaves chase the focused clock
  (tight snap when paused, loose while playing to avoid seek-thrash) and are
  muted. Linear clock drift is corrected per lane via `sync.drift` (§3);
  non-linear drift (temperature wander, dropped frames) is out of scope —
  re-bookmark per episode instead.
