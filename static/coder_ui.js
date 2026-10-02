// UI layer: rendering, persistence, menus, drag, actions, settings.
// Globals referenced: S, CFG, DEFAULT_TOOLKEYS, TOOLKEYS (reassigned here),
// buildReserved, keyFor, $, v, pre, clamp, esc, fmt, fmtShort, plus everything
// in coder_logic.js and coder_media.js.
"use strict";

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg; el.classList.add("on");
  // a refused save or an alignment result is a sentence or two: give long
  // messages time to be read instead of the flat 1.8 s a "done" needs
  const ms = clamp(600 + 55 * String(msg).length, 1800, 9000);
  clearTimeout(toast._t); toast._t = setTimeout(() => el.classList.remove("on"), ms);
}

// ---------------------------------------------------------------- snapping
// Landing a span edge exactly on the segment end is otherwise guesswork.
// Snapping is opt-in per gesture: hold SHIFT while dragging or clicking the
// timeline and the value is pulled onto the nearest real edge; without Shift
// the drag is freeform. Shift is read live from each mousemove, so it can be
// pressed or released part-way through a drag.
const SNAP_PX = 12, SNAP_MAX_S = 1.5;

function snapTargets(skipSpanIdx) {
  const it = inter();
  if (!it) return [];
  // candidates are EPISODE times, like everything else on the timeline
  const out = [epAxis().t0, epAxisEnd(), it.start, it.end];
  if (it.end_post != null) out.push(it.end_post);
  it.spans.forEach((sp, k) => {
    if (k === skipSpanIdx) return;
    out.push(sp.t0, sp.t1);
  });
  // timed utterance boundaries are real edges too -- snap can land on them
  if (S.utts && S.uttMeta && S.uttMeta.timed)
    for (const u of S.utts) { out.push(u.t0, u.t1); }
  return out.filter(x => isFinite(x));
}

function snapT(t, e, skipSpanIdx) {
  if (!e || !e.shiftKey) { hideSnapLine(); return t; }
  const trk = $("#tl").querySelector(".trk");
  const w = trk ? trk.getBoundingClientRect().width : 900;
  const thresh = Math.min(SNAP_MAX_S, (SNAP_PX / w) * (epAxis().len || 1));
  let best = null, bd = Infinity;
  for (const c of snapTargets(skipSpanIdx)) {
    const d = Math.abs(c - t);
    if (d < thresh && d < bd) { best = c; bd = d; }
  }
  if (best == null) { hideSnapLine(); return t; }
  showSnapLine(best);
  return best;
}

function showSnapLine(t) {
  const el = $("#snapline");
  if (!el) return;
  el.style.left = pct(t);
  el.style.height = $("#tl").offsetHeight + "px";
  el.style.display = "block";
  clearTimeout(showSnapLine._t);
  showSnapLine._t = setTimeout(hideSnapLine, 900);
}
function hideSnapLine() { const el = $("#snapline"); if (el) el.style.display = "none"; }

// ---------------------------------------------------------------- records
// The work list is the episode list. `row()` keeps its name (many call sites)
// but returns the current EPISODE; `rec()` its v2 annotation record; `inter()`
// a live VIEW that presents episode bounds + record coding as the {start, end,
// end_post, spans, events, tags, ...} shape every pure function expects --
// writes through the view land on the right document.
const row = () => S.eps[S.i];
const rec = () => { const ep = row(); return ep && S.ann.episodes[ep.episode_id]; };

function makeInterView(ep, r) {
  return {
    get start() { return ep.t0; },        set start(x) { ep.t0 = x; },
    get end() { return ep.t1; },          set end(x) { ep.t1 = x; },
    get end_post() { return ep.t1_post == null ? null : ep.t1_post; },
    set end_post(x) { ep.t1_post = x; },
    get start_src() { return (ep.origin || {}).start_src || ""; },
    set start_src(x) { (ep.origin = ep.origin || {}).start_src = x; },
    get end_src() { return (ep.origin || {}).end_src || ""; },
    set end_src(x) { (ep.origin = ep.origin || {}).end_src = x; },
    get start_edited() { return !!(r.bounds_edited || {}).t0; },
    set start_edited(x) { (r.bounds_edited = r.bounds_edited || {}).t0 = !!x; },
    get end_edited() { return !!(r.bounds_edited || {}).t1; },
    set end_edited(x) { (r.bounds_edited = r.bounds_edited || {}).t1 = !!x; },
    get spans() { return r.spans; },
    get events() { return r.events; },
    get tags() { return r.tags; },
    get note() { return r.note; },        set note(x) { r.note = x; },
  };
}

const inter = () => {
  const ep = row(), r = rec();
  return ep && r ? makeInterView(ep, r) : null;
};

function ensureRecord() {
  const ep = row();
  if (!S.ann.episodes[ep.episode_id]) {
    S.ann.episodes[ep.episode_id] = {
      status: "new", coder: "",
      provenance: {annotator: (S.settings.user && S.settings.user.name) || "",
                   created: new Date().toISOString(), modified: null,
                   scheme_version: 2, scheme_hash: S.codebookHash || ""},
      note: "", flagged: false,
      actors: [], active_actor: null,
      spans: [], events: [], tags: {}, episode_tags: {},
      windows: [], bounds_edited: {t0: false, t1: false},
    };
  }
  const r = S.ann.episodes[ep.episode_id];
  if (!r.actors) r.actors = [];
  if (r.active_actor === undefined) r.active_actor = null;
  if (!r.episode_tags) r.episode_tags = {};
  if (!r.windows) r.windows = [];
  refreshTags(makeInterView(ep, r));
  return r;
}

// Called by loadTranscript() once utterances are in: fill an empty roster from
// the transcript's speakers. Seeding is part of "merely opened" state -- it
// does NOT touch() the record, and isEmptyRecord() treats a purely-seeded
// roster as empty (mirrored by _coder_is_empty in serve.py).
function adoptActors() {
  const r = rec();
  if (!r || !S.utts || !S.uttMeta || !S.uttMeta.timed) { renderActors(); return; }
  if (!r.actors || !r.actors.length) {
    r.actors = seedActors(S.utts, PALETTE);
    r.active_actor = null;
  }
  S.activeActor = r.active_actor || null;
  renderActors();
  renderTranscript();          // speaker names pick up roster colors
}

const actorById = (r, id) => (r && r.actors || []).find(a => a.id === id) || null;

// ---------------------------------------------------------------- persistence
// Opening an episode seeds a record before anything is coded, so the file
// would otherwise accumulate blanks for every episode merely looked at.
// Drop those on the way out; they are re-seeded on reopen, so nothing is
// lost. MUST mirror dataset.is_empty_record_v2() in dataset.py (paired
// fixture tables in both test suites). Provenance stamps alone are not work.
function isEmptyRecord(r) {
  if (!r || r.status !== "new" || r.flagged || r.note) return false;
  if (r.active_actor) return false;
  if ((r.actors || []).some(a => a.source !== "transcript" || a.interest)) return false;
  if ((r.spans || []).length || (r.events || []).length || (r.windows || []).length)
    return false;
  const be = r.bounds_edited || {};
  if (be.t0 || be.t1) return false;
  if (Object.values(r.tags || {}).some(t => t && (t.edited || t.value))) return false;
  if (Object.values(r.episode_tags || {}).some(t => t && (t.edited || t.value))) return false;
  return true;
}

function persistable() {
  const eps = {};
  for (const [id, r] of Object.entries(S.ann.episodes))
    if (!isEmptyRecord(r)) eps[id] = r;
  return Object.assign({}, S.ann, {version: 2, episodes: eps});
}

// v2 documents get their own cache slot so a stale v1 cache can never be
// "recovered" over an episode-shaped file. An ANNOTATOR channel (multi-coder
// servers) gets its own slot too, so two coders sharing one browser can
// never adopt each other's fallback copy.
const lsSuffix = () => (CFG.project || "default")
  + (CFG.annotations_channel ? "::" + CFG.annotations_channel : "");
const lsKey = () => "epispan::" + lsSuffix();
// the slot's name before the tool was called EpiSpan: read once at boot so a
// fallback copy saved by an older version is still found
const lsKeyOld = () => "video_coder2::" + lsSuffix();

// Every write names the project this page booted against, so a stale tab can
// never save into a different project the server has since opened (the
// server answers 409 and the page asks for a reload).
const apiHeaders = () => {
  const h = {"Content-Type": "application/json"};
  if (CFG.project_id) h["X-EpiSpan-Project"] = CFG.project_id;
  return h;
};

function setSaveStatus(state, detail) {
  const el = $("#savestat");
  if (!el) return;
  const now = new Date().toTimeString().slice(0, 8);
  const map = {
    pending: ["unsaved…", "warn"],
    saving:  ["saving…", ""],
    saved:   ["saved " + now, "ok"],
    refused: ["REFUSED — reload", "bad"],
    failed:  ["offline — local only", "bad"],
  };
  const [text, cls] = map[state] || ["—", ""];
  el.textContent = text;
  el.className = "pill " + cls;
  el.title = detail || (state === "saved" ? "last written to results/annotations.json" : "");
}

let saveTimer = null;
function save(immediate) {
  // A page that never finished booting holds an empty document; saving it
  // would overwrite real work (beforeunload fires on failed boots too).
  if (!S.booted) return;
  clearTimeout(saveTimer);
  const go = () => {
    setSaveStatus("saving");
    const doc = persistable();
    // Always mirror locally, whatever the server says. A refused POST must
    // never also stop the browser copy updating -- that is what turns one
    // rejected save into an afternoon of unrecorded work.
    try { localStorage.setItem(lsKey(), JSON.stringify(doc)); } catch (e) {}
    return fetch("/api/annotations", {
      method: "POST", headers: apiHeaders(),
      body: JSON.stringify(doc),
    }).then(r => {
      if (r.status === 409) {
        S.refused = (S.refused || 0) + 1;
        // 409 has two causes (the shrink guard; a page left over from a
        // project the server has since switched away from): say which
        return r.text().catch(() => "").then(t => {
          const why = (t || "").trim()
            || "the server holds more coded items than this page";
          setSaveStatus("refused", why);
          toast("server refused the save: " + why.slice(0, 240)
              + "  Your work is still in this browser.");
        });
      } else if (!r.ok) {
        setSaveStatus("failed", "HTTP " + r.status);
        toast("save failed (" + r.status + ")");
      } else {
        if (S.refused) toast("saving again normally");
        S.refused = 0;
        setSaveStatus("saved");
      }
    }).catch(() => {
      setSaveStatus("failed", "server unreachable — the browser copy is current");
      toast("save failed - state kept in localStorage");
    });
  };
  if (immediate) { return go(); }
  setSaveStatus("pending");
  saveTimer = setTimeout(go, 400);
}

// The episodes document has its own debounced whole-doc save (bounds edits,
// windows, flags, source mappings). Separate from annotations so cleaning
// edits never rewrite coding data.
let episodesTimer = null;
function saveEpisodes(immediate) {
  if (!S.booted) return;
  clearTimeout(episodesTimer);
  const go = () => {
    return fetch("/api/episodes", {
      method: "POST", headers: apiHeaders(),
      body: JSON.stringify(S.episodes),
    }).then(r => {
      if (!r.ok) r.text().then(t => toast("episodes save failed: "
        + (t || r.status).toString().slice(0, 120)));
    }).catch(() => toast("episodes save failed — server unreachable"));
  };
  if (immediate) return go();
  episodesTimer = setTimeout(go, 400);
}

let settingsTimer = null;
function saveSettings() {
  clearTimeout(settingsTimer);
  settingsTimer = setTimeout(() => {
    fetch("/api/settings", {
      method: "POST", headers: apiHeaders(),
      body: JSON.stringify(S.settings),
    }).catch(() => toast("settings save failed — they still apply this session"));
  }, 300);
}

function snapshot() {
  const ep = row();
  S.undo.push(JSON.stringify({o: rec(), open: S.open,
                              ep: {t0: ep.t0, t1: ep.t1, t1_post: ep.t1_post}}));
  if (S.undo.length > 60) S.undo.shift();
}

function touch() {
  S.dirty = true;                // beforeunload flushes only when this is set
  const r = rec();
  r.provenance = r.provenance || {};
  r.provenance.modified = new Date().toISOString();
  if (S.settings.user && S.settings.user.name)
    r.provenance.annotator = r.provenance.annotator || S.settings.user.name;
  r.provenance.scheme_hash = S.codebookHash || r.provenance.scheme_hash || "";
  if (r.status === "new") r.status = "in_progress";
  refreshTags(inter());
  save(); render();
}

// ---------------------------------------------------------------- keymap
function mergeToolkeys() {
  TOOLKEYS = Object.assign({}, DEFAULT_TOOLKEYS, CFG.keys || {}, (S.settings && S.settings.keys) || {});
  for (const k of Object.keys(TOOLKEYS)) if (!TOOLKEYS[k]) delete TOOLKEYS[k];
  buildReserved();
}

// Button captions carry the live keybinding, whatever config mapped it to.
// Callable repeatedly (remaps re-run it), so the base caption is remembered.
function applyKeymapToUI() {
  for (const b of document.querySelectorAll("#transport [data-act]")) {
    const act = b.dataset.act;
    if (["prev", "next", "play", "cycleint"].includes(act)) continue;
    if (b.dataset.baseCaption === undefined) b.dataset.baseCaption = b.textContent;
    const k = keyFor(act);
    b.textContent = b.dataset.baseCaption + (k ? " (" + k + ")" : "");
  }
}

function buildKeymap() {
  S.keymap = {};
  S.hasSubcodes = false;
  for (const g of S.codebook.groups) {
    if ((g.scope || "time") !== "time") continue;
    for (const l of g.labels) {
      if (l.key) S.keymap[l.key.toLowerCase()] = {group: g.name, label: l.name, kind: l.kind};
      if (l.children && l.children.length) S.hasSubcodes = true;
    }
  }
}

// ---------------------------------------------------------------- actors
function setActiveActor(id) {
  const r = rec();
  if (!r) return;
  r.active_actor = id || null;
  S.activeActor = r.active_actor;
  touch();
  const a = actorById(r, id);
  toast(a ? "coding about: " + a.name : "coding without an actor");
}

function cycleActor(dir) {
  const r = rec();
  if (!r || !(r.actors || []).length) { toast("no actors on this item — add one above the timeline"); return; }
  const ids = r.actors.map(a => a.id);
  const at = ids.indexOf(S.activeActor);
  const nx = at < 0
    ? (dir > 0 ? 0 : ids.length - 1)
    : at + dir;
  setActiveActor(nx < 0 || nx >= ids.length ? null : ids[nx]);
}

function addActorModal() {
  const name = prompt("actor name (e.g. P07, confederate, robot):", "");
  if (name === null || !name.trim()) return;
  const r = rec();
  snapshot();
  if (!r.actors) r.actors = [];
  let id = actorId(name), n = 1;
  while (r.actors.some(a => a.id === id)) id = actorId(name) + "-" + (++n);
  r.actors.push({id: id, name: name.trim(), initials: actorInitials(name),
                 color: PALETTE[r.actors.length % PALETTE.length],
                 source: "manual", interest: false});
  r.active_actor = id;
  S.activeActor = id;
  touch();
}

function renderActors() {
  const el = $("#actors");
  if (!el) return;
  const r = rec();
  const actors = (r && r.actors) || [];
  if (!actors.length) { el.style.display = "none"; el.innerHTML = ""; return; }
  el.style.display = "";
  el.innerHTML = '<span class="alab" title="Tab cycles the active actor; 0 clears it. New spans record the active actor.">actors</span>'
    + actors.map(a =>
      '<span class="actor' + (a.id === S.activeActor ? " active" : "")
      + (a.interest ? " interest" : "") + '" data-actor="' + esc(a.id)
      + '" data-name="' + esc(a.name) + '" title="' + esc(a.name)
      + (a.id === S.activeActor ? " (active)" : "") + '\nclick = make active; right-click = menu">'
      + '<span class="sw" style="background:' + esc(a.color) + '"></span>'
      + esc(a.name) + (a.interest ? " &#9733;" : "") + '</span>').join("")
    + '<button data-act="addactor" style="padding:1px 7px;font-size:11px">+</button>'
    + (S.activeActor ? '' : '<span class="alab">(no active actor)</span>');
}

// ---------------------------------------------------------------- loading
const srcPath = s => "/" + ((s && s.path) || "").split("/").map(encodeURIComponent).join("/");

// Load one mapped source into the player. The AXIS (the visible episode
// timeline) is established from the PRIMARY source and does not move when
// focus later switches to a secondary source, so spans never jump around.
function loadFocusedMedia(mapping, isItemLoad) {
  // The axis belongs to the episode on screen: the coder's, or -- in the
  // episodes view -- the one selected there (which need not be the same).
  const ep = (S.view === "episodes" && typeof epSel === "function" && epSel()) || row();
  S.focusMap = mapping || {offset: 0};
  S.focusSrc = S.srcById[(mapping || {}).source_id] || null;
  S.mediaError = null;
  const pm = primaryMapping(ep) || S.focusMap;
  const ps = S.srcById[pm.source_id];
  // Until metadata arrives, never draw this episode on the previous one's
  // axis: use the primary's known extent, or none.
  if (isItemLoad)
    S.axis = ps && ps.duration != null ? {t0: srcToEp(0, pm), len: ps.duration} : null;
  // Only the newest load's handler may run: one left over from a load that
  // was superseded (or failed) would apply its own episode's axis and bounds.
  const token = S.loadToken = (S.loadToken || 0) + 1;
  v.src = srcPath(S.focusSrc);
  v.load();
  v.addEventListener("loadedmetadata", () => {
    if (token !== S.loadToken) return;
    // The primary's extent: its listed duration, or what the player reports
    // when the primary itself is loaded. (Another source's length says
    // nothing about it, so the axis is then left as it was.)
    const isPrim = pm.source_id === S.focusMap.source_id;
    const pdur = (ps && ps.duration != null) ? ps.duration : (isPrim ? v.duration : null);
    if (pdur != null && isFinite(pdur)) {
      S.axis = {t0: srcToEp(0, pm), len: pdur};
      // Episodes without known bounds adopt the primary source's extent.
      if (ep.t0 == null || !isFinite(ep.t0)) ep.t0 = S.axis.t0;
      if (ep.t1 == null || !isFinite(ep.t1)) ep.t1 = S.axis.t0 + S.axis.len;
    } else if (!S.axis) {
      S.axis = {t0: srcToEp(0, pm), len: v.duration};
    }
    const it = inter();
    if (isItemLoad) {
      S.loadedBounds = {t0: ep.t0, t1: ep.t1};       // what `reset` restores
      seekEp(it ? it.start : S.axis.t0);
      setRate((S.settings.playback && S.settings.playback.rate) || 1);
    } else {
      seekEp(clamp(S.pendingSeek != null ? S.pendingSeek : S.axis.t0,
                   S.axis.t0, S.axis.t0 + S.axis.len));
      S.pendingSeek = null;
    }
    renderTimeline();
    applyAudioSettings();
  }, {once: true});
  loadTranscript().then(adoptActors);
  loadWaveform();
  applyAudioSettings();
}

// A source the browser cannot play (file moved or renamed, or a codec it does
// not decode) used to leave a silent black player. Say what and why.
v.addEventListener("error", () => {
  if (!v.getAttribute("src")) return;
  const s = focusedSource();
  const what = (s && s.path) || "this source";
  S.mediaError = {
    short: "cannot play " + what,
    detail: "The browser could not load " + what + ". Either the file is not "
      + "in the project's media folder any more (moved or renamed), or it is "
      + "in a format the browser cannot decode (H.264 .mp4 plays everywhere).",
  };
  toast("cannot play " + what + " — file missing from the media folder, or an unsupported format");
  if (S.view === "coder" && row() && rec()) renderMeta();
});

function loadItem(i) {
  if (i < 0 || i >= S.eps.length) return;
  if (S.eps[S.i] && rec()) {                  // leaving: never strand an open span
    const closed = closeOpenSpans(now());
    if (closed) { toast("closed " + closed + " open span(s) at playhead"); save(true); }
  }
  S.i = i; S.undo = []; S.open = {};
  if (typeof teardownSlaves === "function") teardownSlaves();
  const ep = row();
  const r = ensureRecord();
  S.activeActor = r.active_actor || null;
  loadFocusedMedia(primaryMapping(ep), true);

  // Warm the next episode's primary source so advancing never waits on a
  // cold read off the drive.
  const nx = S.eps[i + 1];
  if (nx) {
    const nm = primaryMapping(nx);
    const ns = nm && S.srcById[nm.source_id];
    if (ns) pre.src = srcPath(ns);
  }
  render();
}

// ---------------------------------------------------------------- rendering
function render() {
  renderQueue(); renderMeta(); renderActors(); renderTimeline(); renderSide();
  renderRevbar();
  if (typeof renderSources === "function") renderSources();
  if (typeof renderNav === "function") renderNav();
  if (S.view === "episodes" && typeof renderEpisodesView === "function")
    renderEpisodesView();
}

function renderQueue() {
  const el = $("#queue");
  const nFlag = Object.values(S.ann.episodes).filter(o => o.flagged).length;
  el.innerHTML = "<h2>episodes" + (nFlag
    ? ' <span class="qflag">&#9873;</span><span style="color:#f2c14e">' + nFlag + "</span>"
    : "") + "</h2>";
  S.eps.forEach((ep, i) => {
    const r = S.ann.episodes[ep.episode_id];
    const st = r ? r.status : "new";
    const flags = [];
    if (r && r.flagged) flags.push('<span class="qflag" title="flagged for review">&#9873;</span>');
    // a suggested episode shows the same "?" it has in the episodes view; the
    // triangle counts the other exceptions
    if (ep.review)
      flags.push('<span class="flag" title="machine-suggested episode: accept or '
        + 'reject it in the episodes view">?</span>');
    const exc = episodeExceptions(ep, S.srcById, CFG).filter(x => x !== "needs review");
    if (exc.length)
      flags.push('<span class="flag" title="' + esc(exc.join("\n")) + '">&#9888;'
        + exc.length + '</span>');
    const prim = primaryMapping(ep);
    const ps = prim && S.srcById[prim.source_id];
    if (ps && (ps.transcript_rel || ps.type === "transcript"))
      flags.push('<span class="flag" style="color:#666" title="has transcript">&#182;</span>');
    if ((ep.sources || []).length > 1)
      flags.push('<span class="flag" style="color:#666" title="'
        + (ep.sources || []).length + ' sources">&#9707;</span>');
    const mark = st === "done" ? "&#10003;" : st === "skipped" ? "&#9888;"
               : st === "in_progress" ? "&#9679;" : "";
    const d = document.createElement("div");
    d.className = "qrow " + (i === S.i ? "cur " : "") + st;
    d.innerHTML = '<span class="idx">' + (i + 1) + '</span>'
      + '<span class="nm">' + esc(ep.name || ep.episode_id) + '</span>'
      + flags.join("") + '<span class="st">' + mark + '</span>';
    d.onclick = () => loadItem(i);
    el.appendChild(d);
  });
  const cur = el.querySelector(".cur");
  if (cur) cur.scrollIntoView({block: "nearest"});
}

function renderMeta() {
  const ep = row(), r = rec();
  const src = focusedSource();
  const bits = [
    '<span class="big">' + esc(ep.name || ep.episode_id) + '</span>',
    '<span class="pill">' + esc(ep.episode_id) + '</span>',
  ];
  if (src && src.device) bits.push('<span class="pill">' + esc(src.device) + '</span>');
  const meta = ep.meta || {};
  for (const c of CFG.meta_columns) {
    const val = meta[c] != null && meta[c] !== "" ? meta[c] : (src && src[c]);
    if (val != null && val !== "")
      bits.push('<span class="pill" title="' + esc(c) + '">' + esc(val) + '</span>');
  }
  bits.push('<span class="sub">' + (S.i + 1) + " / " + S.eps.length + '</span>');
  if ((ep.sources || []).length > 1)
    bits.push('<span class="pill">' + ep.sources.length + ' sources</span>');
  const exc = episodeExceptions(ep, S.srcById, CFG);
  if (exc.length)
    bits.push('<span class="pill warn" title="' + esc(exc.join("\n")) + '">&#9888; '
      + esc(exc[0]) + (exc.length > 1 ? " +" + (exc.length - 1) : "") + '</span>');
  if ((r.windows || []).length)
    bits.push('<span class="pill">' + r.windows.length + ' window'
      + (r.windows.length > 1 ? "s" : "") + '</span>');
  if (S.mediaError)
    bits.push('<span class="pill bad" title="' + esc(S.mediaError.detail) + '">&#9888; '
      + esc(S.mediaError.short) + '</span>');
  if (r.flagged) bits.push('<span class="pill warn">&#9873; flagged for review</span>');
  if (r.note) bits.push('<span class="pill warn">' + esc(r.note.slice(0, 60)) + '</span>');
  $("#meta").innerHTML = bits.join("");
}

// Position and width on the episode axis. In v1 the axis was [0, v.duration];
// now it is the primary source's extent in episode time.
const pct = t => {
  const a = epAxis();
  return (100 * (t - a.t0) / (a.len || 1)) + "%";
};
const pctW = dt => (100 * dt / (epAxis().len || 1)) + "%";

function renderTimeline() {
  const tl = $("#tl"), it = inter();
  if (!it) return;
  const r = rec();
  tl.innerHTML = "";

  const brk = document.createElement("div");
  brk.className = "trk brk";
  brk.innerHTML = '<span class="tlab">window</span>';
  const b = document.createElement("div");
  b.className = "bracket";
  b.style.left = pct(it.start);
  b.style.width = pctW(Math.max(0, it.end - it.start));
  b.appendChild(grip("brk-start", false));
  b.appendChild(grip("brk-end", true));
  brk.appendChild(b);
  if (it.end_post != null) {
    const p = document.createElement("div");
    p.className = "bracket post";
    p.style.left = pct(it.end);
    p.style.width = pctW(Math.max(0, it.end_post - it.end));
    p.appendChild(grip("brk-post", true));
    brk.appendChild(p);
  }
  // Named analysis windows: dim brackets inside the same track. Exports emit
  // one summary row per window (plus the implicit full window).
  (r.windows || []).forEach((w, k) => {
    const d = document.createElement("div");
    d.className = "bracket named";
    d.style.left = pct(w.t0);
    d.style.width = pctW(Math.max(0, w.t1 - w.t0));
    d.title = w.name + "  " + w.t0.toFixed(2) + " – " + w.t1.toFixed(2)
            + "\nright-click to rename/delete";
    d.dataset.winIdx = k;
    d.appendChild(grip("win-" + k, false));
    d.appendChild(grip("win-" + k, true));
    brk.appendChild(d);
  });
  tl.appendChild(brk);

  // episode-scope groups have no timing, so they get no track: they are
  // answered in the side panel (EPISODE LABELS)
  for (const g of timeGroups()) {
    const trk = document.createElement("div");
    trk.className = "trk";
    trk.innerHTML = '<span class="tlab">' + esc(g.name) + '</span>';
    it.spans.forEach((sp, k) => {
      if (sp.group !== g.name) return;
      const a = sp.actor ? actorById(r, sp.actor) : null;
      const d = document.createElement("div");
      d.className = "span";
      d.style.left = pct(sp.t0);
      d.style.width = pctW(Math.max(0, sp.t1 - sp.t0));
      d.style.background = colorOf(sp.group, sp.label);
      d.textContent = sp.label + subPath(sp, "▸")
                    + (a ? "·" + a.initials : "");
      d.title = sp.label + subPath(sp, " ▸ ")
              + (a ? "  (" + a.name + ")" : "") + "  "
              + sp.t0.toFixed(2) + " – " + sp.t1.toFixed(2)
              + (sp.t0 >= it.end ? "   (post-window)" : "")
              + provLine(sp) + "\nright-click to delete";
      d.dataset.spanIdx = k;
      const ri = typeof reviewItem === "function" && reviewItem();
      if (ri && ri.episode_id === row().episode_id && ri.idx === k)
        d.classList.add("reviewing");
      d.appendChild(grip("span-" + k, false));
      d.appendChild(grip("span-" + k, true));
      trk.appendChild(d);
    });
    const o = S.open[g.name];
    if (o) {
      const a = o.actor ? actorById(r, o.actor) : null;
      const d = document.createElement("div");
      d.className = "span open";
      d.style.left = pct(o.t0);
      d.style.width = pctW(Math.max(0, now() - o.t0));
      d.style.background = colorOf(g.name, o.label);
      d.textContent = o.label + subPath(o, "▸") + (a ? "·" + a.initials : "") + " …";
      d.title = o.label + subPath(o, " ▸ ") + " (still open)\nright-click to discard";
      d.dataset.openGroup = g.name;
      trk.appendChild(d);
    }
    it.events.forEach((ev, k) => {
      if (ev.group !== g.name) return;
      const d = document.createElement("div");
      d.className = "evt";
      d.style.left = pct(ev.t);
      d.style.background = colorOf(ev.group, ev.label);
      d.title = ev.label + " @ " + ev.t.toFixed(2) + "\nright-click to delete";
      d.dataset.eventIdx = k;
      trk.appendChild(d);
    });
    tl.appendChild(trk);
  }

  const ph = document.createElement("div");
  ph.id = "ph";
  ph.style.left = pct(srcToEp(v.currentTime, focusedMapping()));
  ph.style.height = tl.offsetHeight + "px";
  tl.appendChild(ph);

  const sl = document.createElement("div");
  sl.id = "snapline";
  tl.appendChild(sl);

  cacheSyncRefs();               // #ph and the open-span divs were recreated
}

// Provenance is invisible until asked for: one dim line in tooltips.
function provLine(sp) {
  if (!sp.by && !sp.at && !sp.mod_by) return "";
  let s = "\nby " + (sp.by || "?") + (sp.at ? " · " + sp.at.slice(0, 16).replace("T", " ") : "");
  if (sp.mod_by || sp.mod_at)
    s += "  (edited" + (sp.mod_by ? " by " + sp.mod_by : "") + ")";
  return s;
}

function grip(id, right) {
  const g = document.createElement("div");
  g.className = "grip " + (right ? "r" : "l");
  g.dataset.grip = id;
  g.dataset.side = right ? "r" : "l";
  return g;
}

function colorOf(group, label) {
  for (const g of S.codebook.groups)
    if (g.name === group)
      for (const l of g.labels) if (l.name === label) return l.color;
  return "#777";
}

// ---------------------------------------------------------------- side panel
// Groups by scope: the digit keys index time groups first, then episode
// groups, in display order (cycleTag uses the same combined list).
function timeGroups() { return S.codebook.groups.filter(g => (g.scope || "time") === "time"); }
function episodeGroups() { return S.codebook.groups.filter(g => g.scope === "episode"); }

// "▸sub▸sub2" for a span or an open-span record ("" without a subcode).
function subPath(sp, sep) {
  return sp.sub ? sep + sp.sub + (sp.sub2 ? sep + sp.sub2 : "") : "";
}

// One subcode row of the codebook panel. `parent` is the first-level subcode
// a second-level row belongs to (null for a first-level row); the rAF loop in
// coder_media.js lights rows up from these data attributes.
function subRowHtml(g, l, c, parent) {
  return '<div class="lab sub' + (parent ? " sub2" : "")
    + '" data-sub-g="' + esc(g.name) + '" data-sub-l="' + esc(l.name) + '"'
    + (parent ? ' data-sub-c="' + esc(parent.name) + '"' : "")
    + '><kbd>' + (esc(c.key) || "&mdash;") + '</kbd><span class="subname">'
    + esc(c.name) + '</span></div>';
}

function renderSide() {
  const it = inter(), r = rec();
  if (!it) return;
  const tg = timeGroups(), eg = episodeGroups();

  // episode-level labels (per-episode categoricals) sit above verdicts
  const epEl = $("#eptags");
  if (epEl) {
    epEl.innerHTML = eg.map((g, j) => {
      const n = tg.length + j;                     // shared digit index space
      const t = (r.episode_tags || {})[g.name] || {};
      const kb = n < 9 ? '<kbd>' + (n + 1) + '</kbd> ' : '';
      return '<div class="tag" data-tagn="' + n + '" title="click'
        + (n < 9 ? " or press " + (n + 1) : "") + ' to cycle through this group&#39;s labels">'
        + '<span>' + kb + esc(g.name) + '</span>'
        + '<span><b style="color:' + (t.value ? colorOf(g.name, t.value) : "#666") + '">'
        + esc(t.value || "—") + '</b></span></div>';
    }).join("");
    const h = $("#eptags-h");
    if (h) h.style.display = eg.length ? "" : "none";
  }

  $("#tags").innerHTML = tg.map((g, n) => {
    const t = it.tags[g.name] || {};
    const kb = n < 9 ? '<kbd>' + (n + 1) + '</kbd> ' : '';
    return '<div class="tag" data-tagn="' + n + '" title="click'
      + (n < 9 ? " or press " + (n + 1) : "") + ' to override; cycles round to auto again">'
      + '<span>' + kb + esc(g.name) + '</span>'
      + '<span><b style="color:' + (t.value ? colorOf(g.name, t.value) : "#666") + '">'
      + esc(t.value || "—") + '</b> '
      + (t.edited ? '<span class="ovr">override</span>' : '<span class="auto">auto</span>')
      + '</span></div>';
  }).join("");

  renderSummary(it);

  $("#cb").innerHTML = S.codebook.groups.map(g => {
    // an episode group is answered with its digit (or a click on its row
    // above), not with a key per label
    const isEp = g.scope === "episode";
    const digit = isEp ? tg.length + eg.indexOf(g) + 1 : 0;
    return '<div style="margin-bottom:7px"><div style="color:#666;font-size:10px">' + esc(g.name)
    + (isEp ? " &middot; episode labels" : "")
    + (g.exclusive ? " &middot; exclusive" : "")
    + (isEp && digit <= 9 ? ' &middot; press <kbd>' + digit + '</kbd> to cycle' : "") + '</div>'
    + g.labels.map(l => '<div class="lab">'
        + (isEp ? "" : '<kbd>' + (esc(l.key) || "&mdash;") + '</kbd>')
        + '<span class="sw" style="background:' + (l.color || "#555") + '"></span>' + esc(l.name)
        + (l.kind === "point" ? ' <span style="color:#555">&bull;</span>' : "")
        + (l.children && l.children.length
            ? ' <span class="rev" data-rev-g="' + esc(g.name) + '" data-rev-l="' + esc(l.name)
              + '" title="second-pass review: walk every ' + esc(l.name)
              + ' span and assign subcodes">&#8635;</span>' : "")
        + '</div>'
        + (l.children || []).map(c => subRowHtml(g, l, c, null)
            + (c.children || []).map(gc => subRowHtml(g, l, gc, c)).join("")).join("")
      ).join("") + '</div>';
  }).join("");

  renderPanel();
}

function renderSummary(it) {
  const el = $("#summary");
  if (!el) return;
  const sum = summarizeItem(it, S.codebook);
  const done = Object.values(S.ann.episodes).filter(r => r.status === "done").length;
  const bits = ['<div class="sumrow dim">' + done + ' / ' + S.eps.length + ' episodes done</div>'];
  if (!sum.groups.length && !sum.events)
    bits.push('<div class="sumrow dim">nothing coded on this item yet</div>');
  for (const g of sum.groups) {
    bits.push('<div class="sumgrp">' + esc(g.name) + '</div>');
    for (const l of g.labels)
      bits.push('<div class="sumrow"><span class="sw" style="background:'
        + colorOf(g.name, l.label) + '"></span>' + esc(l.label)
        + '<span class="sumval">' + l.n + '&times;'
        + (l.seconds != null ? '&ensp;' + l.seconds.toFixed(1) + 's' : '') + '</span></div>');
  }
  el.innerHTML = bits.join("");
}

// ---------------------------------------------------------------- control panel
// Tabs: keys (remap tools + labels), playback, audio, text. Everything writes
// S.settings and persists via POST /api/settings (results/ui_settings.json).
const TOOL_ACTIONS = [
  ["setstart", "mark window start"], ["setend", "mark window end"],
  ["setpost", "mark post-window end"], ["reset", "reset window"],
  ["gostart", "playhead to start"], ["goend", "playhead to end"],
  ["addwindow", "add analysis window"], ["undo", "undo"], ["skip", "skip"],
  ["done", "done → next"], ["flag", "flag for review"],
  ["addlabel", "add label"], ["view", "episodes ⇄ coder"],
  ["prev", "previous episode"], ["next", "next episode"],
];
const FIXED_KEYS = new Set([",", ".", "<", ">", " ", "tab", "`", "~", "?",
                            "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"]);

function renderPanel() {
  const el = $("#panel");
  if (!el) return;
  const tab = S.panelTab || "keys";
  const tabs = ["keys", "playback", "audio", "text", "user"];
  let html = '<div id="ptabs">' + tabs.map(t =>
    '<span class="ptab' + (t === tab ? " cur" : "") + '" data-ptab="' + t + '">' + t + '</span>').join("") + '</div>';
  if (tab === "keys") html += panelKeys();
  else if (tab === "playback") html += panelPlayback();
  else if (tab === "audio") html += panelAudio();
  else if (tab === "user") html += panelUser();
  else html += panelText();
  el.innerHTML = html;
}

function panelUser() {
  const u = S.settings.user || {};
  return '<label>coder name / initials (stamped on every annotation)</label>'
    + '<input type="text" data-set="user.name" value="' + esc(u.name || "") + '">'
    + '<div class="dim" style="margin-top:6px">Provenance only: who coded what, '
    + 'and when, for multi-coder studies and reliability analysis.</div>';
}

// One-time, Esc-able: annotations are stamped with who made them. With
// `force` it reopens as an editor for the current name (the tutorial's
// back-to-step-1 path; controls ▸ user does the same job).
function askIdentity(force) {
  const cur = (S.settings.user && S.settings.user.name) || "";
  if (!force && (cur || !S.eps.length)) return;
  $("#mbox").innerHTML =
    '<b>who is coding?</b>'
    + '<label>name or initials (stamped on annotations for provenance; '
    + 'change later in controls &#9656; user)</label>'
    + '<input id="m_who" value="' + esc(cur || CFG.annotations_channel || "") + '">'
    + '<div class="row"><button id="m_anon">' + (force ? "cancel" : "skip")
    + '</button><button id="m_okwho">ok</button></div>';
  $("#modal").classList.add("on");
  $("#m_who").focus();
  $("#m_who").select();
  const done = name => {
    $("#modal").classList.remove("on");
    if (force && !(name || "").trim()) { renderPanel(); return; }  // cancel keeps the old name
    S.settings.user = S.settings.user || {};
    S.settings.user.name = (name || "").trim();
    if (S.settings.user.name) saveSettings();
    renderPanel();
  };
  $("#m_anon").onclick = () => done("");
  $("#m_okwho").onclick = () => done($("#m_who").value);
  $("#m_who").onkeydown = e => {
    if (e.key === "Enter") done($("#m_who").value);
    if (e.key === "Escape") done("");
    e.stopPropagation();
  };
}

function panelKeys() {
  const rows = [];
  rows.push('<div class="sumgrp">tool keys <span class="dim">(click a key to rebind)</span></div>');
  for (const [act, desc] of TOOL_ACTIONS) {
    const k = keyFor(act);
    rows.push('<div class="krow"><kbd class="rebind" data-rebind-tool="' + act + '">'
      + (k ? esc(k) : "&mdash;") + '</kbd><span>' + esc(desc) + '</span></div>');
  }
  rows.push('<div class="sumgrp">label keys</div>');
  for (const g of S.codebook.groups)
    for (const l of g.labels)
      rows.push('<div class="krow"><kbd class="rebind" data-rebind-label="'
        + esc(g.name) + '/' + esc(l.name) + '">' + esc(l.key) + '</kbd><span>'
        + esc(g.name) + " / " + esc(l.name) + '</span></div>');
  rows.push('<div class="sumgrp">fixed</div>');
  rows.push('<div class="krow"><kbd>space</kbd><span>play / pause</span></div>');
  rows.push('<div class="krow"><kbd>&larr; &rarr;</kbd><span>seek (shift = fine)</span></div>');
  rows.push('<div class="krow"><kbd>, .</kbd><span>frame step</span></div>');
  rows.push('<div class="krow"><kbd>&lt; &gt;</kbd><span>speed</span></div>');
  rows.push('<div class="krow"><kbd>1-9</kbd><span>cycle a verdict / an episode label (or click its row)</span></div>');
  rows.push('<div class="krow"><kbd>Tab</kbd><span>next actor (shift = previous)</span></div>');
  rows.push('<div class="krow"><kbd>0</kbd><span>no active actor</span></div>');
  rows.push('<div class="krow"><kbd>`</kbd><span>next source</span></div>');
  rows.push('<div class="krow"><kbd>~</kbd><span>side-by-side grid</span></div>');
  rows.push('<div class="krow"><kbd>shift+key</kbd><span>close that label group</span></div>');
  rows.push('<div class="krow"><kbd>ctrl+S</kbd><span>save now (autosaves anyway)</span></div>');
  rows.push('<div class="krow"><kbd>drag</kbd><span>move a span edge (shift = snap)</span></div>');
  rows.push('<div class="krow"><kbd>r-click</kbd><span>span / event / actor menus</span></div>');
  rows.push('<div class="krow"><kbd>?</kbd><span>help: what things are, all keys, tutorial</span></div>');
  rows.push('<div class="sumgrp">in review mode <span class="dim">(&#8635; next to a label)</span></div>');
  rows.push('<div class="krow"><kbd>key</kbd><span>a subcode key assigns it</span></div>');
  rows.push('<div class="krow"><kbd>&#9166;</kbd><span>next span (skip)</span></div>');
  rows.push('<div class="krow"><kbd>&#9003;</kbd><span>previous span</span></div>');
  rows.push('<div class="krow"><kbd>space</kbd><span>replay this span</span></div>');
  rows.push('<div class="krow"><kbd>esc</kbd><span>exit review</span></div>');
  return rows.join("");
}

function panelPlayback() {
  const p = S.settings.playback;
  return '<label>speed</label><div class="btnrow">'
    + [0.5, 1, 1.5, 2].map(r => '<button data-rate="' + r + '">' + r + '&times;</button>').join("")
    + '</div>'
    + '<label>arrow-key seek (s)</label><input type="number" step="1" min="1" data-set="playback.seek_step" value="' + p.seek_step + '">'
    + '<label>shift+arrow fine seek (s)</label><input type="number" step="0.1" min="0.1" data-set="playback.seek_step_fine" value="' + p.seek_step_fine + '">'
    + '<label>frame step assumes (fps)</label><input type="number" step="1" min="1" data-set="playback.frame_fps" value="' + p.frame_fps + '">';
}

function panelAudio() {
  const a = S.settings.audio;
  const q = focusedSource();
  const hasLinked = !!(q && q.audio_rel);
  return '<label>audio source</label><select data-set="audio.source">'
    + '<option value="video"' + (a.source !== "linked" ? " selected" : "") + '>video&#39;s own audio</option>'
    + '<option value="linked"' + (a.source === "linked" ? " selected" : "") + (hasLinked ? "" : " disabled")
    + '>linked audio file' + (hasLinked ? "" : " (none for this item)") + '</option></select>'
    + '<label>volume</label><input type="range" min="0" max="1" step="0.05" data-set="audio.volume" value="' + a.volume + '">'
    + '<label class="chk"><input type="checkbox" data-set="audio.muted"' + (a.muted ? " checked" : "") + '> mute</label>';
}

function panelText() {
  const t = S.settings.text;
  return '<label>transcript font size (px)</label><input type="number" min="9" max="24" data-set="text.font_px" value="' + t.font_px + '">'
    + '<label class="chk"><input type="checkbox" data-set="text.autoscroll"' + (t.autoscroll !== false ? " checked" : "") + '> autoscroll to current utterance</label>'
    + '<label class="chk"><input type="checkbox" data-set="text.show_speakers"' + (t.show_speakers !== false ? " checked" : "") + '> show speaker names</label>';
}

// One delegated listener applies any data-set input to S.settings.
document.addEventListener("input", e => {
  const el = e.target.closest("[data-set]");
  if (!el) return;
  const [sec, key] = el.dataset.set.split(".");
  let val;
  if (el.type === "checkbox") val = el.checked;
  else if (el.type === "number" || el.type === "range") val = parseFloat(el.value);
  else val = el.value;
  if (val === "" || (typeof val === "number" && !isFinite(val))) return;
  S.settings[sec][key] = val;
  saveSettings();
  if (sec === "audio") applyAudioSettings();
  if (sec === "text") { renderTranscript(); S.uttIdx = -1; }
  if (sec === "playback" && key === "rate") setRate(val);
});
document.addEventListener("click", e => {
  const rb = e.target.closest("[data-rate]");
  if (rb) {
    S.settings.playback.rate = parseFloat(rb.dataset.rate);
    setRate(S.settings.playback.rate);
    saveSettings();
    return;
  }
  const t = e.target.closest("[data-ptab]");
  if (t) { S.panelTab = t.dataset.ptab; renderPanel(); }
});

// ---- key rebinding: click a <kbd>, press the new key (Esc cancels) ----
let REBIND = null;    // {kind: "tool"|"label", ref, el}
document.addEventListener("click", e => {
  const kb = e.target.closest(".rebind");
  if (!kb) return;
  if (REBIND && REBIND.el) REBIND.el.classList.remove("arming");
  REBIND = kb.dataset.rebindTool
    ? {kind: "tool", ref: kb.dataset.rebindTool, el: kb}
    : {kind: "label", ref: kb.dataset.rebindLabel, el: kb};
  kb.classList.add("arming");
  kb.textContent = "…";
  toast("press the new key for " + REBIND.ref + " (Esc cancels)");
});

function handleRebindKey(e) {
  if (!REBIND) return false;
  e.preventDefault(); e.stopPropagation();
  // Shift on its way to an uppercase key (G, I, O) is not the answer yet:
  // stay armed until a real key arrives
  if (["Shift", "Control", "Alt", "Meta", "CapsLock"].includes(e.key)) return true;
  const r = REBIND; REBIND = null;
  if (e.key === "Escape") { renderPanel(); return true; }
  const err = validateKey(e.key, {
    kind: r.kind, selfRef: r.ref,
    toolkeys: TOOLKEYS, keymap: S.keymap, fixed: FIXED_KEYS,
  });
  if (err) { toast(err); renderPanel(); return true; }
  if (r.kind === "tool") {
    // clear this action's previous keys, then bind the new one
    for (const k of Object.keys(TOOLKEYS))
      if (TOOLKEYS[k] === r.ref) S.settings.keys[k] = "";
    S.settings.keys[e.key] = r.ref;
    mergeToolkeys();
    applyKeymapToUI();
    saveSettings();
  } else {
    const [gname, lname] = r.ref.split("/");
    const g = S.codebook.groups.find(x => x.name === gname);
    const l = g && g.labels.find(x => x.name === lname);
    if (l) {
      l.key = e.key.toLowerCase();
      buildKeymap();
      fetch("/api/codebook", {
        method: "POST", headers: apiHeaders(),
        body: JSON.stringify(S.codebook),
      }).catch(() => toast("codebook save failed"));
    }
  }
  toast(r.ref + " → " + e.key + "  (coded data is unaffected: spans store label names, not keys)");
  render();
  return true;
}

// ---------------------------------------------------------------- review mode
// The second pass: walk every span carrying a parent label, watch it, press a
// subcode key. Keyboard-first: a subcode key assigns AND advances -- unless
// the subcode has a second level, in which case the span stays up until that
// is chosen (or Enter moves on). Enter = next, Backspace = back, Space =
// replay this span, Esc = exit; the bar's buttons do the same by mouse.
function startReview(group, label) {
  const missing = reviewWorklist(S.ann, S.eps, group, label, true, S.codebook);
  const all = reviewWorklist(S.ann, S.eps, group, label, false, S.codebook);
  if (!all.length) { toast("no '" + label + "' spans coded anywhere yet"); return; }
  S.review = {group: group, label: label,
              list: missing.length ? missing : all,
              onlyMissing: !!missing.length, at: 0, stopAt: null};
  toast(missing.length
    ? "reviewing " + missing.length + " spans still missing a subcode — esc exits"
    : "all spans have subcodes — re-reviewing all " + all.length + " — esc exits");
  reviewGo(0);
}

function reviewItem() { return S.review && S.review.list[S.review.at]; }

function reviewSpanOf(item) {
  const r = item && S.ann.episodes[item.episode_id];
  return (r && r.spans[item.idx]) || null;
}

function exitReview(msg) {
  S.review = null;
  renderRevbar();
  renderTimeline();
  if (msg) toast(msg);
}

function reviewGo(at) {
  const R = S.review;
  if (!R) return;
  if (at < 0) at = 0;
  if (at >= R.list.length) { exitReview("review complete — every span visited"); return; }
  R.at = at;
  const item = R.list[at];
  const epIdx = S.eps.findIndex(e => e.episode_id === item.episode_id);
  const go = () => {
    const sp = reviewSpanOf(item);
    if (!sp) { R.list.splice(at, 1); reviewGo(at); return; }
    R.stopAt = sp.t1 + 0.5;
    seekEp(Math.max(epAxis().t0, sp.t0 - 1.0));
    v.play().catch(() => {});
    renderRevbar();
    renderTimeline();
  };
  if (epIdx !== S.i && epIdx >= 0) { loadItem(epIdx); setTimeout(go, 700); }
  else go();
}

function renderRevbar() {
  const el = $("#revbar");
  if (!el) return;
  const R = S.review;
  if (!R) { el.style.display = "none"; el.innerHTML = ""; return; }
  const sp = reviewSpanOf(reviewItem());
  const subs = subcodesFor(S.codebook, R.group, R.label);
  const subs2 = sp && sp.sub ? subcodesFor(S.codebook, R.group, R.label, sp.sub) : [];
  const chip = (c, level, on) =>
    '<span class="krow revchip' + (on ? " on" : "") + '" data-revlevel="' + level
    + '" data-revsub="' + esc(c.name) + '" title="assign (click or press the key)"><kbd>'
    + esc(c.key || "?") + '</kbd>&nbsp;' + esc(c.name) + '</span>';
  const btn = (act, key, text) =>
    '<span class="krow revbtn" data-revact="' + act + '"><kbd>' + key + '</kbd>&nbsp;'
    + text + '</span>';
  el.style.display = "";
  el.innerHTML =
    '<span>reviewing <b>' + esc(R.group) + " / " + esc(R.label) + '</b></span>'
    + '<span class="dim">span ' + (R.at + 1) + " / " + R.list.length + '</span>'
    + (sp ? '<span class="dim">' + esc(reviewItem().episode_id) + " · "
        + sp.t0.toFixed(1) + "–" + sp.t1.toFixed(1) + "s"
        + esc(subPath(sp, " ▸ ")) + '</span>' : "")
    + '<span style="margin-left:auto"></span>'
    + subs.map(c => chip(c, 1, sp && sp.sub === c.name)).join(" ")
    + (subs2.length
        ? '<span class="dim">then</span>'
          + subs2.map(c => chip(c, 2, sp && sp.sub2 === c.name)).join(" ") : "")
    + btn("next", "&#9166;", "next span")
    + btn("back", "&#9003;", "back")
    + btn("replay", "space", "replay this span")
    + btn("exit", "esc", "&#10005; exit review");
}

// The four review commands, shared by the keys and the bar's buttons.
function reviewAct(act) {
  const R = S.review;
  if (!R) return;
  if (act === "exit") exitReview("review closed");
  else if (act === "next") reviewGo(R.at + 1);
  else if (act === "back") reviewGo(R.at - 1);
  else if (act === "replay") {
    const sp = reviewSpanOf(reviewItem());
    if (sp) { R.stopAt = sp.t1 + 0.5; seekEp(Math.max(epAxis().t0, sp.t0 - 1.0)); v.play().catch(() => {}); }
  }
}

// Assign (or toggle off) a subcode on the span under review, then advance. A
// first-level subcode that has a second level keeps the span up instead, so
// the second choice is made while it is still on screen.
function reviewAssign(level, name) {
  const R = S.review, sp = reviewSpanOf(reviewItem());
  if (!R || !sp) return;
  snapshot();
  const val = setSub(sp, level, name);
  if (S.settings.user && S.settings.user.name) {
    sp.mod_by = S.settings.user.name;
    sp.mod_at = new Date().toISOString();
  }
  touch();
  if (level === 1 && val && subcodesFor(S.codebook, R.group, R.label, val).length) {
    renderRevbar();
    renderTimeline();
    return;
  }
  reviewGo(R.at + 1);
}

// Returns true when the key was consumed by review mode.
function reviewKeydown(e) {
  const R = S.review;
  if (!R) return false;
  const k = e.key;
  if (["ArrowLeft", "ArrowRight", ",", ".", "<", ">", "?"].includes(k)) return false;
  e.preventDefault();
  if (k === "Escape") { reviewAct("exit"); return true; }
  if (k === "Enter") { reviewAct("next"); return true; }
  if (k === "Backspace") { reviewAct("back"); return true; }
  if (k === " ") { reviewAct("replay"); return true; }
  const lk = k.toLowerCase();
  const sp = reviewSpanOf(reviewItem());
  const hit = list => list.find(x => (x.key || "").toLowerCase() === lk);
  const c1 = hit(subcodesFor(S.codebook, R.group, R.label));
  if (c1) { reviewAssign(1, c1.name); return true; }
  const c2 = sp && sp.sub ? hit(subcodesFor(S.codebook, R.group, R.label, sp.sub)) : null;
  if (c2) { reviewAssign(2, c2.name); return true; }
  return true;          // swallow everything else: no accidental coding mid-review
}

document.addEventListener("click", e => {
  const rv = e.target.closest("#cb .rev");
  if (rv) { startReview(rv.dataset.revG, rv.dataset.revL); return; }
  const ra = e.target.closest("#revbar [data-revact]");
  if (ra) { reviewAct(ra.dataset.revact); return; }
  const rs = e.target.closest("#revbar [data-revsub]");
  if (rs) { reviewAssign(+rs.dataset.revlevel, rs.dataset.revsub); return; }
  // verdict and episode-label rows cycle on click, like their digit keys
  const tg = e.target.closest("#tags .tag, #eptags .tag");
  if (tg && tg.dataset.tagn !== undefined) cycleTag(+tg.dataset.tagn);
});

// ---------------------------------------------------------------- dragging
$("#tl").addEventListener("mousedown", e => {
  const g = e.target.closest("[data-grip]");
  if (g) { S.drag = {id: g.dataset.grip, side: g.dataset.side}; snapshot(); e.preventDefault(); return; }
  const trk = e.target.closest(".trk");
  if (trk) {
    const r = trk.getBoundingClientRect(), a = epAxis();
    const raw = clamp(a.t0 + (e.clientX - r.left) / r.width * a.len,
                      a.t0, a.t0 + a.len);
    seekEp(snapT(raw, e));
  }
});
window.addEventListener("mousemove", e => {
  if (!S.drag) return;
  const trk = $("#tl").querySelector(".trk");
  const r = trk.getBoundingClientRect();
  const it = inter(), d = S.drag, a = epAxis();
  const raw = clamp(a.t0 + (e.clientX - r.left) / r.width * a.len,
                    a.t0, a.t0 + a.len);
  // A span edge must not snap to its own other edge, so exclude that span.
  const t = snapT(raw, e, d.id.startsWith("span-") ? +d.id.slice(5) : null);
  if (d.id === "brk-start") { it.start = Math.min(t, it.end - 0.05); it.start_edited = true; it.start_src = "manual"; }
  else if (d.id === "brk-end") { it.end = clamp(t, it.start + 0.05, it.end_post == null ? epAxisEnd() : it.end_post); it.end_edited = true; it.end_src = "manual"; }
  else if (d.id === "brk-post") { it.end_post = Math.max(t, it.end + 0.05); }
  else if (d.id.startsWith("win-")) {
    const w = (rec().windows || [])[+d.id.slice(4)];
    if (!w) return;
    if (d.side === "l") w.t0 = Math.min(t, w.t1 - 0.05);
    else w.t1 = Math.max(t, w.t0 + 0.05);
  }
  else if (d.id.startsWith("span-")) {
    const k = +d.id.slice(5), sp = it.spans[k];
    if (!sp) return;
    const [lo, hi] = dragBounds(it, sp, d.side);
    if (d.side === "l") sp.t0 = clamp(t, lo, hi);
    else sp.t1 = clamp(t, lo, hi);
    dedupeGroup(it, k);      // pull the neighbour flush against the moved edge
  }
  refreshTags(it);
  renderTimeline(); renderSide(); renderMeta();
});
window.addEventListener("mouseup", () => {
  if (!S.drag) return;
  const wasBounds = /^brk-/.test(S.drag.id);   // episode bounds live in episodes.json
  S.drag = null;
  touch();
  if (wasBounds) saveEpisodes();
});

// Move one edge of spans[k], respecting the no-overlap rule -- the same path a
// drag takes, so the menu can never produce a state a drag would have refused.
function setEdge(k, side, t) {
  const it = inter(), sp = it.spans[k];
  if (!sp) return;
  snapshot();
  const [lo, hi] = dragBounds(it, sp, side);
  if (side === "l") sp.t0 = clamp(t, lo, hi);
  else sp.t1 = clamp(t, lo, hi);
  if (S.settings.user && S.settings.user.name) {
    sp.mod_by = S.settings.user.name;
    sp.mod_at = new Date().toISOString();
  }
  const gone = dedupeGroup(it, k);
  touch();
  if (gone.length) toast("removed " + gone.join(", ") + "  (undo to revert)");
}

// ---------------------------------------------------------------- context menu
// Right-click opens a menu rather than deleting outright -- an accidental
// right-click on the wrong span should cost nothing.
function showMenu(x, y, title, items) {
  const m = $("#menu");
  m.innerHTML = '<div class="hd">' + esc(title) + "</div>"
    + items.map((it, i) => it.sep
        ? '<div class="sep"></div>'
        : '<div class="mi' + (it.danger ? " danger" : "") + '" data-mi="' + i + '">'
          + esc(it.label) + "</div>").join("");
  m.classList.add("on");
  // keep it on screen
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(x, window.innerWidth - r.width - 8) + "px";
  m.style.top = Math.min(y, window.innerHeight - r.height - 8) + "px";
  m.onclick = ev => {
    const mi = ev.target.closest("[data-mi]");
    if (!mi) return;
    hideMenu();
    const chosen = items[+mi.dataset.mi];
    if (chosen && chosen.run) chosen.run();
  };
}
function hideMenu() { const m = $("#menu"); m.classList.remove("on"); m.onclick = null; }
window.addEventListener("mousedown", e => { if (!e.target.closest("#menu")) hideMenu(); }, true);
window.addEventListener("keydown", e => { if (e.key === "Escape" && !REBIND) hideMenu(); });

$("#tl").addEventListener("contextmenu", e => {
  const el = e.target.closest("[data-span-idx], [data-event-idx], [data-open-group], [data-win-idx]");
  if (!el) return;
  e.preventDefault();
  const it = inter();

  if (el.dataset.winIdx !== undefined) {
    const k = +el.dataset.winIdx, w = (rec().windows || [])[k];
    if (!w) return;
    return showMenu(e.clientX, e.clientY,
      w.name + "  " + w.t0.toFixed(2) + "–" + w.t1.toFixed(2) + "s", [
      {label: "Rename…", run: () => {
        const name = prompt("window name:", w.name);
        if (name === null || !name.trim()) return;
        snapshot(); w.name = name.trim(); touch();
      }},
      {label: "Start → playhead", run: () => { snapshot(); w.t0 = Math.min(now(), w.t1 - 0.05); touch(); }},
      {label: "End → playhead", run: () => { snapshot(); w.t1 = Math.max(now(), w.t0 + 0.05); touch(); }},
      {sep: true},
      {label: "Delete window", danger: true, run: () => {
        snapshot(); rec().windows.splice(k, 1); touch();
        toast("deleted window " + w.name + "  (undo to revert)");
      }},
    ]);
  }

  if (el.dataset.openGroup !== undefined) {
    const g = el.dataset.openGroup, o = S.open[g];
    return showMenu(e.clientX, e.clientY, (o ? o.label : "") + " — still open", [
      {label: "Close at playhead", run: () => {
        snapshot();
        if (now() > o.t0) it.spans.push(spanFromOpen(g, o, now()));
        delete S.open[g]; touch();
      }},
      {label: "Discard (record nothing)", danger: true, run: () => {
        snapshot(); delete S.open[g]; touch(); toast("discarded the open span  (undo to revert)");
      }},
    ]);
  }

  if (el.dataset.spanIdx !== undefined) {
    const k = +el.dataset.spanIdx, sp = it.spans[k];
    const items = [
      {label: "Start → segment start", run: () => setEdge(k, "l", it.start)},
      {label: "End → segment end", run: () => setEdge(k, "r", it.end)},
      {label: "Start → playhead", run: () => setEdge(k, "l", now())},
      {label: "End → playhead", run: () => setEdge(k, "r", now())},
    ];
    const r = rec();
    if ((r.actors || []).length) {
      items.push({sep: true});
      for (const a of r.actors)
        if (sp.actor !== a.id)
          items.push({label: "Attribute to " + a.name, run: () => {
            snapshot(); sp.actor = a.id; touch();
          }});
      if (sp.actor)
        items.push({label: "Clear actor", run: () => {
          snapshot(); delete sp.actor; touch();
        }});
    }
    items.push({sep: true});
    items.push({label: "Delete span", danger: true, run: () => {
      snapshot();
      const g = it.spans.splice(k, 1)[0];
      touch();
      toast("deleted " + g.label + " " + g.t0.toFixed(1) + "–" + g.t1.toFixed(1) + "s  (undo to revert)");
    }});
    return showMenu(e.clientX, e.clientY,
      sp.label + "  " + sp.t0.toFixed(2) + "–" + sp.t1.toFixed(2) + "s", items);
  }

  const k = +el.dataset.eventIdx, ev = it.events[k];
  showMenu(e.clientX, e.clientY, ev.label + " @ " + ev.t.toFixed(2) + "s", [
    {label: "Move to playhead", run: () => { snapshot(); ev.t = now(); touch(); }},
    {sep: true},
    {label: "Delete event", danger: true, run: () => {
      snapshot(); it.events.splice(k, 1); touch();
      toast("deleted " + ev.label + "  (undo to revert)");
    }},
  ]);
});

// actor chips: click = set active, right-click = menu
document.addEventListener("click", e => {
  const chip = e.target.closest("#actors .actor");
  if (chip) setActiveActor(chip.dataset.actor === S.activeActor ? null : chip.dataset.actor);
});
document.addEventListener("contextmenu", e => {
  const chip = e.target.closest("#actors .actor");
  if (!chip) return;
  e.preventDefault();
  const r = rec(), a = actorById(r, chip.dataset.actor);
  if (!a) return;
  const items = [
    {label: a.interest ? "Unmark person of interest" : "Mark person of interest ★", run: () => {
      snapshot(); a.interest = !a.interest; touch();
    }},
    {label: "Rename…", run: () => {
      const name = prompt("new name for " + a.name + ":", a.name);
      if (name === null || !name.trim()) return;
      snapshot();
      a.name = name.trim();
      a.initials = actorInitials(a.name);
      a.source = "manual";        // edited by hand -> record is no longer "merely seeded"
      touch();
    }},
  ];
  if (a.source === "manual")
    items.push({label: "Remove actor", danger: true, run: () => {
      snapshot();
      r.actors = r.actors.filter(x => x.id !== a.id);
      if (r.active_actor === a.id) { r.active_actor = null; S.activeActor = null; }
      touch();
    }});
  showMenu(e.clientX, e.clientY, a.name, items);
});

// ---------------------------------------------------------------- actions
const ACT = {
  prev: () => loadItem(S.i - 1),
  next: () => loadItem(S.i + 1),
  play: () => { v.paused ? v.play() : v.pause(); },
  // Park the playhead exactly on a bound. A label keypress stamps at the
  // playhead, so `goend` then Shift+<key> closes a span precisely on the end
  // with no aiming and no snapping involved.
  gostart: () => { seekEp(inter().start); },
  goend: () => { seekEp(inter().end); },
  gopost: () => { const it = inter(); if (it.end_post != null) seekEp(it.end_post); },
  // The keys obey the ordering a drag enforces (start < end <= post end): an
  // inverted window draws as nothing and exports as zero coded seconds.
  setstart: () => {
    const it = inter(), t = now();
    if (it.end != null && t >= it.end - 0.05) {
      toast("the start has to come before the end (" + fmt(it.end) + ") — move the end first");
      return;
    }
    snapshot(); it.start = t; it.start_edited = true; it.start_src = "manual"; touch(); saveEpisodes();
  },
  setend: () => {
    const it = inter(), t = now();
    if (it.start != null && t <= it.start + 0.05) {
      toast("the end has to come after the start (" + fmt(it.start) + ") — move the start first");
      return;
    }
    if (it.end_post != null && t > it.end_post) {
      toast("the end has to stay before the post-window end (" + fmt(it.end_post) + ") — move that first");
      return;
    }
    snapshot(); it.end = t; it.end_edited = true; it.end_src = "manual"; touch(); saveEpisodes();
  },
  setpost:  () => { snapshot(); const it = inter(); it.end_post = Math.max(now(), it.end + 0.05); touch(); saveEpisodes(); },
  reset: () => {
    snapshot();
    const ep = row(), it = inter();
    const lb = S.loadedBounds || {t0: epAxis().t0, t1: epAxisEnd()};
    ep.t0 = lb.t0;
    ep.t1 = lb.t1 != null ? lb.t1 : epAxisEnd();
    it.start_edited = it.end_edited = false;
    touch(); saveEpisodes(); toast("window reset");
  },
  // A named analysis window: a labelled interval the export summarizes
  // separately (the implicit `full` window always exists).
  addwindow: () => {
    const name = prompt("window name (e.g. Window A):", "");
    if (name === null || !name.trim()) return;
    snapshot();
    const r = rec(), t = now();
    r.windows = r.windows || [];
    // ids are export keys (window_id): number past the highest one in use,
    // so deleting w1 and adding another never yields a second "w2"
    const used = r.windows.map(w => +String(w.id || "").slice(1)).filter(isFinite);
    r.windows.push({id: "w" + (Math.max(0, ...used) + 1), name: name.trim(),
                    t0: t, t1: Math.min(t + 30, epAxisEnd())});
    touch(); toast("window '" + name.trim() + "' added at playhead — drag its edges");
  },
  skip: () => {
    const why = prompt("skip / flag this episode — reason:", rec().note || "");
    if (why === null) return;
    snapshot(); const r = rec(); r.note = why; r.status = "skipped"; touch();
  },
  done: () => { snapshot(); closeOpenSpans(now()); rec().status = "done"; touch(); toast("done"); ACT.next(); },
  // Flagging is independent of status: an episode can be finished and still
  // worth a second look, so this toggles its own field.
  flag: () => {
    snapshot();
    const r = rec();
    r.flagged = !r.flagged;
    touch();
    toast(r.flagged ? "flagged for review" : "flag cleared");
  },
  addlabel: () => addLabelModal(),
  help: () => helpModal(),
  exporter: () => exportProject(),
  home: () => leaveTo(() => ({redirect: "/"})),
  addactor: () => addActorModal(),
  save: () => { save(true); },
  view: () => { if (typeof toggleView === "function") toggleView(); },
  undo: () => {
    if (!S.undo.length) { toast("nothing to undo"); return; }
    const st = JSON.parse(S.undo.pop());
    const ep = row();
    S.ann.episodes[ep.episode_id] = st.o;
    S.open = st.open;
    if (st.ep) { ep.t0 = st.ep.t0; ep.t1 = st.ep.t1; ep.t1_post = st.ep.t1_post; saveEpisodes(); }
    S.activeActor = (st.o && st.o.active_actor) || null;
    save(); render(); toast("undo");
  },
};
document.addEventListener("click", e => {
  const b = e.target.closest("[data-act]");
  if (b && ACT[b.dataset.act]) { ACT[b.dataset.act](); }
});

// A control that has done its job must hand the keyboard back. A clicked
// button keeps focus, so the next Enter (and, in Firefox, Space) pressed it
// again -- "done" twice marks two episodes; a dropdown, checkbox or slider
// keeps focus too, and the key handler ignores every key typed into a form
// control, so coding keys went dead until the page was clicked.
document.addEventListener("click", e => {
  const b = e.target.closest("button");
  if (b && !b.closest("#modal")) b.blur();
});
document.addEventListener("change", e => {
  const el = e.target;
  if (el.closest && !el.closest("#modal")
      && (el.tagName === "SELECT" || el.type === "checkbox")) el.blur();
});
document.addEventListener("mouseup", e => {
  if (e.target.type === "range") e.target.blur();
});

// ---------------------------------------------------------------- add-label modal
const PALETTE = ["#4C78A8", "#F58518", "#54A24B", "#E45756", "#72B7B2",
                 "#B279A2", "#FF9DA6", "#9D755D", "#EECA3B", "#BAB0AC"];
const keyCount = () => S.codebook.groups.reduce((n, g) => n + g.labels.length, 0);

function closeModal() {
  $("#modal").classList.remove("on");
  $("#mbox").classList.remove("wide");
  delete $("#modal").dataset.esc;
}
// Informational modals (help, export) close on Esc or a click on the backdrop;
// form modals keep their own explicit cancel so a stray key loses nothing.
window.addEventListener("keydown", e => {
  if (e.key === "Escape" && $("#modal").dataset.esc) { closeModal(); e.stopPropagation(); }
}, true);
$("#modal").addEventListener("click", e => {
  if (e.target === $("#modal") && $("#modal").dataset.esc) closeModal();
});

// One dialog adds everything the codebook can hold: a span or point label, a
// subcode (under a label, or under a first-level subcode), or an episode
// label. The change is built on a COPY and committed only when the whole
// codebook still validates, so a refused addition leaves nothing behind.
function addLabelModal() {
  const parents = [];          // what a subcode can go under
  for (const g of timeGroups())
    for (const l of g.labels) {
      if (l.kind === "point") continue;
      parents.push({g: g.name, l: l.name, c: null, text: g.name + " / " + l.name});
      for (const c of l.children || [])
        parents.push({g: g.name, l: l.name, c: c.name,
                      text: g.name + " / " + l.name + " ▸ " + c.name});
    }
  $("#mbox").innerHTML =
    '<b>add to the codebook</b>'
    + '<label>what are you adding?</label><select id="m_kind">'
    + '<option value="span">label &mdash; span (has duration)</option>'
    + '<option value="point">label &mdash; point (one instant)</option>'
    + '<option value="sub"' + (parents.length ? "" : " disabled")
    + '>subcode &mdash; refines a span label (two levels deep at most)</option>'
    + '<option value="episode">episode label &mdash; one answer for the whole episode</option>'
    + '</select>'
    + '<label>name</label><input id="m_name">'
    + '<div id="m_row_group"><label id="m_group_l"></label>'
    + '<input id="m_group" list="m_groups"><datalist id="m_groups"></datalist></div>'
    + '<div id="m_row_under"><label>under (the label, or the subcode, it refines)</label>'
    + '<select id="m_under">' + parents.map((x, n) =>
        '<option value="' + n + '">' + esc(x.text) + '</option>').join("") + '</select></div>'
    + '<div id="m_row_key"><label id="m_key_l"></label><input id="m_key" maxlength="1"></div>'
    + '<div class="row"><button id="m_cancel">cancel</button><button id="m_ok">add</button></div>';
  const shape = () => {
    const kind = $("#m_kind").value;
    const isSub = kind === "sub", isEp = kind === "episode";
    $("#m_row_group").style.display = isSub ? "none" : "";
    $("#m_row_under").style.display = isSub ? "" : "none";
    $("#m_row_key").style.display = isEp ? "none" : "";
    const names = (isEp ? episodeGroups() : timeGroups()).map(g => g.name);
    $("#m_groups").innerHTML = names.map(g => '<option value="' + esc(g) + '">').join("");
    $("#m_group").value = names[0] || "";
    $("#m_group_l").textContent = isEp
      ? "episode group (existing, or type a new one)"
      : "group (existing, or type a new one for an independent track)";
    $("#m_key_l").textContent = isSub
      ? "key (one character; live only inside its parent span, so digits are fine)"
      : "key (one character, must be unused)";
  };
  $("#m_kind").onchange = shape;
  shape();
  $("#modal").classList.add("on");
  $("#m_name").focus();
  $("#m_cancel").onclick = closeModal;
  $("#m_ok").onclick = () => {
    const kind = $("#m_kind").value;
    const name = $("#m_name").value.trim();
    const key = $("#m_key").value.trim().toLowerCase();
    if (!name) { toast("give it a name"); return; }
    const cb = JSON.parse(JSON.stringify(S.codebook));
    const sameName = (list, n) => list.some(x => x.name.toLowerCase() === n.toLowerCase());
    let msg;
    if (kind === "sub") {
      const at = parents[+$("#m_under").value];
      if (!at) { toast("add a span label first — a subcode refines one"); return; }
      if (!key) { toast("a subcode needs a key"); return; }
      const kerr = validateKey(key, {kind: "sub", toolkeys: TOOLKEYS, keymap: S.keymap});
      if (kerr) { toast(kerr); return; }
      const l = cb.groups.find(g => g.name === at.g).labels.find(x => x.name === at.l);
      const host = at.c ? l.children.find(c => c.name === at.c) : l;
      host.children = host.children || [];
      host.children.push({key: key, name: name});
      msg = "added subcode '" + name + "' under " + at.text + " on key " + key;
    } else {
      const gname = $("#m_group").value.trim();
      if (!gname) { toast("name the group it belongs to"); return; }
      const isEp = kind === "episode";
      // groups match case-insensitively: typing "group a" means the existing
      // "Group A", never a second near-identical group
      let g = cb.groups.find(x => x.name.toLowerCase() === gname.toLowerCase());
      if (g && (g.scope === "episode") !== isEp) {
        toast("'" + g.name + "' is " + (isEp ? "a timeline group" : "an episode group")
          + " — pick another group, or type a new name");
        return;
      }
      if (!g) {
        g = {name: gname, exclusive: true, labels: []};
        if (isEp) g.scope = "episode";
        cb.groups.push(g);
      }
      if (sameName(g.labels, name)) { toast("'" + g.name + "' already has a label '" + name + "'"); return; }
      if (isEp) {
        g.labels.push({name: name});
        msg = "added episode label '" + name + "' to " + g.name
          + " — click its row under EPISODE LABELS to set it";
      } else {
        if (!key) { toast("a label needs a key"); return; }
        const kerr = validateKey(key, {kind: "label", selfRef: null,
                                       toolkeys: TOOLKEYS, keymap: S.keymap, fixed: FIXED_KEYS});
        if (kerr) { toast(kerr); return; }
        g.labels.push({key: key, name: name, kind: kind,
                       color: PALETTE[keyCount() % PALETTE.length]});
        msg = "added '" + name + "' on key " + key;
      }
    }
    const herr = validateHierarchy(cb);
    if (herr) { toast(herr); return; }
    S.codebook.groups = cb.groups;
    buildKeymap();
    fetch("/api/codebook", {
      method: "POST", headers: apiHeaders(),
      body: JSON.stringify(S.codebook),
    }).then(r => r.ok ? null : r.text().then(t =>
        toast("codebook NOT saved: " + t.replace(/<[^>]*>/g, " ").trim().slice(0, 160))))
      .catch(() => toast("codebook save failed"));
    closeModal();
    refreshTags(inter());
    render();
    toast(msg);
  };
}

// ---------------------------------------------------------------- help
// What things are, every key, and the way back into the tutorial. Opened by
// the nav's "? help" pill or the ? key, in either view.
function helpModal() {
  const kf = act => { const k = keyFor(act); return k ? esc(k) : "&mdash;"; };
  const row = (k, text) => '<div class="krow"><kbd>' + k + '</kbd><span>' + text + '</span></div>';
  const def = (term, text) => '<p><b>' + term + '</b> &mdash; ' + text + '</p>';
  $("#mbox").classList.add("wide");
  $("#mbox").innerHTML =
    '<b>help</b>'
    + '<div class="helpcols"><div>'
    + '<h2>what things are</h2>'
    + def("episode", "one interaction you want to analyse. It can be a slice of a "
        + "long recording, or several recordings (two cameras, audio, a transcript) "
        + "lined up on one timeline. Build and clean them in the <i>episodes</i> view.")
    + def("label (span / point)", "a behavior you mark on the timeline: a span has a "
        + "start and an end, a point is one instant. Labels in the same group "
        + "replace each other; different groups overlap freely.")
    + def("subcode", "a refinement of a span label, up to two levels "
        + "(label &#9656; subcode &#9656; sub-subcode). Its key works only while the "
        + "playhead is inside a span of its parent. &#8635; next to a label replays "
        + "every such span for a second pass.")
    + def("verdict", "one summary answer per group for the whole episode. Filled in "
        + "automatically with the label that got the most time; press the group&#39;s "
        + "digit or click its row to override.")
    + def("episode label", "a label for the whole episode with no timing (it never "
        + "appears on the timeline). Press its group&#39;s digit or click its row under "
        + "EPISODE LABELS. Add one with <i>+ add label</i> &#9656; episode label.")
    + def("window", "a named stretch of an episode that gets its own row in the "
        + "export, next to the row for the full episode.")
    + '<h2>export</h2>'
    + '<p>The <i>export</i> button (top right) writes the CSV files into this '
    + 'project&#39;s results folder and shows where. From a terminal, the same for '
    + 'this project is:</p><p><code>' + esc(CFG.export_command || "python3 scripts/export_coding.py")
    + '</code></p><p>Add <code>--out /path/to/folder</code> to write them anywhere else.</p>'
    + '</div><div>'
    + '<h2>coder keys</h2>'
    + row("space", "play / pause")
    + row("&larr; &rarr;", "seek (shift = fine) &middot; <kbd>,</kbd> <kbd>.</kbd> one frame")
    + row("key", "a label&#39;s key starts a span; the same key again ends it")
    + row("shift+key", "close that label&#39;s group without starting another")
    + row("1-9", "cycle a verdict / an episode label")
    + row(kf("undo"), "undo")
    + row(kf("addwindow"), "add an analysis window at the playhead")
    + row(kf("addlabel"), "add a label, subcode or episode label")
    + row(kf("done"), "mark the episode done and go to the next")
    + row(kf("prev") + " " + kf("next"), "previous / next episode")
    + row(kf("view"), "switch between coder and episodes view")
    + row("` &nbsp;~", "next camera &middot; side-by-side grid")
    + '<h2>review mode (&#8635;)</h2>'
    + row("key", "a subcode key assigns it and moves on")
    + row("&#9166;", "next span without assigning")
    + row("&#9003;", "previous span")
    + row("space", "replay this span")
    + row("esc", "exit review (or the exit button on the bar)")
    + '<h2>episodes view</h2>'
    + row("n", "new episode at the playhead")
    + row("a &nbsp;x", "accept / reject a suggested episode (marked ? suggested)")
    + row("m", "bookmark: mark the same instant in two sources to align them")
    + row("&larr; &rarr;", "nudge the selected lane")
    + '<p class="dim">Every tool key can be changed under controls &#9656; keys.</p>'
    + '</div></div>'
    + '<div class="row"><button id="m_tourhere">replay the guided tour here</button>'
    + '<button id="m_tournew">new tutorial project</button>'
    + '<button id="m_close">close</button></div>';
  $("#modal").dataset.esc = "1";
  $("#modal").classList.add("on");
  $("#m_close").onclick = closeModal;
  $("#m_tourhere").onclick = () => {
    closeModal();
    if (S.review) exitReview();
    if (S.view !== "coder" && typeof toggleView === "function") toggleView("coder");
    if (window.startTour) startTour(true);
  };
  $("#m_tournew").onclick = () => leaveTo(() =>
    fetch("/api/tutorial", {method: "POST"})
      .then(r => r.ok ? r.json() : r.text().then(t => Promise.reject(t))));
}

// ---------------------------------------------------------------- export
// Runs scripts/export_coding.py on the server for THIS project and channel,
// after flushing pending edits, and shows where the files landed.
function exportProject() {
  const flushed = S.dirty ? save(true) : null;
  toast("exporting…");
  Promise.resolve(flushed).catch(() => {})
    .then(() => fetch("/api/export", {method: "POST", headers: apiHeaders(), body: "{}"}))
    .then(r => r.ok ? r.json() : r.text().then(t =>
      Promise.reject(t.replace(/<[^>]*>/g, " ").trim().slice(0, 300))))
    .then(d => {
      $("#mbox").classList.add("wide");
      $("#mbox").innerHTML =
        '<b>exported</b>'
        + '<p>The CSV files are in this folder:</p>'
        + '<p><code>' + esc(d.folder) + '</code></p>'
        + '<pre class="exlog">' + esc((d.log || []).join("\n")) + '</pre>'
        + '<p><b>episode_summary.csv</b> is the one for analysis: one row per '
        + 'episode and per window. Exporting again overwrites these files.</p>'
        + '<p class="dim">To write them somewhere else, run this in a terminal '
        + 'in the tool&#39;s folder (Windows: <code>run_windows.bat scripts\\export_coding.py</code> '
        + 'with the same options):</p>'
        + '<p><code>' + esc(d.command) + ' --out /path/to/folder</code></p>'
        + '<div class="row"><button id="m_close">close</button></div>';
      $("#modal").dataset.esc = "1";
      $("#modal").classList.add("on");
      $("#m_close").onclick = closeModal;
    })
    .catch(err => toast("export failed: " + String(err).slice(0, 200)));
}
