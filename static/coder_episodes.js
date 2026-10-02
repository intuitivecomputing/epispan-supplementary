// The episodes view: nav strip, source inventory, episode list with exception
// filtering, and the detail editor (alignment lanes, drag-to-nudge offsets,
// bookmark sync, flags, creation and splitting). The <video> element is shared
// with the coder view and re-parented on view switches.
// Globals: S, CFG, $, esc, fmt, fmtShort, clamp, v, loadItem, loadFocusedMedia,
// toast, showMenu, saveEpisodes, save, snapshot, render, seekEp, setRate,
// and the pure functions in episode_logic.js / coder_logic.js.
"use strict";

// ---------------------------------------------------------------- view switch
function toggleView(which) {
  const to = which || (S.view === "coder" ? "episodes" : "coder");
  if (to === S.view) { renderNav(); if (to === "episodes") renderEpisodesView(); return; }
  teardownSlaves();          // the grid belongs to one view's container at a time
  S.view = to;
  document.body.classList.toggle("view-episodes", to === "episodes");
  if (to === "episodes") {
    // remember where the coder was, then hand the player to the editor
    S.coderReturn = {srcId: S.focusMap && S.focusMap.source_id,
                     epT: srcToEp(v.currentTime, focusedMapping()),
                     paused: v.paused};
    if (S.epSel == null || !S.eps[S.epSel]) S.epSel = S.i;
    const slot = $("#ep-player-slot");
    if (slot) slot.appendChild(v);
    v.pause();
    epFocusPrimary();
    renderEpisodesView();
  } else {
    $("#vwrap").insertBefore(v, $("#vwrap").firstChild);
    if (S.coderStale) {
      // the episode the coder had open was deleted or rejected over here:
      // open its neighbour properly (a fresh record, undo stack and player)
      // instead of showing it with the old one's state
      S.coderStale = false;
      S.open = {};
      loadItem(S.i);
    } else {
      const back = S.coderReturn || {};
      const ep = row();
      const m = (ep.sources || []).find(x => x.source_id === back.srcId) || primaryMapping(ep);
      if (m && m.offset != null) {
        S.pendingSeek = back.epT != null ? back.epT : null;
        loadFocusedMedia(m, false);
      }
      render();
    }
  }
  renderNav();
}

function navCounts() {
  let exc = 0, flagged = 0, done = 0;
  for (const ep of S.eps) {
    if (episodeExceptions(ep, S.srcById, CFG).length) exc++;
    const r = S.ann.episodes[ep.episode_id];
    if (r && r.flagged) flagged++;
    if (r && r.status === "done") done++;
  }
  return {exc: exc, flagged: flagged, done: done};
}

function renderNav() {
  // "dataset" is only the placeholder name episodes.json gets when it is
  // first built; the project's own id is what the user knows it by
  const ds = (S.episodes.dataset && S.episodes.dataset.name) || "";
  const name = (ds && ds !== "dataset" ? ds : "")
    || (CFG.project_id && CFG.project_id !== "default" ? CFG.project_id : "")
    || CFG.project || "default project";
  $("#nav-name").textContent = "project: " + name + " ▾";
  $("#nav-name").title = "switch to another project, or start a new one";
  for (const p of document.querySelectorAll("#nav .navpill"))
    p.classList.toggle("cur", p.dataset.view === S.view);
  const c = navCounts();
  $("#nav-counts").innerHTML =
    '<span>' + c.done + ' / ' + S.eps.length + ' done</span>'
    + (c.flagged ? '<span class="warn">&#9873; ' + c.flagged + '</span>' : "")
    + (c.exc ? '<span class="warn" data-view="episodes" title="episodes with exceptions">&#9888; '
       + c.exc + '</span>' : "");
}

document.addEventListener("click", e => {
  const nm = e.target.closest("#nav-name");
  if (nm) { projectMenu(e.clientX, e.clientY); return; }
  const p = e.target.closest("#nav [data-view], #nav-counts [data-view]");
  if (p) toggleView(p.dataset.view);
});

// ---------------------------------------------------------------- projects
// The nav name is a menu: switch project, new project, tutorial, home page.
// Before leaving, pending work is FLUSHED and the unload autosave disarmed —
// a dirty page must never save into the project the server switches to (the
// server also refuses cross-project writes via the X-EpiSpan-Project header).
function leaveTo(request) {
  const flushed = [];
  if (S.dirty) flushed.push(save(true));
  flushed.push(saveEpisodes(true));
  Promise.all(flushed.filter(Boolean)).catch(() => {}).then(request)
    .then(d => {
      S.booted = false;               // disarm the beforeunload flush
      S.dirty = false;
      location.href = (d && d.redirect) || "/";
    })
    .catch(err => toast("could not switch: " + String(err).slice(0, 120)));
}

function projectMenu(x, y) {
  fetch("/api/projects").then(r => r.json()).then(d => {
    const items = [{label: "⌂ home page", run: () => leaveTo(() => ({redirect: "/"}))}];
    items.push({sep: true});
    for (const p of d.projects)
      items.push({label: (p.current ? "● " : " ") + p.name
                    + "  ·  " + p.coded + " coded",
        run: p.current ? () => {} : () => leaveTo(() =>
          fetch("/api/project/open", {method: "POST", headers: apiHeaders(),
            body: JSON.stringify({id: p.id})})
          .then(r => r.ok ? r.json() : r.text().then(t => Promise.reject(t)))),
      });
    items.push({sep: true});
    items.push({label: "new project…", run: () => leaveTo(() => ({redirect: "/"}))});
    items.push({label: "run the tutorial", run: () => leaveTo(() =>
      fetch("/api/tutorial", {method: "POST"})
        .then(r => r.ok ? r.json() : r.text().then(t => Promise.reject(t))))});
    showMenu(x, y, "projects", items);
  }).catch(() => toast("could not reach the server"));
}

// ---------------------------------------------------------------- detail focus
// Which mapped source the editor's player is showing. An unaligned source
// (offset null) auditions in its own LOCAL time via a temporary offset-0 view.
function epSel() { return S.eps[S.epSel != null ? S.epSel : S.i] || null; }

function epFocus(mapping) {
  const ep = epSel();
  if (!ep || !mapping) return;
  const local = mapping.offset == null;
  S.detailLocal = local;
  const view = local ? {source_id: mapping.source_id, offset: 0} : mapping;
  S.pendingSeek = local ? 0 : clamp(ep.t0 || 0, ep.t0 || 0, ep.t1 || 1e9);
  loadFocusedMedia(view, false);
  renderLanes();
  if (S.grid) rebuildSlaves();
}

function epFocusPrimary() {
  const ep = epSel();
  if (ep) epFocus(primaryMapping(ep) || (ep.sources || [])[0]);
}

// ---------------------------------------------------------------- rendering
function renderEpisodesView() {
  renderSrcPanel();
  renderEpList();
  renderEpDetail();
  renderEpSide();
}

function claimsBySource() {
  const claims = {};
  for (const ep of S.eps)
    for (const m of ep.sources || [])
      (claims[m.source_id] = claims[m.source_id] || []).push(ep.episode_id);
  return claims;
}

function renderSrcPanel() {
  const claims = claimsBySource();
  $("#srcpanel").innerHTML = "<h2>sources</h2>" + S.sources.map(s =>
    '<div class="src-row" data-srcrow="' + esc(s.source_id) + '">'
    + '<span class="src-kind">' + srcGlyph(s) + '</span>'
    + '<span class="nm" title="' + esc(s.path) + '\nright-click for actions">' + esc(s.source_id) + '</span>'
    + (s.duration != null ? '<span class="dim">' + fmtShort(s.duration) + '</span>' : "")
    + ((claims[s.source_id] || []).length
        ? '<span class="dim">' + claims[s.source_id].length + ' ep</span>'
        : '<span class="pill warn">unused</span>')
    + '</div>').join("")
    + renderEntityReview();
}

// ---- entity review --------------------------------------------------------
// Candidates come from plug-ins (scripts/suggest_entities.py is the built-in
// reference: actor-name matching across episodes; face/speaker clustering
// tools write the same results/entities.json). Humans decide here; accepting
// records merged_into on the losing entity, nothing is deleted.
function entityLabel(eid) {
  const e = (S.entities.entities || []).find(x => x.entity_id === eid);
  return e ? esc(e.name || eid) + ' <span class="dim">(' + esc(e.episode_id || "") + ')</span>'
           : esc(eid);
}

function renderEntityReview() {
  const pending = pendingEntityCandidates(S.entities);
  const decided = (S.entities.candidates || []).length - pending.length;
  if (!pending.length && !decided) return "";
  return "<h2>entities</h2>"
    + (pending.length
        ? pending.slice(0, 30).map(c =>
            '<div class="sug-row" data-cand="' + esc(c.id) + '">'
            + '<span class="nm" title="' + esc(c.note || "") + '">'
            + entityLabel(c.a) + ' ≈ ' + entityLabel(c.b)
            + ' <span class="dim">' + esc(c.method || "")
            + (c.score != null ? " " + (+c.score).toFixed(2) : "") + '</span></span>'
            + '<button data-entact="accept" title="same entity">&#10003;</button>'
            + '<button data-entact="reject" title="different">&#10007;</button>'
            + '</div>').join("")
          + (pending.length > 30
              ? '<div class="dim">…and ' + (pending.length - 30) + ' more</div>' : "")
        : "")
    + '<div class="dim" style="padding:2px 0">' + pending.length + ' pending · '
    + decided + ' decided</div>';
}

function saveEntities() {
  fetch("/api/entities", {
    method: "POST", headers: apiHeaders(),
    body: JSON.stringify(S.entities),
  }).then(r => {
    if (!r.ok) r.text().then(t => toast("entities save failed: "
      + (t || r.status).toString().slice(0, 120)));
  }).catch(() => toast("entities save failed — server unreachable"));
}

function renderEpList() {
  const filt = S.epFilter || "all";
  const rows = [];
  S.eps.forEach((ep, i) => {
    const exc = episodeExceptions(ep, S.srcById, CFG);
    const r = S.ann.episodes[ep.episode_id];
    if (filt === "exceptions" && !exc.length) return;
    if (filt === "flagged" && !(r && r.flagged)) return;
    if (filt === "unaligned" && !(ep.sources || []).some(m => m.offset == null)) return;
    const st = r ? r.status : "new";
    const mark = st === "done" ? "&#10003;" : st === "in_progress" ? "&#9679;" : "";
    rows.push('<div class="ep-row' + (i === S.epSel ? " cur" : "") + '" data-ep="' + i + '">'
      + '<span class="idx">' + (i + 1) + '</span>'
      + (ep.review ? '<span class="pill warn" title="machine-suggested — accept or reject in the panel">?</span>' : "")
      + '<span class="nm">' + esc(ep.name || ep.episode_id) + '</span>'
      + '<span class="dim">' + (ep.sources || []).map(m => esc(m.source_id)
          + (m.role === "primary" ? "★" : "")).join(" + ") + '</span>'
      + (ep.t0 != null && ep.t1 != null
          ? '<span class="dim">' + fmtShort(ep.t1 - ep.t0) + '</span>' : "")
      + (exc.length ? '<span class="pill warn" title="' + esc(exc.join("\n"))
          + '">&#9888; ' + exc.length + '</span>' : "")
      + '<span class="st">' + mark + '</span></div>');
  });
  $("#eplist").innerHTML = '<div id="eplist-head"><h2 style="margin:0">episodes</h2>'
    + '<select id="epfilter">'
    + ["all", "exceptions", "flagged", "unaligned"].map(f =>
        '<option value="' + f + '"' + (f === filt ? " selected" : "") + '>' + f + '</option>').join("")
    + '</select>'
    + '<button data-epact="new" title="new episode on the detail source at the playhead (n)">+ episode</button>'
    + '</div>' + (rows.join("") || '<div class="dim" style="padding:8px">no episodes match this filter</div>');
}

// ---- lanes ----------------------------------------------------------------
function laneExtent(ep) {
  let lo = ep.t0 != null ? ep.t0 : 0;
  let hi = ep.t1 != null ? ep.t1 : lo + 60;
  for (const m of ep.sources || []) {
    const cov = sourceCoverage(m, S.srcById[m.source_id]);
    if (cov) { lo = Math.min(lo, cov[0]); hi = Math.max(hi, cov[1]); }
  }
  const pad = Math.max(1, (hi - lo) * 0.02);
  return {t0: lo - pad, t1: hi + pad};
}

// The visible window: the full extent, or the wheel/button zoom into it.
// Zooming also makes drag-nudges finer (pixels map to fewer seconds).
function laneAxis(ep) {
  return S.laneZoom || laneExtent(ep);
}

function laneZoomBy(factor, aroundT) {
  const ep = epSel();
  if (!ep) return;
  const full = laneExtent(ep);
  const ax = laneAxis(ep);
  const span = (ax.t1 - ax.t0) * factor;
  if (span >= full.t1 - full.t0) { S.laneZoom = null; renderLanes(); return; }
  const at = aroundT != null ? aroundT : (ax.t0 + ax.t1) / 2;
  const frac = (at - ax.t0) / (ax.t1 - ax.t0);
  let t0 = at - span * Math.max(0, Math.min(1, frac));
  t0 = Math.max(full.t0, Math.min(t0, full.t1 - Math.max(span, 0.5)));
  S.laneZoom = {t0: t0, t1: t0 + Math.max(span, 0.5)};
  renderLanes();
}

// A readable tick spacing: ~6-12 labeled ticks across the visible window.
function laneTickStep(span) {
  for (const s of [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800])
    if (span / s <= 12) return s;
  return 3600;
}

const pctLane = (t, ax) => (100 * (t - ax.t0) / ((ax.t1 - ax.t0) || 1)) + "%";
const pctLaneW = (dt, ax) => (100 * dt / ((ax.t1 - ax.t0) || 1)) + "%";

function renderEpDetail() {
  const ep = epSel();
  const el = $("#epdetail");
  if (!ep) { el.innerHTML = '<div class="dim">no episode selected</div>'; return; }
  el.innerHTML =
    '<div id="ep-player-slot"></div>'
    + '<div id="ep-transport">'
    + '<button data-epact="play">space</button>'
    + '<span id="ep-clock" class="dim">&mdash;</span>'
    + '<button data-epact="anchor" title="bookmark sync: mark the same instant in two sources (m)">&#9875; anchor</button>'
    + '<button data-epact="attach">+ attach source</button>'
    + '<button data-epact="grid" title="side-by-side players, up to 4 aligned videos (~)">&#8862; grid</button>'
    + '<span style="display:inline-flex;gap:2px;margin-left:4px">'
    + '<button data-epact="zoomin" title="zoom the lanes in — the mouse wheel over the lanes also zooms, around the cursor">+</button>'
    + '<button data-epact="zoomout" title="zoom the lanes out">&minus;</button>'
    + '<button data-epact="zoomfit" title="fit everything back in view">fit</button></span>'
    + '<span class="dim" style="margin-left:auto">click a lane = seek &middot; drag = nudge offset (shift snaps) &middot; wheel = zoom &middot; n = new episode at playhead</span>'
    + '</div>'
    + '<div id="lanes"></div>';
  const slot = $("#ep-player-slot");
  if (S.view === "episodes" && v.parentElement !== slot) slot.appendChild(v);
  renderLanes();
  if (S.grid) rebuildSlaves();      // renderEpDetail rebuilt the player slot
}

function renderLanes() {
  const ep = epSel();
  const box = $("#lanes");
  if (!ep || !box) return;
  const ax = laneAxis(ep);
  const parts = [];

  // time ruler: labeled second ticks, so offsets and drags have a unit
  const step = laneTickStep(ax.t1 - ax.t0);
  const fmtTick = t => step >= 60 ? fmt(t)
    : (step < 1 ? t.toFixed(1) : Math.round(t)) + "s";
  const ticks = [];
  for (let t = Math.ceil(ax.t0 / step) * step; t <= ax.t1 + 1e-9; t += step) {
    // a label centred on a tick at the very edge would be cut in half (and
    // "-30s" cut to "30s" reads as a different time): keep the mark, drop the text
    const at = parseFloat(pctLane(t, ax));
    ticks.push('<span class="tick" style="left:' + pctLane(t, ax) + '">'
      + '<i></i>' + (at < 4 || at > 96 ? "" : fmtTick(t)) + '</span>');
  }
  // no "time" caption: it sat on top of the first tick labels, and the ticks
  // carry their own unit
  parts.push('<div class="lane ticks"><span class="tlab">'
    + (S.laneZoom ? "⌕ zoomed" : "") + '</span>' + ticks.join("") + '</div>');

  // episode ruler with bounds bracket
  parts.push('<div class="lane ruler"><span class="tlab">episode</span>'
    + '<div class="lane-ep" style="left:' + pctLane(ep.t0 || 0, ax) + ';width:'
    + pctLaneW((ep.t1 || 0) - (ep.t0 || 0), ax) + '"></div>'
    + coverageGaps(ep.t0, ep.t1, ep.sources, S.srcById).map(([a, b]) =>
        '<div class="lane-gap" style="left:' + pctLane(a, ax) + ';width:'
        + pctLaneW(b - a, ax) + '" title="no video covers '
        + a.toFixed(1) + '–' + b.toFixed(1) + 's"></div>').join("")
    + '</div>');

  for (const m of ep.sources || []) {
    const s = S.srcById[m.source_id] || {};
    const cov = sourceCoverage(m, s);
    const un = m.offset == null;
    const sel = S.laneSel === m.source_id;
    const focused = S.focusMap && S.focusMap.source_id === m.source_id;
    const sync = m.sync || {};
    const syncPill = un ? '<span class="pill bad">unaligned</span>'
      : '<span class="pill' + (sync.method === "bookmark" ? " ok" : "")
        + '">' + (m.offset >= 0 ? "+" : "") + (+m.offset).toFixed(2) + "s · "
        + (sync.method || "assumed")
        + (sync.confidence != null ? " (r=" + (+sync.confidence).toFixed(1) + ")" : "")
        + (sync.drift ? " · drift " + (sync.drift * 60000).toFixed(0) + "ms/min" : "")
        + '</span>';
    parts.push('<div class="lane' + (sel ? " sel" : "") + (focused ? " focus" : "")
      + '" data-lane="' + esc(m.source_id) + '">'
      + '<span class="tlab">' + (m.role === "primary" ? "★ " : "") + esc(m.source_id)
      + ((s.type || "video") === "audio" ? " ♪" : "") + '</span>'
      + (cov ? '<div class="lane-block' + (un ? " un" : "") + '" style="left:'
          + pctLane(cov[0], ax) + ';width:' + pctLaneW(cov[1] - cov[0], ax)
          + '" title="' + esc(s.path) + '\ndrag to nudge the offset; right-click for actions"></div>'
        : '<div class="lane-block un" style="left:' + pctLane(un ? ax.t0 + 1 : 0, ax)
          + ';width:20%" title="unknown extent"></div>')
      + ((sync.mark_ep != null && !un)
          ? '<span class="anchor" style="left:' + pctLane(sync.mark_ep, ax) + '" title="sync anchor">&#9875;</span>' : "")
      + '<span class="lane-info">' + syncPill + '</span>'
      + '</div>');
  }
  parts.push('<div id="ep-ph"></div>');
  box.innerHTML = parts.join("");
  box.dataset.ax0 = laneAxis(ep).t0;
  box.dataset.ax1 = laneAxis(ep).t1;
}

// per-frame: the lane playhead + clock, driven from syncTick (coder_media.js)
function epSyncTick(te) {
  if (S.view !== "episodes") return;
  const ph = $("#ep-ph"), box = $("#lanes"), ep = epSel();
  if (!ph || !box || !ep) return;
  const ax = {t0: +box.dataset.ax0, t1: +box.dataset.ax1};
  const t = S.detailLocal ? v.currentTime : te;
  ph.style.left = pctLane(S.detailLocal ? NaN : te, ax);
  ph.style.display = S.detailLocal ? "none" : "";
  const ck = $("#ep-clock");
  if (ck) ck.textContent = (S.detailLocal ? "local " + fmt(v.currentTime)
                                          : "ep " + fmt(te))
                         + (S.anchor ? "   [anchor step " + (S.anchor.stage + 1) + "/2]" : "");
}

function renderEpSide() {
  const ep = epSel();
  const el = $("#epside");
  if (!ep) { el.innerHTML = ""; return; }
  const r = S.ann.episodes[ep.episode_id];
  const auto = autoEpisodeFlags(ep, S.srcById);
  el.innerHTML = "<h2>episode</h2>"
    + '<div class="sumrow dim" style="margin-bottom:6px">An episode is one interaction '
    + 'to analyse: a stretch of a recording, with every camera, audio file or '
    + 'transcript that covers it lined up on one timeline. You code behavior on '
    + 'it in the coder view.</div>'
    + '<div class="sumrow"><b>' + esc(ep.name || ep.episode_id) + '</b></div>'
    + '<div class="sumrow dim">' + esc(ep.episode_id) + '</div>'
    + (ep.t0 != null && ep.t1 != null
        ? '<div class="sumrow dim">' + fmt(ep.t0) + " – " + fmt(ep.t1) + '</div>' : "")
    + '<div class="sumrow dim">origin: ' + esc((ep.origin || {}).method || "manual") + '</div>'
    + (ep.review
        ? '<div class="sug-row"><span class="dim">suggested episode — is it real?</span>'
          + '<button data-epact="accept" title="a">&#10003; accept</button>'
          + '<button data-epact="reject" title="x">&#10007; reject</button></div>'
        : "")
    + '<button data-epact="rename" style="width:100%;margin:6px 0 2px">rename</button>'
    + '<button data-epact="opencoder" style="width:100%;margin:2px 0">open in coder</button>'
    + '<button data-epact="delete" style="width:100%;margin:2px 0">delete episode</button>'
    + "<h2>flags</h2>"
    + '<div id="flagchips">'
    + EPISODE_FLAGS.map(f => {
        const on = (ep.flags || []).includes(f);
        const isAuto = auto.includes(f) && !on;
        return '<span class="flagchip' + (on ? " on" : "") + (isAuto ? " auto" : "")
          + '" data-flag="' + f + '" title="click to toggle">' + f.replace(/_/g, " ")
          + (isAuto ? ' <span class="dim">auto</span>' : "") + '</span>';
      }).join("")
    + '</div>'
    + "<h2>provenance</h2>"
    + '<div class="sumrow dim">' + ((ep.origin || {}).method === "migrated_v1"
        ? "migrated from v1 item " + esc((ep.origin || {}).item_id || "") : "—") + '</div>'
    + (r && r.provenance ? '<div class="sumrow dim">coded by '
        + esc(r.provenance.annotator || "?") + '<br>modified '
        + esc((r.provenance.modified || "").slice(0, 16).replace("T", " ")) + '</div>' : "");
}

function srcGlyph(s) {
  const t = s.type || "video";
  return t === "video" ? "🎥" : t === "audio" ? "♪"
       : t === "transcript" ? "¶" : t === "event_log" ? "☰" : "▢";
}

// ---------------------------------------------------------------- actions
function newEpisodeAtPlayhead() {
  const src = focusedSource();
  if (!src) { toast("load a source first"); return; }
  const local = S.detailLocal ? v.currentTime
              : epToSrc(srcToEp(v.currentTime, focusedMapping()), focusedMapping());
  let n = S.episodes.episodes.length + 1, eid;
  do { eid = "ep-" + String(n).padStart(3, "0"); n++; }
  while (S.episodes.episodes.some(e => e.episode_id === eid));
  const dur = src.duration != null ? src.duration : v.duration;
  const epNew = {
    episode_id: eid, name: eid, order: S.episodes.episodes.length + 1,
    t0: 0, t1: Math.max(0.5, (dur || local + 60) - local), t1_post: null,
    sources: [{source_id: src.source_id, role: "primary", offset: local,
               sync: {method: "manual"}}],
    origin: {method: "manual"}, review: false, flags: [], meta: {},
  };
  // chaptering rhythm: a new episode on the same source ends the previous
  // one at this cut, so repeated `n` presses slice a long recording
  const prev = S.eps[S.epSel];
  if (prev && !S.detailLocal
      && primaryMapping(prev) && primaryMapping(prev).source_id === src.source_id) {
    const cutEp = srcToEp(local, primaryMapping(prev));
    if (cutEp > prev.t0 && (prev.t1 == null || cutEp < prev.t1)) prev.t1 = cutEp;
  }
  S.episodes.episodes.push(epNew);
  refreshEps();
  S.epSel = S.eps.findIndex(e => e.episode_id === eid);
  saveEpisodes();
  renderEpisodesView();
  toast(eid + " created at " + fmt(local) + " (" + src.source_id + ")");
}

// S.i is an INDEX into S.eps, and the coder's record, undo stack and open
// spans all belong to the episode it points at. When rows before it come or
// go, move the index with its episode; when that episode itself is gone,
// flag it so the coder reloads on return (toggleView) rather than carrying
// one episode's state -- and undo history -- onto another.
function refreshEps() {
  const cur = S.eps[S.i];
  S.eps = (S.episodes.episodes || []).filter(ep => !ep.deleted)
    .sort((a, b) => (a.order || 0) - (b.order || 0));
  const at = cur ? S.eps.indexOf(cur) : -1;
  if (at >= 0) S.i = at;
  else {
    S.i = clamp(S.i, 0, Math.max(0, S.eps.length - 1));
    S.coderStale = true;
  }
}

// The coder cannot open on an empty list, and a reload would find no
// episodes to show: the last one stays until another exists.
function isLastEpisode() {
  if (S.eps.length > 1) return false;
  toast("this is the only episode — create another (n) before removing it");
  return true;
}

function attachSourceMenu(x, y) {
  const ep = epSel();
  const used = new Set((ep.sources || []).map(m => m.source_id));
  const avail = S.sources.filter(s => !used.has(s.source_id)
    && (s.type || "video") !== "event_log");
  if (!avail.length) { toast("every source is already attached"); return; }
  showMenu(x, y, "attach to " + (ep.name || ep.episode_id), avail.map(s => ({
    label: srcGlyph(s) + " " + s.source_id,
    run: () => {
      const role = (s.type || "video") === "transcript" ? "transcript" : "secondary";
      ep.sources.push({source_id: s.source_id, role: role, offset: null,
                       sync: {method: "none"}});
      saveEpisodes();
      renderEpisodesView();
      toast(s.source_id + " attached — set its offset (drag, or anchor with m)");
    },
  })));
}

// ---- bookmark sync --------------------------------------------------------
// Step 1: with an aligned source playing, park on a recognizable instant and
// press m -- the episode time is remembered. Step 2: the player switches to
// the target source in LOCAL time; find the same instant, press m again.
// With `forDrift`, the lane's STORED bookmark pair is kept as anchor A and
// this m…m collects a second pair B far away from it; the linear map through
// both gives offset AND clock drift (driftFromAnchors) — sub-second sync on
// recordings whose clocks tick at slightly different rates.
function anchorStep(forDrift) {
  const ep = epSel();
  if (!ep) return;
  if (!S.anchor) {
    let target, first = null;
    if (forDrift) {
      target = (ep.sources || []).find(m => m.source_id === S.laneSel);
      if (!target || !target.sync || target.sync.mark_ep == null) {
        toast("drift needs an existing bookmark on this lane — align with m first");
        return;
      }
      first = {epT: target.sync.mark_ep, srcT: target.sync.mark_src};
    } else {
      target = S.laneSel
        ? (ep.sources || []).find(m => m.source_id === S.laneSel && m.role !== "primary")
        : (ep.sources || []).find(m => m.offset == null);
      if (!target) { toast("select (click) the lane to align first"); return; }
    }
    if (S.detailLocal) { toast("switch to an aligned source first (click its lane)"); return; }
    S.anchor = {stage: 1, srcId: target.source_id, first: first,
                epT: srcToEp(v.currentTime, focusedMapping())};
    toast((first ? "drift " : "") + "anchor at ep " + fmt(S.anchor.epT)
      + (first ? " (pick an instant FAR from the first bookmark)" : "")
      + " — now find the SAME instant in " + target.source_id + " and press m again");
    epFocus(target);              // audition: local time (unaligned) or ep time
  } else {
    const ep2 = epSel();
    const m = (ep2.sources || []).find(x => x.source_id === S.anchor.srcId);
    if (!m) { S.anchor = null; return; }
    const localT = v.currentTime;
    if (S.anchor.first) {
      const res = driftFromAnchors(S.anchor.first, {epT: S.anchor.epT, srcT: localT});
      if (!res) {
        toast("drift not set — anchors under 5 s apart, or the implied clock "
          + "error exceeds 5% (a mis-marked anchor, most likely)");
        S.anchor = null;
        renderLanes();
        return;
      }
      m.offset = Math.round(res.offset * 1000) / 1000;
      m.sync = Object.assign({}, m.sync, {
        method: "bookmark", drift: Math.round(res.drift * 1e6) / 1e6,
        mark2_ep: S.anchor.epT, mark2_src: localT,
        computed: new Date().toISOString()});
      toast(m.source_id + ": drift " + (m.sync.drift * 60000).toFixed(1)
        + "ms/min, offset " + (m.offset >= 0 ? "+" : "") + m.offset.toFixed(2) + "s");
    } else {
      m.offset = offsetFromAnchors(S.anchor.epT, localT);
      m.sync = {method: "bookmark", mark_ep: S.anchor.epT, mark_src: localT,
                computed: new Date().toISOString()};
      toast(m.source_id + " aligned: offset " + (m.offset >= 0 ? "+" : "")
        + m.offset.toFixed(2) + "s (bookmark)");
    }
    S.anchor = null;
    S.detailLocal = false;
    saveEpisodes();
    epFocus(m);                            // verify in episode time
  }
  renderLanes();
}

// ---------------------------------------------------------------- events
document.addEventListener("click", e => {
  if (S.view !== "episodes") return;
  const act = e.target.closest("[data-epact]");
  if (act) {
    const a = act.dataset.epact;
    if (a === "play") { v.paused ? v.play() : v.pause(); }
    else if (a === "zoomin") laneZoomBy(1 / 1.6);
    else if (a === "zoomout") laneZoomBy(1.6);
    else if (a === "zoomfit") { S.laneZoom = null; renderLanes(); }
    else if (a === "grid") toggleGrid();
    else if (a === "anchor") anchorStep();
    else if (a === "attach") attachSourceMenu(e.clientX, e.clientY);
    else if (a === "new") newEpisodeAtPlayhead();
    else if (a === "accept") acceptSuggestion();
    else if (a === "reject") rejectSuggestion();
    else if (a === "opencoder") { toggleView("coder"); loadItem(S.epSel); }
    else if (a === "rename") {
      const ep = epSel();
      const name = prompt("episode name:", ep.name || ep.episode_id);
      if (name !== null && name.trim()) { ep.name = name.trim(); saveEpisodes(); renderEpisodesView(); }
    }
    else if (a === "delete") deleteEpisode();
    return;
  }
  const ent = e.target.closest("[data-entact]");
  if (ent) {
    const cid = ent.closest("[data-cand]").dataset.cand;
    const who = (S.settings.user && S.settings.user.name) || "";
    applyCandidate(S.entities, cid, ent.dataset.entact === "accept",
                   who, new Date().toISOString());
    saveEntities();
    renderSrcPanel();
    return;
  }
  const flag = e.target.closest(".flagchip");
  if (flag) {
    const ep = epSel();
    ep.flags = ep.flags || [];
    const f = flag.dataset.flag;
    const at = ep.flags.indexOf(f);
    if (at >= 0) ep.flags.splice(at, 1); else ep.flags.push(f);
    saveEpisodes();
    renderEpisodesView();
    return;
  }
  const epr = e.target.closest("#eplist .ep-row");
  if (epr) { S.epSel = +epr.dataset.ep; S.laneSel = null; S.laneZoom = null;
             renderEpisodesView(); epFocusPrimary(); return; }
  const lane = e.target.closest("#lanes .lane[data-lane]");
  if (lane && !e.target.closest(".lane-block")) {
    S.laneSel = lane.dataset.lane;
    renderLanes();
  }
});

document.addEventListener("change", e => {
  if (e.target.id === "epfilter") { S.epFilter = e.target.value; renderEpList(); }
});

// lane interactions: click block = seek + focus; drag block = nudge offset
let laneDrag = null;
document.addEventListener("mousedown", e => {
  if (S.view !== "episodes") return;
  const block = e.target.closest("#lanes .lane-block");
  if (!block) return;
  const laneEl = block.closest(".lane");
  const sid = laneEl.dataset.lane;
  const ep = epSel();
  const m = (ep.sources || []).find(x => x.source_id === sid);
  if (!m) return;
  S.laneSel = sid;
  laneDrag = {m: m, sid: sid, x0: e.clientX, off0: m.offset, moved: false,
              box: $("#lanes").getBoundingClientRect(),
              ax: {t0: +$("#lanes").dataset.ax0, t1: +$("#lanes").dataset.ax1}};
  e.preventDefault();
});
window.addEventListener("mousemove", e => {
  if (!laneDrag || laneDrag.off0 == null) return;
  const dxSec = (e.clientX - laneDrag.x0) / laneDrag.box.width
              * (laneDrag.ax.t1 - laneDrag.ax.t0);
  if (Math.abs(dxSec) > 0.01) laneDrag.moved = true;
  // dragging the block RIGHT moves the source LATER on the episode timeline,
  // i.e. its content plays earlier -> offset decreases
  let off = laneDrag.off0 - dxSec;
  if (e.shiftKey) {                       // snap: other lanes' edges + ep bounds
    const ep = epSel();
    const targets = [ep.t0, ep.t1];
    for (const om of ep.sources || []) {
      if (om.source_id === laneDrag.sid) continue;
      const cov = sourceCoverage(om, S.srcById[om.source_id]);
      if (cov) targets.push(cov[0], cov[1]);
    }
    const s = S.srcById[laneDrag.sid];
    if (s && s.duration != null) {
      const d1 = 1 + (laneDrag.m.sync && laneDrag.m.sync.drift || 0);
      const myLo = -off / d1;                   // srcToEp(0)
      const myHi = (s.duration - off) / d1;     // srcToEp(duration)
      for (const tgt of targets) {
        if (tgt == null) continue;
        if (Math.abs(myLo - tgt) < 0.4) { off = -tgt * d1; break; }
        if (Math.abs(myHi - tgt) < 0.4) { off = s.duration - tgt * d1; break; }
      }
    }
  }
  laneDrag.m.offset = Math.round(off * 1000) / 1000;
  renderLanes();
});
window.addEventListener("mouseup", e => {
  if (!laneDrag) return;
  const d = laneDrag; laneDrag = null;
  if (d.off0 != null && d.moved) {
    d.m.sync = Object.assign({}, d.m.sync, {method: "manual"});
    saveEpisodes();
    renderLanes();
    toast(d.sid + " offset " + (d.m.offset >= 0 ? "+" : "") + d.m.offset.toFixed(2) + "s");
  } else if (!d.moved) {
    // click: seek there (episode time) and focus that source when aligned
    const ep = epSel();
    const frac = (e.clientX - d.box.left) / d.box.width;
    const t = d.ax.t0 + frac * (d.ax.t1 - d.ax.t0);
    if (d.m.offset != null) {
      if (!(S.focusMap && S.focusMap.source_id === d.sid)) { S.pendingSeek = t; epFocus(d.m); }
      else seekEp(clamp(t, epAxis().t0, epAxisEnd()));
    } else {
      epFocus(d.m);                       // unaligned: audition locally from 0
    }
  }
});

// wheel over the lanes = zoom around the cursor's time
document.addEventListener("wheel", e => {
  if (S.view !== "episodes") return;
  const box = e.target.closest("#lanes");
  if (!box) return;
  e.preventDefault();
  const r = box.getBoundingClientRect();
  const ax = {t0: +box.dataset.ax0, t1: +box.dataset.ax1};
  const t = ax.t0 + (e.clientX - r.left) / r.width * (ax.t1 - ax.t0);
  laneZoomBy(e.deltaY > 0 ? 1.25 : 1 / 1.25, t);
}, {passive: false});

document.addEventListener("contextmenu", e => {
  if (S.view !== "episodes") return;
  const laneEl = e.target.closest("#lanes .lane[data-lane]");
  if (laneEl) {
    e.preventDefault();
    const sid = laneEl.dataset.lane;
    const ep = epSel();
    const m = (ep.sources || []).find(x => x.source_id === sid);
    if (!m) return;
    const items = [];
    if (m.role !== "primary")
      items.push({label: "Make primary ★", run: () => {
        for (const om of ep.sources) if (om.role === "primary") om.role = "secondary";
        m.role = "primary";
        if (m.offset == null) m.offset = 0;
        saveEpisodes(); renderEpisodesView();
      }});
    if (m.role !== "primary")
      items.push({label: "Auto-align (cross-correlate audio)", run: () => {
        autoAlign(sid, e.clientX, e.clientY);
      }});
    items.push({label: "Align by bookmark (m)", run: () => { S.laneSel = sid; anchorStep(); }});
    if (m.role !== "primary" && m.offset != null
        && m.sync && m.sync.method === "bookmark" && m.sync.mark_ep != null)
      items.push({label: "Add drift anchor (2nd bookmark)", run: () => {
        S.laneSel = sid; anchorStep(true);
      }});
    if (m.role !== "primary" && m.offset != null)
      items.push({label: "Set clock drift…", run: () => {
        const cur = (m.sync && m.sync.drift || 0) * 60000;
        const val = prompt("clock drift in ms per MINUTE of episode time\n"
          + "(positive = this source's clock runs fast; 0 clears it):",
          cur ? cur.toFixed(1) : "0");
        if (val === null || !isFinite(+val)) return;
        m.sync = Object.assign({}, m.sync, {drift: (+val / 60000) || 0});
        if (!m.sync.drift) delete m.sync.drift;
        saveEpisodes(); renderLanes();
      }});
    items.push({label: "Nudge offset…", run: () => {
      const val = prompt("offset in seconds (src = ep + offset):",
                         m.offset != null ? String(m.offset) : "0");
      if (val === null || val.trim() === "" || !isFinite(+val)) return;
      m.offset = +val;
      m.sync = {method: "manual"};
      saveEpisodes(); renderLanes();
    }});
    if (m.offset != null)
      items.push({label: "Clear alignment", run: () => {
        m.offset = null; m.sync = {method: "none"}; saveEpisodes(); renderLanes();
      }});
    if (m.role !== "primary")
      items.push({label: "Detach source", danger: true, run: () => {
        ep.sources = ep.sources.filter(x => x !== m);
        saveEpisodes(); renderEpisodesView();
      }});
    return showMenu(e.clientX, e.clientY, sid, items);
  }
  const srcRow = e.target.closest("#srcpanel .src-row");
  if (srcRow) {
    e.preventDefault();
    const sid = srcRow.dataset.srcrow;
    const s = S.srcById[sid];
    return showMenu(e.clientX, e.clientY, sid, [
      {label: "New episode from this source", run: () => {
        S.detailLocal = true;
        loadFocusedMedia({source_id: sid, offset: 0}, false);
        setTimeout(newEpisodeAtPlayhead, 400);
      }},
      {label: "Audition (play from 0:00)", run: () => {
        S.detailLocal = true;
        loadFocusedMedia({source_id: sid, offset: 0}, false);
      }},
      {label: "Show episodes using this", run: () => {
        const eps = claimsBySource()[sid] || [];
        toast(eps.length ? eps.join(", ") : "no episodes use " + sid);
      }},
    ]);
  }
});

function acceptSuggestion() {
  const ep = epSel();
  if (!ep || !ep.review) return;
  ep.review = false;
  saveEpisodes();
  renderEpisodesView();
  toast(ep.episode_id + " accepted");
}

function rejectSuggestion() {
  const ep = epSel();
  if (!ep || !ep.review) return;
  if (isLastEpisode()) return;
  const why = prompt("reject " + ep.episode_id + " — reason (optional):", "");
  if (why === null) return;
  ep.deleted = true;
  ep.origin = Object.assign({}, ep.origin, {rejected: true, reject_reason: why});
  refreshEps();
  if (S.epSel >= S.eps.length) S.epSel = Math.max(0, S.eps.length - 1);
  saveEpisodes();
  renderEpisodesView();
  toast("rejected (kept as a tombstone for provenance)");
}

// Cross-correlate an attached source against the primary and offer the result.
function autoAlign(sid, x, y) {
  const ep = epSel();
  const pm = primaryMapping(ep);
  const m = (ep.sources || []).find(z => z.source_id === sid);
  if (!pm || !m || m === pm) return;
  toast("correlating " + pm.source_id + " ↔ " + sid + "…");
  fetch("/api/align", {
    method: "POST", headers: apiHeaders(),
    body: JSON.stringify({a: pm.source_id, b: sid}),
  }).then(async r => {
    if (!r.ok) throw new Error((await r.text()).slice(0, 160) || r.status);
    return r.json();
  }).then(res => {
    const off = (pm.offset || 0) + res.lag;
    const what = "lag " + (res.lag >= 0 ? "+" : "") + res.lag.toFixed(2)
      + "s · confidence " + res.confidence.toFixed(1)
      + (res.low_confidence ? "  (LOW — verify by ear)" : "");
    showMenu(x, y, "auto-align " + sid + ": " + what, [
      {label: "Apply → offset " + (off >= 0 ? "+" : "") + off.toFixed(2) + "s", run: () => {
        m.offset = Math.round(off * 1000) / 1000;
        m.sync = {method: "auto", ref: pm.source_id, lag: res.lag,
                  confidence: res.confidence,
                  low_confidence: !!res.low_confidence,
                  computed: res.computed};
        saveEpisodes();
        renderEpisodesView();
        toast(sid + " aligned automatically (" + what + ")");
      }},
      {label: "Preview at the anchor moment first", run: () => {
        m.offset = Math.round(off * 1000) / 1000;
        m.sync = {method: "auto", ref: pm.source_id, lag: res.lag,
                  confidence: res.confidence, low_confidence: !!res.low_confidence,
                  computed: res.computed};
        renderLanes();
        epFocus(m);          // hear/see it in episode time; Clear alignment reverts
        toast("previewing " + sid + " at the suggested offset — clear alignment to revert");
      }},
      {label: "Cancel", run: () => {}},
    ]);
  }).catch(err => toast("auto-align failed: " + err.message));
}

function deleteEpisode() {
  const ep = epSel();
  if (!ep || isLastEpisode()) return;
  const r = S.ann.episodes[ep.episode_id];
  const coded = r && !isEmptyRecord(r);
  if (!confirm("delete " + (ep.name || ep.episode_id)
      + (coded ? "?\nIt holds coding — it will be tombstoned (recoverable in episodes.json)."
               : "?"))) return;
  if (coded) ep.deleted = true;
  else S.episodes.episodes = S.episodes.episodes.filter(x => x !== ep);
  refreshEps();
  if (S.epSel >= S.eps.length) S.epSel = Math.max(0, S.eps.length - 1);
  saveEpisodes();
  renderEpisodesView();
  toast(coded ? "tombstoned (annotations kept)" : "deleted");
}

// ---------------------------------------------------------------- keys
function episodesKeydown(e) {
  const k = e.key;
  if (k === " ") { if (!e.repeat) { v.paused ? v.play() : v.pause(); } e.preventDefault(); return; }
  if (k === "m" || k === "M") { anchorStep(); e.preventDefault(); return; }
  if (k === "n" || k === "N") { newEpisodeAtPlayhead(); e.preventDefault(); return; }
  if (k === "a" || k === "A") { acceptSuggestion(); e.preventDefault(); return; }
  if (k === "x" || k === "X") { rejectSuggestion(); e.preventDefault(); return; }
  if (k === "e" || k === "E") { toggleView("coder"); e.preventDefault(); return; }
  if (k === "~") { toggleGrid(); e.preventDefault(); return; }
  if (k === "Escape") {
    if (S.anchor) { S.anchor = null; toast("anchor cancelled"); epFocusPrimary(); }
    e.preventDefault(); return;
  }
  // arrows: nudge the selected lane's offset; plain = fine step, shift = frame
  if ((k === "ArrowLeft" || k === "ArrowRight") && S.laneSel) {
    const ep = epSel();
    const m = (ep.sources || []).find(x => x.source_id === S.laneSel);
    if (m && m.offset != null) {
      const pb = S.settings.playback || {};
      const step = e.shiftKey ? 1 / (pb.frame_fps || 30) : (pb.seek_step_fine || 0.5);
      // ArrowRight moves the lane later on the timeline (offset decreases)
      m.offset = Math.round((m.offset + (k === "ArrowLeft" ? step : -step)) * 1000) / 1000;
      m.sync = Object.assign({}, m.sync, {method: "manual"});
      saveEpisodes(); renderLanes();
      e.preventDefault(); return;
    }
  }
  if (k === "ArrowLeft")  { seekBy(-1); e.preventDefault(); return; }
  if (k === "ArrowRight") { seekBy(1); e.preventDefault(); return; }
  if (k === ",") { v.pause(); seekBy(-1 / 30); e.preventDefault(); return; }
  if (k === ".") { v.pause(); seekBy(1 / 30); e.preventDefault(); return; }
}

// dblclick an episode row -> open it in the coder
document.addEventListener("dblclick", e => {
  const rowEl = e.target.closest("#eplist .ep-row");
  if (!rowEl) return;
  toggleView("coder");
  loadItem(+rowEl.dataset.ep);
});
