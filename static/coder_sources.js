// Multi-source playback for the coder view: the #sources chip row and focus
// switching. The AXIS stays pinned to the primary source, so switching focus
// never moves spans -- only which media plays. Side-by-side grid arrives in a
// later phase; the switcher is the default and always works.
// Globals: S, $, esc, v, seekEp, srcToEp, loadFocusedMedia, renderTimeline,
// toast, primaryMapping.
"use strict";

function episodeMappings() {
  // in the episodes view the SELECTED episode drives the grid, so the same
  // side-by-side comparison works while aligning, not only while coding
  const ep = S.view === "episodes" ? epSel() : row();
  return (ep && ep.sources) || [];
}

// the container the master <video> currently lives in: #vwrap in the coder,
// #ep-player-slot in the episodes view
function gridWrap() { return v.parentElement || $("#vwrap"); }

function videoMappings() {
  return episodeMappings().filter(m => {
    const s = S.srcById[m.source_id];
    return s && (s.type || "video") === "video";
  });
}

function renderSources() {
  const el = $("#sources");
  if (!el) return;
  const maps = episodeMappings().filter(m => {
    const s = S.srcById[m.source_id];
    return s && (s.type || "video") !== "transcript" && s.type !== "event_log";
  });
  if (maps.length < 2) { el.style.display = "none"; el.innerHTML = ""; return; }
  el.style.display = "";
  el.innerHTML = '<span class="alab" title="` cycles the focused source. The focused source supplies video, audio, waveform and transcript; the timeline never moves.">sources</span>'
    + '<span class="srcchip gridbtn' + (S.grid ? " focus" : "")
    + '" title="side-by-side grid, up to 4 videos (~)">&#8862;</span>'
    + maps.map(m => {
      const s = S.srcById[m.source_id];
      const focused = S.focusMap && S.focusMap.source_id === m.source_id;
      const unaligned = m.offset == null;
      return '<span class="srcchip' + (focused ? " focus" : "")
        + (unaligned ? " unaligned" : "") + '" data-src="' + esc(m.source_id) + '"'
        + ' title="' + esc(s.path) + (m.role === "primary" ? " (primary = timeline axis)" : "")
        + (unaligned ? "\nUNALIGNED — set its offset in the episodes view (m)" : "")
        + '">' + (m.role === "primary" ? "★" : "")
        + esc(m.source_id)
        + ((s.type || "video") === "audio" ? " ♪" : "") + '</span>';
    }).join("");
}

function focusSource(sourceId) {
  const m = episodeMappings().find(x => x.source_id === sourceId);
  if (!m) return;
  if (m.offset == null) {
    toast(sourceId + " is unaligned — align it in the episodes view first (key m)");
    return;
  }
  S.pendingSeek = srcToEp(v.currentTime, focusedMapping());   // hold the moment
  const wasPlaying = !v.paused;
  loadFocusedMedia(m, false);
  if (wasPlaying) v.addEventListener("loadeddata", () => v.play().catch(() => {}), {once: true});
  renderSources();
  toast("source: " + sourceId);
}

function cycleSource(dir) {
  const maps = videoMappings().filter(m => m.offset != null);
  if (maps.length < 2) return;
  const at = maps.findIndex(m => S.focusMap && m.source_id === S.focusMap.source_id);
  const nx = (at + (dir || 1) + maps.length) % maps.length;
  focusSource(maps[nx].source_id);
}

document.addEventListener("click", e => {
  const chip = e.target.closest("#sources .srcchip");
  if (chip) { focusSource(chip.dataset.src); if (S.grid) rebuildSlaves(); return; }
  const gbtn = e.target.closest("#sources .gridbtn");
  if (gbtn) toggleGrid();
  const tile = e.target.closest("video.vslave");
  if (tile && S.view === "coder") { focusSource(tile.dataset.src); rebuildSlaves(); }
  else if (tile) {                       // episodes view: focus that lane
    const m = episodeMappings().find(x => x.source_id === tile.dataset.src);
    if (m) { epFocus(m); rebuildSlaves(); }
  }
});

// ---------------------------------------------------------------- grid mode
// Up to 4 aligned video sources at once. The focused source's <video> stays
// the clock and the audible one; slaves are muted and chase it with the same
// 60 ms drift snap the linked-audio path uses. Tiles outside their source's
// coverage dim.
function toggleGrid() {
  const n = videoMappings().filter(m => m.offset != null).length;
  if (!S.grid && n < 2) { toast("side-by-side needs a second aligned video"); return; }
  S.grid = !S.grid;
  if (S.grid) rebuildSlaves(); else teardownSlaves();
  toast(S.grid ? "side-by-side (` still cycles audio/focus; ~ to exit)" : "single player");
}

function teardownSlaves() {
  S.grid = false;
  for (const el of document.querySelectorAll("video.vslave")) el.remove();
  const vw = $("#vwrap");
  if (vw) vw.className = "";
  const slot = $("#ep-player-slot");
  if (slot) slot.className = "";
}

function rebuildSlaves() {
  for (const el of document.querySelectorAll("video.vslave")) el.remove();
  if (!S.grid) return;
  const others = videoMappings().filter(m =>
    m.offset != null && !(S.focusMap && m.source_id === S.focusMap.source_id))
    .slice(0, 3);
  const wrap = gridWrap();
  wrap.className = "grid-" + Math.min(4, others.length + 1);
  for (const m of others) {
    const s = S.srcById[m.source_id];
    const el = document.createElement("video");
    el.className = "vslave";
    el.muted = true;
    el.preload = "auto";
    el.dataset.src = m.source_id;
    el.title = m.source_id + " — click to focus";
    el.src = srcPath(s);
    wrap.appendChild(el);
    el.addEventListener("loadedmetadata", () => {
      el.currentTime = clamp(epToSrc(srcToEp(v.currentTime, focusedMapping()), m),
                             0, el.duration || 0);
      if (!v.paused) el.play().catch(() => {});
    }, {once: true});
  }
}

// called every synced frame from syncTick via epSyncTick-style hook.
// Best-effort sync: while PLAYING a generous threshold avoids seek-thrash
// (each seek stalls the decoder for ~0.1-0.3s, which would oscillate);
// when PAUSED the snap is tight, so scrubbed comparisons are frame-honest.
function syncSlaves(te) {
  if (!S.grid) return;
  for (const el of document.querySelectorAll("video.vslave")) {
    const m = episodeMappings().find(x => x.source_id === el.dataset.src);
    if (!m) continue;
    const want = epToSrc(te, m);
    const cov = sourceCoverage(m, S.srcById[m.source_id]);
    el.classList.toggle("nocov", !!cov && (te < cov[0] || te > cov[1]));
    const thresh = v.paused ? 0.06 : 0.35;
    if (Math.abs(el.currentTime - want) > thresh && isFinite(el.duration)
        && !el.seeking)
      el.currentTime = clamp(want, 0, el.duration);
    if (v.paused !== el.paused) { v.paused ? el.pause() : el.play().catch(() => {}); }
    if (el.playbackRate !== v.playbackRate) el.playbackRate = v.playbackRate;
  }
}
