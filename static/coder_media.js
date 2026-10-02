// Media layer: frame-accurate time, the one rAF sync loop that keeps the
// clock / playhead / waveform cursor / transcript highlight / actor
// speaking-highlight in step, the waveform strip, the transcript pane, and
// best-effort linked-audio playback.
// Globals referenced: S, CFG, $, v, esc, fmt, fmtShort, pct, clamp, snapT,
// utteranceAt, renderTimeline, row, toast.
"use strict";

// ---------------------------------------------------------------- time
// While playing, the frame on screen lags currentTime. requestVideoFrameCallback
// reports what is actually displayed, which is what a keypress refers to.
function rvfcLoop() {
  if (!v.requestVideoFrameCallback) return;
  v.requestVideoFrameCallback((now_, md) => { S.frameTime = md.mediaTime; rvfcLoop(); });
}
rvfcLoop();

// ---- the episode-time boundary -------------------------------------------
// The <video> element runs in the focused source's LOCAL time; everything the
// user sees and codes is EPISODE time. These four helpers are the only
// crossing points. For a single-source episode at offset 0 every one of them
// is the identity of its v1 counterpart.
function focusedMapping() { return S.focusMap || {offset: 0}; }
function focusedSource() { return S.focusSrc || null; }
function epAxis() { return S.axis || {t0: 0, len: v.duration || 0}; }
function epAxisEnd() { const a = epAxis(); return a.t0 + a.len; }

const now = () => {
  const raw = (!v.paused && S.frameTime) ? S.frameTime : v.currentTime;
  const local = clamp(raw - S.offsetMs / 1000, 0, v.duration || 1e9);
  const a = epAxis();
  return clamp(srcToEp(local, focusedMapping()), a.t0, a.t0 + (a.len || 1e9));
};

function seekEp(t) {
  v.currentTime = clamp(epToSrc(t, focusedMapping()), 0, v.duration || 1e9);
}

// Step the player by `d` seconds of its own (source-local) time: the arrow
// and frame keys. With nothing playable loaded the duration is NaN, and
// assigning a NaN currentTime throws -- so there is nothing to step.
function seekBy(d) {
  if (isFinite(v.duration)) v.currentTime = clamp(v.currentTime + d, 0, v.duration);
}

// ---------------------------------------------------------------- rate
// Loading a new src resets the element's playbackRate to 1 but does not fire
// `ratechange`, so the readout used to keep showing the old speed. Speed is
// meant to reset per clip; the fix is to drive the readout from one place and
// re-assert 1.00x on every load, rather than to carry the old rate over.
function showRate() { $("#rate").innerHTML = v.playbackRate.toFixed(2) + "&times;"; }
function setRate(x) {
  v.defaultPlaybackRate = clamp(x, 0.1, 4);
  v.playbackRate = clamp(x, 0.1, 4);
  showRate();
}
v.addEventListener("ratechange", showRate);

// ---------------------------------------------------------------- sync engine
// One rAF loop; every frame it reads v.currentTime once and mutates only the
// cached elements whose value actually changed. Nothing here re-renders the
// timeline -- renderTimeline() runs on edits, this runs on playback.
const SYNC = {clock: null, ph: null, waveCur: null, openEls: [],
              lastT: -1, lastUttIdx: -1, lastSpeaker: null};

// Called after every renderTimeline(), because it recreates #ph and the open
// span divs this loop mutates.
function cacheSyncRefs() {
  SYNC.clock = $("#clock");
  SYNC.ph = $("#ph");
  SYNC.waveCur = $("#wavecur");
  SYNC.openEls = Array.from(document.querySelectorAll("#tl .span.open"))
    .map(el => ({el: el, o: S.open[el.dataset.openGroup]})).filter(x => x.o);
  SYNC.lastT = -1;                       // force a repaint on the next frame
  SYNC.lastSpeaker = null;
}

function syncTick() {
  const t = v.currentTime;
  if (t !== SYNC.lastT) {
    SYNC.lastT = t;
    const te = srcToEp(t, focusedMapping());        // episode time
    if (SYNC.clock) SYNC.clock.textContent = fmt(te) + " / " + fmtShort(epAxis().len);
    const left = pct(te);
    if (SYNC.ph) SYNC.ph.style.left = left;
    if (SYNC.waveCur) SYNC.waveCur.style.left = left;
    for (const {el, o} of SYNC.openEls)
      el.style.width = pctW(Math.max(0, now() - o.t0));
    syncTranscript(te);
    syncLinkedAudio(t);
    if (typeof syncSlaves === "function") syncSlaves(te);
    if (typeof epSyncTick === "function") epSyncTick(te);
    // review mode: auto-pause just past the reviewed span's end
    if (S.review && S.review.stopAt != null && !v.paused && te >= S.review.stopAt)
      v.pause();
    // live subcode arming: dim/undim child rows as their parent becomes active
    if (S.hasSubcodes && S.view === "coder") {
      const it0 = typeof inter === "function" && inter();
      if (it0) {
        const armed = armSubcodes(S.codebook, it0, S.open, te);
        // a first-level row lights up with its parent label; a second-level
        // row only once the span carries the subcode it belongs to
        const on = new Set(Object.values(armed).map(a =>
          a.group + "\n" + a.label + "\n" + (a.sub2 ? a.sub : "")));
        for (const elx of document.querySelectorAll("#cb .lab.sub"))
          elx.classList.toggle("armed", on.has(elx.dataset.subG + "\n"
            + elx.dataset.subL + "\n" + (elx.dataset.subC || "")));
      }
    }
  }
  requestAnimationFrame(syncTick);
}
requestAnimationFrame(syncTick);

// ---------------------------------------------------------------- transcript
// The pane's DOM is built ONCE per item (renderTranscript); playback only
// toggles a class on the current row and autoscrolls. Untimed transcripts
// (plain text) render the same rows but never highlight or seek.
function loadTranscript() {
  S.utts = null; S.uttMeta = null; S.uttIdx = -1;
  const src = focusedSource(), m = focusedMapping();
  renderTranscript();                          // hide until (if ever) loaded
  const has = src && (src.transcript_rel || (src.type || "video") === "transcript");
  if (!has) return Promise.resolve();
  return fetch("/api/transcript/" + encodeURIComponent(src.source_id))
    .then(r => { if (!r.ok) throw 0; return r.json(); })
    .then(d => {
      // A slow response for a source we already left must not clobber the
      // current pane.
      const cur = focusedSource();
      if (!cur || cur.source_id !== d.source_id) return;
      S.uttMeta = d;
      // Utterances arrive source-local; shift them onto the episode timeline
      // once, so every consumer (highlight, seek, snap) works in episode time.
      S.utts = (d.utterances || []).map(u => Object.assign({}, u, {
        t0: u.t0 == null ? null : srcToEp(u.t0, m),
        t1: u.t1 == null ? null : srcToEp(u.t1, m),
      }));
      renderTranscript();
    })
    .catch(() => { /* missing/bad transcript: pane stays hidden */ });
}

function renderTranscript() {
  const box = $("#txt");
  if (!box) return;
  if (!S.utts || !S.utts.length) {
    box.style.display = "none";
    box.innerHTML = "";
    return;
  }
  const t = S.settings.text || {};
  box.style.display = "";
  box.style.fontSize = (t.font_px || 13) + "px";
  const timed = !!(S.uttMeta && S.uttMeta.timed);
  const showSpk = t.show_speakers !== false;
  box.innerHTML = S.utts.map((u, i) =>
    '<div class="utt' + (timed ? " timed" : "") + '" data-i="' + i + '">'
    + (showSpk && u.speaker ? '<span class="spk" style="color:'
        + esc(actorColorOf(u.speaker)) + '">' + esc(u.speaker) + '</span>' : "")
    + '<span class="uttx">' + esc(u.text) + '</span>'
    + (timed ? '<span class="uttt">' + fmtShort(u.t0) + '</span>' : "")
    + '</div>').join("");
  S.uttIdx = -1;
}

function actorColorOf(speaker) {
  const r = typeof rec === "function" && rec();
  const a = r && (r.actors || []).find(x => x.name === speaker);
  return a ? a.color : "#8ab4f8";
}

function syncTranscript(t) {
  if (!S.utts || !S.uttMeta || !S.uttMeta.timed) return;
  const k = utteranceAt(S.utts, t, S.uttIdx);
  if (k !== S.uttIdx) {
    const box = $("#txt");
    const old = box.querySelector(".utt.cur");
    if (old) old.classList.remove("cur");
    if (k >= 0) {
      const el = box.querySelector('.utt[data-i="' + k + '"]');
      if (el) {
        el.classList.add("cur");
        const ts = S.settings.text || {};
        if (ts.autoscroll !== false) el.scrollIntoView({block: "nearest"});
      }
    }
    S.uttIdx = k;
  }
  // roster speaking-highlight follows the current utterance's speaker
  const spk = k >= 0 ? (S.utts[k].speaker || null) : null;
  if (spk !== SYNC.lastSpeaker) {
    SYNC.lastSpeaker = spk;
    for (const chip of document.querySelectorAll("#actors .actor"))
      chip.classList.toggle("speaking", !!spk && chip.dataset.name === spk);
  }
}

// Click a timed row to seek there (utterances are in episode time by now).
document.addEventListener("click", e => {
  const u = e.target.closest("#txt .utt.timed");
  if (!u || !S.utts) return;
  const utt = S.utts[+u.dataset.i];
  if (utt && utt.t0 != null) seekEp(utt.t0);
});

// ---------------------------------------------------------------- waveform
// Peaks come precomputed from the server when scripts/build_peaks.py has run
// (instant, any clip length). Otherwise short clips are decoded in the
// browser; anything else collapses to a hint. The canvas is painted once per
// item and on resize -- the moving cursor is #wavecur, moved by syncTick.
let WAVE = {peaks: null, duration: 0, token: 0};

function loadWaveform() {
  const src = focusedSource();
  const my = ++WAVE.token;                     // invalidate any in-flight load
  WAVE.peaks = null;
  waveHint("loading waveform…");
  if (!src) return;
  fetch("/api/peaks/" + encodeURIComponent(src.source_id))
    .then(r => { if (!r.ok) throw 0; return r.json(); })
    .then(d => {
      if (my !== WAVE.token) return;
      if (!d.peaks || !d.peaks.length) return waveHint("no audio track");
      WAVE.peaks = d.peaks; WAVE.duration = d.duration || v.duration;
      drawWave();
    })
    .catch(() => { if (my === WAVE.token) decodeWaveform(src, my); });
}

function decodeWaveform(q, my) {
  const cap = (CFG.waveform && CFG.waveform.client_decode_max_s) || 480;
  const dur = q.duration || v.duration || Infinity;
  if (dur > cap)
    return waveHint("no waveform — run scripts/build_peaks.py (clip too long to decode here)");
  if (!window.AudioContext && !window.webkitAudioContext)
    return waveHint("no waveform — run scripts/build_peaks.py");
  const rel = q.audio_rel || q.path;
  fetch("/" + rel.split("/").map(encodeURIComponent).join("/"))
    .then(r => { if (!r.ok) throw 0; return r.arrayBuffer(); })
    .then(buf => new (window.AudioContext || window.webkitAudioContext)().decodeAudioData(buf))
    .then(ab => {
      if (my !== WAVE.token) return;
      const pps = (CFG.waveform && CFG.waveform.pps) || 50;
      const ch = ab.getChannelData(0);
      const n = Math.max(1, Math.floor(ab.duration * pps));
      const per = Math.floor(ch.length / n) || 1;
      const peaks = new Array(n);
      for (let i = 0; i < n; i++) {
        let mn = 0, mx = 0;
        const a = i * per, b = Math.min(ch.length, a + per);
        for (let j = a; j < b; j++) {
          if (ch[j] < mn) mn = ch[j];
          if (ch[j] > mx) mx = ch[j];
        }
        peaks[i] = [mn, mx];
      }
      WAVE.peaks = peaks; WAVE.duration = ab.duration;
      drawWave();                              // AudioBuffer goes out of scope here
    })
    .catch(() => { if (my === WAVE.token) waveHint("no audio track"); });
}

function waveHint(msg) {
  const w = $("#wave");
  if (!w) return;
  w.classList.add("empty");
  const c = $("#wavecanvas");
  if (c) c.getContext("2d").clearRect(0, 0, c.width, c.height);
  const h = $("#wavehint");
  if (h) h.textContent = msg;
}

function drawWave() {
  const w = $("#wave"), c = $("#wavecanvas");
  if (!w || !c || !WAVE.peaks) return;
  w.classList.remove("empty");
  const dpr = window.devicePixelRatio || 1;
  const cw = w.clientWidth, chh = w.clientHeight;
  c.width = cw * dpr; c.height = chh * dpr;
  const g = c.getContext("2d");
  g.scale(dpr, dpr);
  g.clearRect(0, 0, cw, chh);
  g.fillStyle = "#5a7fb8";
  const mid = chh / 2, n = WAVE.peaks.length;
  // The x-axis is the EPISODE timeline; the focused source's audio occupies
  // [srcToEp(0), srcToEp(WAVE.duration)] on it. For a single source at
  // offset 0 this collapses to the v1 drawing exactly.
  const a = epAxis(), m = focusedMapping();
  const alen = a.len || v.duration || WAVE.duration || 1;
  const x0 = (srcToEp(0, m) - a.t0) / alen * cw;
  const wpx = Math.max(1, (WAVE.duration / alen) * cw);
  for (let x = Math.max(0, Math.floor(x0)); x < cw && x < x0 + wpx; x++) {
    const k = Math.min(n - 1, Math.max(0, Math.floor((x - x0) / wpx * n)));
    const [mn, mx] = WAVE.peaks[k];
    const y0 = mid + mn * (mid - 2), y1 = mid + mx * (mid - 2);
    g.fillRect(x, y1, 1, Math.max(1, y0 - y1));
  }
}

let _waveRs = null;
window.addEventListener("resize", () => {
  clearTimeout(_waveRs);
  _waveRs = setTimeout(drawWave, 150);
});

// Clicking or dragging on the strip seeks, with the same Shift-snapping as
// the timeline.
(function () {
  let seeking = false;
  const seekTo = e => {
    const w = $("#wave");
    const r = w.getBoundingClientRect();
    const a = epAxis();
    const raw = clamp(a.t0 + (e.clientX - r.left) / r.width * a.len,
                      a.t0, a.t0 + a.len);
    seekEp(snapT(raw, e));
  };
  document.addEventListener("mousedown", e => {
    if (!e.target.closest("#wave") || $("#wave").classList.contains("empty")) return;
    seeking = true; seekTo(e); e.preventDefault();
  });
  window.addEventListener("mousemove", e => { if (seeking) seekTo(e); });
  window.addEventListener("mouseup", () => { seeking = false; });
})();

// ---------------------------------------------------------------- linked audio
// A separately-recorded audio file can be played INSTEAD of the video's own
// track (settings > audio > source). The video element stays the clock; the
// audio element chases it. Best-effort: clocks drift on rate changes and
// seeks, so the sync loop re-snaps whenever they diverge past 60 ms.
const aud = document.createElement("audio");
aud.id = "aud"; aud.preload = "auto";
document.body.appendChild(aud);

function audioSource() {
  return (S.settings.audio && S.settings.audio.source) === "linked" ? "linked" : "video";
}

function applyAudioSettings() {
  const a = S.settings.audio || {};
  const q = focusedSource();
  const linked = audioSource() === "linked" && q && q.audio_rel;
  if (linked) {
    const want = "/" + q.audio_rel.split("/").map(encodeURIComponent).join("/");
    if (!aud.src.endsWith(want)) aud.src = want;
    v.muted = true;
    aud.muted = !!a.muted;
    aud.volume = a.volume != null ? a.volume : 1;
    aud.playbackRate = v.playbackRate;
    aud.currentTime = v.currentTime;
    if (!v.paused) aud.play().catch(() => {});
  } else {
    aud.pause();
    aud.removeAttribute("src");
    v.muted = !!a.muted;
    v.volume = a.volume != null ? a.volume : 1;
  }
}

v.addEventListener("play", () => { if (aud.src) { aud.currentTime = v.currentTime; aud.play().catch(() => {}); } });
v.addEventListener("pause", () => { if (aud.src) aud.pause(); });
v.addEventListener("ratechange", () => { if (aud.src) aud.playbackRate = v.playbackRate; });
v.addEventListener("seeking", () => { if (aud.src) aud.currentTime = v.currentTime; });

function syncLinkedAudio(t) {
  if (!aud.src || aud.paused) return;
  if (Math.abs(aud.currentTime - t) > 0.06) aud.currentTime = t;
}
