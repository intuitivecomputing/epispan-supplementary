# EpiSpan — episode-first multimodal behavior coding for HRI

A local web app for turning **messy multimodal deployment data** — videos,
audio, transcripts, event logs — into **interaction episodes**, and coding
behavior in them on one synced timeline.

The organizing abstraction: *a dataset contains interaction episodes; each
episode references one or more temporally aligned data sources.* One video
can hold many episodes; one episode can span several cameras and files; logs
can define the true boundaries. The unit of analysis is never forced to be
"one file".

- **Nothing to install.** Python 3 (stdlib only) and any modern browser.
  `ffmpeg`/`ffprobe` optional, for offline tooling (durations, waveform
  peaks, the sample data). Node optional, for the tests. The optional AI
  scripts call their API through the stdlib too — a key enables them, but
  nothing ever needs `pip`. Not ROS-based, not ROSBag-centric: any files
  work.
- **No build step.** The UI is one HTML file plus plain JS; the server is one
  Python file.
- **Analysis-ready out.** Annotations become per-episode variables (presence,
  durations, fractions, dominant labels, switch counts) in tidy CSVs.

## System requirements

**Software**

| component | requirement |
|---|---|
| Python | 3.8 or newer, standard library only (no `pip` packages) |
| Browser | any current Chrome, Edge, Firefox or Safari |
| Operating system | macOS, Windows or Linux (the code has nothing OS-specific) |
| ffmpeg / ffprobe | optional (7.x used): waveform peaks for auto-align, sample generation, AI audio prep |
| Node.js | optional (20.x used): runs the JavaScript half of the test suite |

**Tested on**

| operating system | Python | browser |
|---|---|---|
| macOS Sonoma 14.3.1 | 3.8.18 | Google Chrome (Chromium 126) |
| Windows 11 Pro | 3.8.8 | Google Chrome, Firefox |
| Arch Linux | 3.8 | Firefox, Google Chrome |
| Pop!_OS 22.04 (Debian/Ubuntu-based) | 3.8 | Firefox, Google Chrome |

The Windows and Linux runs were done by independent testers, not the authors.

**Hardware**: none beyond an ordinary laptop or desktop. No robot, GPU,
special camera or network connection is needed. (The optional AI scripts
need a model endpoint they can reach, which can be on the same machine.)

Can't read this file comfortably? `START_HERE.txt` has the same first steps
in plain text.

## Installation

There is nothing to install or build, and no third-party package at any
point: unzip (or clone) the folder and start it. The optional AI scripts
additionally need an `OPENAI_API_KEY` (or any OpenAI-compatible endpoint,
including local ones).

No terminal needed to start: each platform has a launcher that finds Python,
starts the server and opens the landing page in your browser. Close its
window to stop.

| platform | start EpiSpan by |
|---|---|
| **macOS** | double-clicking `start_mac.command` |
| **Windows** | double-clicking `start_windows.bat` (see [Windows](#windows)) |
| **Linux** | `./start_linux.sh` in a terminal (or double-click, where the file manager allows running scripts) |

**macOS, first time**: macOS blocks double-clicking anything that was
downloaded. Right-click `start_mac.command` → *Open* → *Open*; on newer macOS,
*System Settings → Privacy & Security → Open Anyway*. Either is needed only
once. If neither is available to you, `bash start_mac.command` in Terminal
does the same thing.

All three run the same command, which also works by hand:

```bash
python3 serve.py --open         # -> http://localhost:8000/  (the landing page)
```

The landing page opens existing projects, creates new ones — give a name,
optionally upload a filled-in `examples/project.example.json` (your config
and codebook in one file) and the coder is populated and ready — and starts
the **guided tutorial** in its own throwaway project. Inside the coder, the
strip along the top has **⌂ home** (back to this page), the project name (a
menu for switching projects), **export**, and **? help** — a glossary of
every term, all the keys, and a button that replays the tutorial (the `?` key
opens it too). Projects live under `projects/`, one folder each.
(`python3 scripts/tutorial.py` still runs the tour standalone.)

## Demo

Start EpiSpan as above and click **start the tutorial** on the landing page:
a 13-step guided tour of the whole pipeline on the bundled sample data, in
its own throwaway project. The steps below are the same pipeline by hand.

The sample dataset is fully **synthetic** (cartoon person + robot, generated
by `scripts/make_sample_clip.py`; no real footage): a 5 s clip with a second
camera whose true offset is +1.5 s, a 12 s recording holding two episodes,
their event log, a 2-speaker transcript, and precomputed waveforms. The
codebook starts blank on purpose — you define your own labels.

**Ten-minute tour** (the whole pipeline):

1. Coder view: press `+`, add a label (say `a` = "Main Label A" in
   "Group A" — names are entirely yours). `space` plays; the transcript row
   highlights; the speaking actor's chip glows; press `a`…`a` to code a
   span. Digits cycle verdicts.
2. Press `e` — the **episodes view**. The inventory shows `sample-long`
   unused. Run `python3 scripts/build_episodes.py` (its event-log rule is
   preconfigured) and reload: `trial_1`/`trial_2` appear marked `? suggested` —
   accept with `a`, reject with `x`.
3. Select an episode, **+ attach source** → `sample-clip-b` (red = unaligned).
   Right-click its lane → *Auto-align*: cross-correlation recovers the 1.5 s
   offset with a confidence score; Apply. Or do it by hand: `m` at a
   recognizable instant, find the same instant in the other camera, `m`
   again. Drag lanes to nudge; ⚑ chips flag exceptions.
4. Back in the coder (`e`): the episode now has source chips — `` ` ``
   switches cameras at the same episode moment, `~` shows up to four side by
   side. Code across sources; spans live on episode time and never move.
5. Click **export** (top right) → `episode_summary.csv` has one row per
   episode × analysis window; the dialog shows the folder it was written to.
   From a terminal: `python3 scripts/export_coding.py` (see [Exports](#exports)
   for `--project` and `--out`).

**Expected output** (fresh checkout, before any coding):
`python3 scripts/run_tests.py` ends with `OK` after 80 Python tests and, when
Node is present, `228 passed, 0 failed` from the JS suite. `python3
scripts/tutorial.py` prints the sandbox path, starts a server on a free port
(8010 upward) and opens the 13-step tour; step 11's bookmark sync recovers
`sample-clip-b`'s true offset as `+1.50s`. `python3 scripts/export_coding.py`
prints `exported 3 episodes / 3 window rows` and the folder it wrote into, and writes `spans.csv` /
`events.csv` (headers only, nothing coded yet) plus `episode_summary.csv`
with one `full`-window row per sample episode; after the tour or your own
coding, the span and per-label columns fill in.

## Windows

Everything works from File Explorer and the built-in Command Prompt; bash,
WSL and Git are not needed.

1. **Python**: install 3.8 or newer from
   <https://www.python.org/downloads/windows/> and keep the *py launcher*
   option ticked. (The `python3` command on a fresh Windows machine is only a
   Microsoft Store shortcut, which is why the commands below don't use it.)
2. **Extract the zip** (right-click → *Extract All*). Running from inside the
   zip preview does not work.
3. **Start**: double-click `start_windows.bat`. A console window opens (that
   is the server; leave it open) and your browser opens
   `http://localhost:8000/`. Click *start the tutorial* there. If Windows
   SmartScreen warns about an unknown publisher, choose *More info* → *Run
   anyway*; both `.bat` files are short and readable in Notepad.
4. **Stop**: close the console window, or press `Ctrl-C` in it.

**Running the scripts.** Wherever this documentation says
`python3 scripts/<name>.py …`, open a Command Prompt in this folder (type
`cmd` in File Explorer's address bar) and use `run_windows.bat`, which picks
the right Python and switches it to UTF-8 so files read the same as on
macOS/Linux:

```bat
run_windows.bat scripts\run_tests.py
run_windows.bat scripts\export_coding.py
run_windows.bat scripts\build_sources.py C:\data\my-study --project my-study
```

**Environment variables.** The `NAME=value command` form used elsewhere in
the docs is bash-only. In Command Prompt, set the variable on its own line
first (it lasts until you close that window):

| in the docs (macOS / Linux) | Command Prompt (Windows) |
|---|---|
| `python3 serve.py 8001` | `start_windows.bat 8001` |
| `python3 scripts/export_coding.py --project my-study --out D:\exports` | `run_windows.bat scripts\export_coding.py --project my-study --out D:\exports` |
| `ANNOTATOR=blue python3 serve.py 8001` | `set ANNOTATOR=blue` then `start_windows.bat 8001` |
| `PROJECT_DIR=projects/my-study python3 scripts/build_peaks.py` | `set PROJECT_DIR=projects\my-study` then `run_windows.bat scripts\build_peaks.py` |
| `export OPENAI_API_KEY=sk-…` | `set OPENAI_API_KEY=sk-…` |

In PowerShell, write `$env:ANNOTATOR = "blue"` instead of `set …`, and start
the files as `.\start_windows.bat` / `.\run_windows.bat`.

**Optional tools.** `ffmpeg` (waveforms for auto-align) and Node.js (the JS
half of the tests) are picked up when they are on `PATH`:
`winget install Gyan.FFmpeg` and `winget install OpenJS.NodeJS.LTS`, then
open a new Command Prompt.

**If the page doesn't open**: read the message in the console window. "Port
8000 is in use" usually means EpiSpan is already running: open
`http://localhost:8000/` yourself, or start a second copy with
`start_windows.bat 8001`.

## Instructions for use

The sections from here to [Exports](#exports) are the reference for using
EpiSpan on your own data; [CUSTOMIZATION.md](CUSTOMIZATION.md) documents every
option, and **? help** inside the app explains each term and key.

### Your own dataset

Easiest: on the landing page, create a **new project** and put your data
folder's full path in the *media folder* field — it is scanned (videos,
audio, transcripts, event logs) into that project's own inventory and you
land in the coder. The same thing from a terminal:

```bash
python3 scripts/build_sources.py /path/to/data --project my-study
```

Each project has its own `results/sources.csv`, so datasets never collide;
rescan after adding files with `--force`. Optional extras run per project:

```bash
PROJECT_DIR=projects/my-study python3 scripts/build_peaks.py            # waveforms + auto-align
PROJECT_DIR=projects/my-study python3 scripts/build_episodes.py --from-log …
```

Transcripts (`.csv` with `start,end,speaker,text`, `.srt`, `.vtt`, `.txt`)
and separate audio link to a video automatically when they share its filename
stem. Everything else — episode construction, alignment, flags — happens in
the episodes view. See [CUSTOMIZATION.md](CUSTOMIZATION.md) for every knob,
and `examples/` for a filled-in reference configuration.

**Coming from v1** (one row per video): just start the server — a v1 project
opens unchanged (each video wraps as one episode) and converts to the episode
model on first save, archiving the originals to `results/v1/`.
`scripts/migrate_v1.py --dry-run` shows the conversion explicitly.

## The model

**Episodes.** `source_local_time = episode_time × (1 + drift) + offset` per
attached source (drift defaults to 0 and corrects clocks that tick at
slightly different rates, from a second bookmark pair); annotations, windows
and exports live in episode time. One source ↔
many episodes and one episode ↔ many sources both follow. Each episode: one
primary source (the timeline axis and default playback), secondaries (other
cameras/audio), per-source sync provenance (`assumed`/`auto`/`bookmark`/
`manual` + confidence), coverage gaps, flags
(`missing_video`, `partial_coverage`, … — some auto-computed), and an
`origin` recording how it came to exist (manual, event log, rule, migration).

**Coding.** Labels live in groups; exclusive groups partition time (pressing
one label closes its sibling at that instant); groups overlap freely. Labels
may carry **subcodes**, up to two levels deep (Main Label A → Sub-Label 1 →
Sub-Sub-Label 1a): their keys are live only inside a parent span during
coding (second-level keys once their subcode is set), and a **second-pass
review mode** (`↻` next to the label) walks every parent span for refinement
— `Esc` or the bar's *exit review* button leaves it.
**Episode labels** (episode-scope groups) describe a whole episode with no
timing: press the group's digit or click its row in the side panel.
**+ add label** creates all of these — span and point labels, subcodes at
either level, and episode labels. **Actors** seed from transcript speakers; `Tab` picks who a span
is about. **Windows** (`I`) mark named analysis intervals; verdict tags stay
majority-span with override, both values kept.

**Provenance.** Every annotation records who and when (one-time "who is
coding?" prompt); episodes record their origin and sync method; exports carry
the codebook fingerprint.

## Several coders, reliability, identity

- **Annotator channels**: `ANNOTATOR=blue python3 serve.py 8001` gives a
  second coder their own blind annotations file against the same shared
  episodes and codebook.
- **Inter-rater reliability**: `python3 scripts/irr_report.py <fileA>
  <fileB>` → observed/positive agreement and Cohen's kappa per coding
  dimension (seconds-weighted for time spans, count-based for episode labels
  and verdicts), plus `irr_disagreements.csv` — an adjudication worklist of
  every stretch where the coders differ.
- **Entity review**: plug-ins (face clustering, speaker matching, or the
  built-in actor-name matcher `scripts/suggest_entities.py`) write candidate
  identities into `results/entities.json`; the episodes view lists them for
  accept/reject, and every decision is stamped and reversible.
- **Auto-segmentation**: `scripts/build_episodes.py --suggest-quiet <source>`
  splits a long recording at silence into suggested episodes, from the
  precomputed waveform alone.
- **AI assistance (optional)**: with an `OPENAI_API_KEY` (or any
  OpenAI-compatible endpoint, including a fully local one), three adjunct
  scripts add speech-to-text transcription (`transcribe_api.py`), LLM
  application of your codebook to transcripts (`llm_annotate.py`), and
  VLM episode labels from sampled frames (`vlm_labels.py`). Machine output
  goes to blind annotator channels — the IRR report and adjudication
  worklist above are its review workflow. Still stdlib-only; the tool
  itself never needs a key.

See [CUSTOMIZATION.md](CUSTOMIZATION.md) §7–9 for the workflows, the
plug-in contract, and the privacy notes on cloud endpoints.

## Architecture

```
serve.py ──────► coder.html + static/*.js ─────► results/*.json + *.csv
  stdlib server    episode_logic.js  time/coverage math (pure)
  Range + JSON     coder_logic.js    coding rules (pure, test-extracted)
                   coder_ui.js       coder view
                   coder_media.js    rAF sync: waveform/transcript/slaves
                   coder_sources.js  source switcher + side-by-side grid
                   coder_episodes.js episodes view (cleaning workspace)
dataset.py / transcripts.py / align.py / measures.py / irr.py   shared pure modules
scripts/           build_sources · build_peaks · build_episodes ·
                   migrate_v1 · export_coding · irr_report ·
                   suggest_entities · make_sample_clip · run_tests ·
                   transcribe_api · llm_annotate · vlm_labels (opt-in AI)
tests/             test_*.py (Python unittests) · test_coder_logic.js (JS)
```

| route | role |
|---|---|
| `GET /coder`, `/static/<js>` | the UI |
| `GET /api/state` | `{sources, episodes, codebook(+hash), annotations, config, settings}` |
| `GET /api/transcript/<source_id>` | parsed utterances (source-local time) |
| `GET /api/peaks/<source_id>` | waveform peaks (404 → browser decodes short clips) |
| `POST /api/annotations` | whole-doc save, shrink-guarded, localStorage fallback client-side |
| `POST /api/episodes` | whole-doc save; refuses to orphan coded episodes; tombstone deletes |
| `POST /api/sources` | rewrite the inventory; refuses to drop referenced sources |
| `POST /api/align` | cross-correlate two sources' peaks → `{lag, confidence}` (cached) |
| `POST /api/export` | run `export_coding.py` for the open project into its `results/` |
| `POST /api/entities` | entity/candidate review decisions (backed up) |
| `POST /api/codebook`, `/api/settings` | validated codebook (backed up); coder preferences |

Data files under `results/`: `sources.csv` (hand-editable inventory),
`episodes.json`, `annotations.json` (v2, episode-keyed; one
`annotations__<name>.json` per extra coder), `codebook.json`,
`entities.json`, `peaks/`, `sync/` (correlation cache), `irr/`, `backups/`,
`v1/` (pre-migration archive). The server writes only inside a project's
own folder: its `config.json` when the project is created, and `results/`
from then on. It never writes to the media folder.

## Exports

Two ways to export, same files either way:

- **In the app**: the **export** button (top right) writes the CSVs into the
  open project's `results/` folder and shows the path.
- **From a terminal**:

```bash
python3 scripts/export_coding.py                         # the default project
python3 scripts/export_coding.py --project my-study      # projects/my-study
python3 scripts/export_coding.py --project my-study --out /path/to/folder
```

`--project` names a project made on the landing page — without it the
command exports the default project (this folder), *not* whichever project
is open in the browser. `--out` writes the CSVs to any folder you like
(created if missing); the default is the project's own `results/`.
`--annotations` exports another coder's channel. The help panel (`?`) shows
the exact command for the project you have open.

The files: `spans.csv` / `events.csv` (subcodes, actor, provenance, and a
source-local locator for finding the raw moment), `episode_summary.csv` (one
row per episode × window: `t_/f_/p_` per label, per-subcode seconds at both
levels, per-actor seconds, dominant label with a documented tie policy,
switch counts, verdicts, episode labels, flags, sync confidence), and
`utterances.csv` (speech × codes, no joins needed).

## Tests

```bash
python3 scripts/run_tests.py     # Python unittests + JS assertions
```

The tests themselves live in `tests/`.

The JS suite extracts the decision functions by name from the shipped source
and pins: exclusivity/no-overlap, verdict rules, episode-time mapping
(offset-0 identity = v1 parity; drift fixtures mirrored in Python), coverage
gaps, bookmark and drift-anchor math, entity merge/resolve, subcode arming
and firing, review worklists, and the JS/Python empty-record and measures
mirrors. Python covers transcript parsers, peak binning, correlation lag
recovery (both signs, confidence gating), silence segmentation, agreement/
kappa/worklist math, v1→v2 migration round-trips, and the episode/codebook
validators.

## Responsible use

Recordings of study participants are identifying, and EpiSpan is built to
keep them on your machine.

- **Local only.** The server accepts connections from this computer alone
  (`127.0.0.1`) and uploads nothing. Media files are read, never modified.
- **Synthetic demo data.** Everything under `media/` is generated; no real
  person appears in this repository.
- **Coded IDs.** Use participant codes, never names, in source and episode
  metadata: those fields repeat on every exported row.
- **AI assistance is optional and off by default.** The three AI scripts
  send audio, transcript text or video frames to whichever endpoint you
  configure, and print what they are about to send. Use a cloud endpoint only
  if your ethics approval and participant consent allow third-party
  processing; otherwise point them at a local model, which keeps the data on
  your machine.
- **Machine coding stays separate.** Model output is written to its own
  annotator channel, labelled with the model name, and is never merged into
  human coding; review it with the same agreement report used for two human
  coders.
- **Sharing a project shares the recordings.** A project folder plus its
  media is participant data; share it only as your data-sharing terms allow.
- **Blind coding is by convention.** Each coder's channel is a separate file
  that the interface does not show to other coders, but nothing prevents
  someone from opening it; treat it like any other study procedure.

## Maintenance and support

EpiSpan is maintained by its authors on GitHub, in the Intuitive Computing
Laboratory's organization: <https://github.com/intuitivecomputing/epispan-supplementary>.

- **Questions and bugs**: the repository's issue tracker. Open issues are
  reviewed at least once a month.
- **Contributions**: pull requests are welcome. `python3
  scripts/run_tests.py` must pass, and [CUSTOMIZATION.md](CUSTOMIZATION.md)
  §10 lists the invariants a change has to keep.
- **Releases**: fixes and features go out as tagged, numbered GitHub releases
  with the changes listed, so the version used in a study stays available
  and citable (see `CITATION.cff`).
- **Compatibility**: the core depends only on the Python standard library
  and a browser, so there are no package versions to keep in step. Project
  files carry a version number, and projects saved by an older version are
  converted on first save with the originals kept.

## Provenance of this tool

Generalized from the interaction coder built for a multi-week in-the-wild
robot deployment study (two cameras, kiosk and dialogue logs, ASR
transcripts). That study's specifics live entirely in configuration; its
dataset is expressible as one project among many. See `CITATION.cff` and
`LICENSE` (BSD-3-Clause).
