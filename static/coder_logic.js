// Pure coding logic: no DOM access. Every rule that decides what a keypress,
// drag or menu action MEANS lives here, so the test suite can extract these
// functions by name and pin their behavior (tests/test_coder_logic.js).
// Globals referenced (defined in coder.html / coder_ui.js / coder_media.js):
// S, inter, now, snapshot, touch, toast, clamp, v.
"use strict";

// ---------------------------------------------------------------- overlap rules
// In an exclusive group two spans can never be true at once. The keypress path
// enforces that by construction, but dragging an edge (or a menu "align")
// could previously push one span straight through its neighbour. Overlap there
// is not merely cosmetic: export_coding sums each span's time, so an overlap
// double-counts it and can flip the majority-span verdict.
const MIN_W = 0.02;

function groupIsExclusive(name) {
  const g = S.codebook.groups.find(x => x.name === name);
  return !g || g.exclusive !== false;
}

// Trim same-group neighbours so spans[k] never overlaps them: a neighbour on
// the left has its end pulled back to our start, one on the right has its start
// pushed out to our end -- flush, no gap, no overlap. A neighbour swallowed
// whole is removed and reported (drag clamping prevents this; re-coding over an
// old span with the keyboard can still cause it). Returns names removed.
function dedupeGroup(it, k) {
  const sp = it.spans[k];
  if (!sp || sp.t1 == null || !groupIsExclusive(sp.group)) return [];
  const gone = [];
  for (let j = it.spans.length - 1; j >= 0; j--) {
    if (j === k) continue;
    const o = it.spans[j];
    if (o.group !== sp.group || o.t1 == null) continue;
    if (o.t1 <= sp.t0 || o.t0 >= sp.t1) continue;            // disjoint already
    if (o.t0 >= sp.t0 && o.t1 <= sp.t1) {                    // fully covered
      gone.push(o.label);
      it.spans.splice(j, 1);
      continue;
    }
    if (o.t0 < sp.t0) o.t1 = sp.t0;                          // neighbour on the left
    else o.t0 = sp.t1;                                       // neighbour on the right
  }
  return gone;
}

// How far an edge may travel before it would swallow a same-group neighbour.
// The opposite edge is held fixed during a drag, so these bounds are stable.
// epAxisEnd() is the end of the visible episode timeline (== video duration
// for a single-source episode at offset 0; defined in coder_media.js).
function dragBounds(it, sp, side) {
  if (!groupIsExclusive(sp.group)) {
    return side === "l" ? [0, sp.t1 - MIN_W] : [sp.t0 + MIN_W, epAxisEnd()];
  }
  if (side === "l") {
    let lo = 0;
    for (const o of it.spans) {
      if (o === sp || o.group !== sp.group || o.t1 == null) continue;
      if (o.t0 < sp.t1) lo = Math.max(lo, o.t0 + MIN_W);
    }
    return [lo, sp.t1 - MIN_W];
  }
  let hi = epAxisEnd();
  for (const o of it.spans) {
    if (o === sp || o.group !== sp.group || o.t1 == null) continue;
    if (o.t1 > sp.t0) hi = Math.min(hi, o.t1 - MIN_W);
  }
  return [sp.t0 + MIN_W, hi];
}

// ---------------------------------------------------------------- verdict tags
// Auto value = the label holding the most span time inside [start, end].
// Post-segment time (end -> end_post) is deliberately excluded: the verdict is
// about the segment itself. Empty groups and ties resolve to null rather
// than manufacturing a choice.
function autoTag(it, group) {
  const tot = {};
  for (const sp of it.spans) {
    if (sp.group !== group || sp.t1 == null) continue;
    const a = Math.max(sp.t0, it.start), b = Math.min(sp.t1, it.end);
    if (b > a) tot[sp.label] = (tot[sp.label] || 0) + (b - a);
  }
  const ranked = Object.entries(tot).sort((x, y) => y[1] - x[1]);
  if (!ranked.length) return null;
  if (ranked.length > 1 && Math.abs(ranked[0][1] - ranked[1][1]) < 1e-6) return null;
  return ranked[0][0];
}

function refreshTags(it) {
  for (const g of S.codebook.groups) {
    const auto = autoTag(it, g.name);
    const cur = it.tags[g.name];
    if (!cur) it.tags[g.name] = {value: auto, auto: auto, edited: false};
    else { cur.auto = auto; if (!cur.edited) cur.value = auto; }  // live until touched
  }
}

// ---------------------------------------------------------------- spans
function fireLabel(key, closeOnly) {
  const L = S.keymap[key];
  if (!L) return;
  const it = inter(); if (!it) return;
  const t = now();          // exactly the playhead; park it with go-start/go-end first
  snapshot();

  // Provenance: who created this annotation, and when. Absent when no coder
  // identity is set, so untouched projects stay byte-identical.
  const whoami = (typeof S === "object" && S.settings && S.settings.user
                  && S.settings.user.name) || null;
  const stamp = o => { if (whoami) { o.by = whoami; o.at = new Date().toISOString(); } return o; };

  if (L.kind === "point") {
    if (!closeOnly) {
      const ev = {group: L.group, label: L.label, t: t};
      if (S.activeActor) ev.actor = S.activeActor;
      it.events.push(stamp(ev));
    }
    touch(); return;
  }
  const cur = S.open[L.group];
  if (cur) {                                  // close whatever this group had open
    if (t > cur.t0) {
      it.spans.push(stamp(spanFromOpen(L.group, cur, t)));
      // Seeking backwards and re-coding can land this on top of existing spans.
      const gone = dedupeGroup(it, it.spans.length - 1);
      if (gone.length) toast("re-coded over " + gone.join(", ") + "  (undo to revert)");
    }
    delete S.open[L.group];
    if (cur.label === L.label || closeOnly) { touch(); return; }   // same key = toggle off
  } else if (closeOnly) { touch(); return; }
  // The actor is captured when the span OPENS: it records who the coder was
  // watching when they started the span, even if they switch actors mid-span.
  const opened = {label: L.label, t0: t};
  if (S.activeActor) opened.actor = S.activeActor;
  S.open[L.group] = opened;
  touch();
}

// The closed span an open one becomes at t1. Everything chosen while it was
// open (actor, subcodes) travels with it -- every close path goes through here
// so none of them can drop a pending subcode.
function spanFromOpen(group, o, t1) {
  const sp = {group: group, label: o.label, t0: o.t0, t1: t1};
  if (o.actor) sp.actor = o.actor;
  if (o.sub) sp.sub = o.sub;
  if (o.sub && o.sub2) sp.sub2 = o.sub2;
  return sp;
}

function closeOpenSpans(at) {
  const it = inter();
  const whoami = (typeof S === "object" && S.settings && S.settings.user
                  && S.settings.user.name) || null;
  let n = 0;
  for (const g in S.open) {
    const o = S.open[g];
    if (it && at > o.t0) {
      const sp = spanFromOpen(g, o, at);
      if (whoami) { sp.by = whoami; sp.at = new Date().toISOString(); }
      it.spans.push(sp); n++;
    }
    delete S.open[g];
  }
  return n;
}

function cycleTag(n) {
  // Digit keys index time-scope groups first, then episode-scope groups.
  const tg = S.codebook.groups.filter(g => (g.scope || "time") === "time");
  const eg = S.codebook.groups.filter(g => g.scope === "episode");
  if (n < tg.length) {
    const g = tg[n];
    const it = inter(), t = it.tags[g.name];
    const vals = g.labels.filter(l => l.kind !== "point").map(l => l.name);
    if (!vals.length) return;
    snapshot();
    if (!t.edited) { t.edited = true; t.value = vals[0]; }
    else {
      const at = vals.indexOf(t.value);
      if (at < vals.length - 1) t.value = vals[at + 1];
      else { t.edited = false; t.value = t.auto; }   // wrap back round to auto
    }
    touch();
    return;
  }
  const g = eg[n - tg.length];
  if (!g || typeof rec !== "function") return;
  const r = rec();
  if (!r) return;
  const vals = g.labels.map(l => l.name);
  if (!vals.length) return;
  snapshot();
  r.episode_tags = r.episode_tags || {};
  const t = r.episode_tags[g.name] || (r.episode_tags[g.name] = {value: null, edited: false});
  const at = vals.indexOf(t.value);
  if (at < 0) { t.value = vals[0]; t.edited = true; }
  else if (at < vals.length - 1) { t.value = vals[at + 1]; t.edited = true; }
  else { t.value = null; t.edited = false; }         // wrap back round to unset
  touch();
}

// ---------------------------------------------------------------- transcript
// Index of the utterance containing time t, or -1 (in a gap / before / after /
// untimed transcript). `hint` warm-starts the search: during playback the
// answer is almost always the hinted index or its neighbour, so the binary
// search only runs on seeks.
function utteranceAt(utts, t, hint) {
  if (!utts || !utts.length || utts[0].t0 == null) return -1;
  const inside = k => k >= 0 && k < utts.length && utts[k].t0 <= t && t < utts[k].t1;
  if (hint != null && hint >= 0) {
    if (inside(hint)) return hint;
    if (inside(hint + 1)) return hint + 1;
  }
  let lo = 0, hi = utts.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (utts[mid].t1 <= t) lo = mid + 1;
    else if (utts[mid].t0 > t) hi = mid - 1;
    else return mid;
  }
  return -1;
}

// ---------------------------------------------------------------- actors
// One roster entry per distinct transcript speaker, in order of first
// appearance. Ids are stable slugs (spans reference ids, so display names can
// be edited later without touching coded data).
function actorId(name) {
  return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "actor";
}

function actorInitials(name) {
  const parts = String(name).trim().split(/[\s_-]+/).filter(Boolean);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2);
  return (parts[0][0] + parts[1][0]);
}

function seedActors(utts, palette) {
  const seen = new Set(), out = [];
  for (const u of utts || []) {
    const name = (u.speaker || "").trim();
    if (!name || seen.has(name)) continue;
    seen.add(name);
    let id = actorId(name), n = 1;
    while (out.some(a => a.id === id)) id = actorId(name) + "-" + (++n);
    out.push({id: id, name: name, initials: actorInitials(name),
              color: palette[out.length % palette.length],
              source: "transcript", interest: false});
  }
  return out;
}

// ---------------------------------------------------------------- summary
// Per-label counts and segment-clipped seconds for one interaction, using the
// SAME clipping rule as autoTag so the summary can never disagree with the
// verdict. Returns {groups: [{name, labels: [{label, n, seconds}]}], events: n}.
function summarizeItem(it, codebook) {
  const out = {groups: [], events: (it.events || []).length};
  for (const g of codebook.groups) {
    const rows = [];
    for (const l of g.labels) {
      if (l.kind === "point") {
        const n = (it.events || []).filter(e => e.group === g.name && e.label === l.name).length;
        if (n) rows.push({label: l.name, n: n, seconds: null});
        continue;
      }
      let n = 0, secs = 0;
      for (const sp of it.spans || []) {
        if (sp.group !== g.name || sp.label !== l.name || sp.t1 == null) continue;
        n++;
        const a = Math.max(sp.t0, it.start), b = Math.min(sp.t1, it.end);
        if (b > a) secs += b - a;
      }
      if (n) rows.push({label: l.name, n: n, seconds: secs});
    }
    if (rows.length) out.groups.push({name: g.name, labels: rows});
  }
  return out;
}

// ---------------------------------------------------------------- hierarchy
// Codebook v2: groups may carry scope "time" (default) | "episode"; time-scope
// labels may carry children (subcodes), and a subcode may carry children of
// its own -- two levels, no deeper. Mirrors validate_hierarchy() in
// dataset.py -- keep in step.
function validateSubcodeList(kids, owner) {
  const seenK = new Set(), seenN = new Set();
  for (const c of kids) {
    const k = (c.key || "").toLowerCase(), n = c.name || "";
    if (!n) return owner + ": a subcode needs a name";
    if (k) {
      if (seenK.has(k)) return owner + ": duplicate subcode key '" + k + "'";
      seenK.add(k);
    }
    if (seenN.has(n)) return owner + ": duplicate subcode name '" + n + "'";
    seenN.add(n);
  }
  return null;
}

function validateHierarchy(codebook) {
  if (!codebook || !Array.isArray(codebook.groups))
    return "codebook must be an object with a groups list";
  for (const g of codebook.groups) {
    const scope = g.scope || "time";
    if (scope !== "time" && scope !== "episode")
      return "group '" + g.name + "': scope must be 'time' or 'episode'";
    for (const l of g.labels || []) {
      if (scope === "episode" && l.kind === "point")
        return "group '" + g.name + "': episode-scope groups cannot hold point labels";
      const kids = l.children;
      if (kids == null) continue;
      if (scope === "episode")
        return "label '" + l.name + "': episode-scope labels cannot have subcodes";
      const err = validateSubcodeList(kids, "label '" + l.name + "'");
      if (err) return err;
      // Both levels are live at once inside the parent span, so a second-level
      // key that repeats a first-level key of the same label could never fire.
      const level1 = new Set(kids.map(c => (c.key || "").toLowerCase()).filter(Boolean));
      for (const c of kids) {
        const grand = c.children;
        if (grand == null) continue;
        for (const gc of grand)
          if (gc.children && gc.children.length)
            return "subcode '" + gc.name + "': subcodes cannot nest further than two levels";
        const err2 = validateSubcodeList(grand, "subcode '" + c.name + "'");
        if (err2) return err2;
        for (const gc of grand) {
          const k = (gc.key || "").toLowerCase();
          if (k && level1.has(k))
            return "subcode '" + c.name + "': key '" + k
              + "' is already a first-level subcode key of '" + l.name + "'";
        }
      }
    }
  }
  return null;
}

// The subcodes of a label, or -- with `sub` -- the second-level subcodes of
// that label's subcode `sub`.
function subcodesFor(codebook, group, label, sub) {
  for (const g of codebook.groups)
    if (g.name === group)
      for (const l of g.labels || [])
        if (l.name === label) {
          const kids = l.children || [];
          if (sub == null) return kids;
          const c = kids.find(x => x.name === sub);
          return (c && c.children) || [];
        }
  return [];
}

// The parent span a subcode keypress refers to at time t: an OPEN span of that
// (group, label) wins (it is what the coder is inside right now); otherwise
// the closed span containing t -- and when overlapping parents across groups
// both match a shared child key, the one that started LATEST (innermost)
// wins. Returns {open: true, group} | {open: false, span} | null: the open
// record (S.open[group]) or the closed span is what the subcode lands on.
function activeParentSpanAt(it, open, t, group, label) {
  const o = open && open[group];
  if (o && o.label === label) return {open: true, group: group};
  let best = null;
  for (const sp of (it && it.spans) || []) {
    if (sp.group !== group || sp.label !== label || sp.t1 == null) continue;
    if (sp.t0 <= t && t <= sp.t1 && (!best || sp.t0 > best.t0)) best = sp;
  }
  return best ? {open: false, span: best} : null;
}

// The subcode key bindings live only while their parent is active at `t`:
// key -> {group, label, sub} for a first-level subcode, and -- once the active
// span carries a first-level subcode that has children of its own -- also
// key -> {group, label, sub, sub2} for that subcode's second level. Later
// parents in codebook order override -- and among simultaneously active
// parents the innermost (latest t0) wins, which armSubcodes resolves by
// scanning spans in on-screen order.
function armSubcodes(codebook, it, open, t) {
  const armed = {};
  const claims = [];   // {key, group, label, sub, t0}
  for (const g of codebook.groups) {
    if ((g.scope || "time") !== "time") continue;
    for (const l of g.labels || []) {
      if (!l.children || !l.children.length) continue;
      const hit = activeParentSpanAt(it, open, t, g.name, l.name);
      if (!hit) continue;
      const t0 = hit.open ? (open[g.name] ? open[g.name].t0 : -Infinity)
                          : hit.span.t0;
      const curSub = hit.open ? (open[g.name] || {}).sub : hit.span.sub;
      for (const c of l.children) {
        if (c.key)
          claims.push({key: c.key.toLowerCase(), group: g.name, label: l.name,
                       sub: c.name, t0: t0});
        if (c.name !== curSub) continue;
        for (const gc of c.children || [])
          if (gc.key)
            claims.push({key: gc.key.toLowerCase(), group: g.name, label: l.name,
                         sub: c.name, sub2: gc.name, t0: t0});
      }
    }
  }
  claims.sort((a, b) => a.t0 - b.t0);          // later (innermost) overwrites
  for (const c of claims) armed[c.key] = c;
  return armed;
}

// Toggle a subcode on `target` (a closed span, or an open-span record).
// Level 1 sets `sub`; level 2 sets `sub2`, which only exists under a `sub`.
// The same name again clears it; a different one replaces it. Whenever the
// first level changes or clears, the second level goes with it -- a `sub2`
// always belongs to the `sub` beside it. Returns the level's new value.
function setSub(target, level, name) {
  if (level === 2) {
    if (!target.sub) return undefined;
    if (target.sub2 === name) delete target.sub2;
    else target.sub2 = name;
    return target.sub2;
  }
  delete target.sub2;
  if (target.sub === name) delete target.sub;
  else target.sub = name;
  return target.sub;
}

// A subcode keypress: refine the parent span active at the playhead. On an
// OPEN parent the subcode is held and stamped when the span closes; on a
// closed parent it lands immediately. Pressing the same subcode again clears
// it (toggle), a different one replaces it.
function fireSub(sc) {
  const it = inter();
  const hit = activeParentSpanAt(it, S.open, now(), sc.group, sc.label);
  if (!hit) return false;
  const target = hit.open ? S.open[sc.group] : hit.span;
  const level = sc.sub2 ? 2 : 1;
  if (level === 2 && target.sub !== sc.sub) return false;
  snapshot();
  const val = setSub(target, level, level === 2 ? sc.sub2 : sc.sub);
  const path = sc.label + " ▸ " + (level === 2 ? sc.sub + " ▸ " : "");
  if (hit.open)
    toast(path + (val || "(no subcode)") + "  — applies when the span closes");
  else
    toast(path + (val || "(cleared)"));
  touch();
  return true;
}

// The second-pass worklist: every span carrying the given parent label,
// across all episodes in display order, then by start time. `onlyMissing`
// filters to spans still missing a subcode: no first level yet, or -- when
// the codebook is passed -- a first level that has children but no second
// level chosen. Items are {episode_id, idx}.
function reviewWorklist(annDoc, eps, group, label, onlyMissing, codebook) {
  const out = [];
  for (const ep of eps) {
    const r = (annDoc.episodes || {})[ep.episode_id];
    if (!r) continue;
    const items = [];
    (r.spans || []).forEach((sp, idx) => {
      if (sp.group !== group || sp.label !== label || sp.t1 == null) return;
      if (onlyMissing && sp.sub
          && (sp.sub2 || !codebook
              || !subcodesFor(codebook, group, label, sp.sub).length)) return;
      items.push({episode_id: ep.episode_id, idx: idx, t0: sp.t0});
    });
    items.sort((a, b) => a.t0 - b.t0);
    out.push(...items.map(x => ({episode_id: x.episode_id, idx: x.idx})));
  }
  return out;
}

// ---------------------------------------------------------------- measures
// JS twins of measures.py (window_clip / dominant_label / switch_count):
// the live summary and the export must never disagree. Keep in step.
function windowClip(spans, w0, w1) {
  const out = [];
  if (w0 == null || w1 == null || w1 <= w0) return out;
  for (const sp of spans) {
    if (sp.t1 == null) continue;
    const a = Math.max(sp.t0, w0), b = Math.min(sp.t1, w1);
    if (b > a) out.push([sp, a, b]);
  }
  return out;
}

function dominantLabel(perLabel, tiePolicy) {
  const ranked = Object.entries(perLabel).sort((x, y) => y[1] - x[1]);
  if (!ranked.length) return null;
  if (ranked.length > 1 && Math.abs(ranked[0][1] - ranked[1][1]) < 1e-3)
    return tiePolicy === "first" ? ranked[0][0] : null;
  return ranked[0][0];
}

function switchCount(spans, group, w0, w1) {
  const seq = windowClip(spans.filter(s => s.group === group), w0, w1)
    .sort((x, y) => x[1] - y[1])
    .map(x => x[0].label);
  let n = 0;
  for (let i = 1; i < seq.length; i++) if (seq[i] !== seq[i - 1]) n++;
  return n;
}

// ---------------------------------------------------------------- key remap
// Single gatekeeper for every key assignment the UI offers (add-label dialog
// and the keys tab). Returns null when the assignment is fine, else a
// human-readable refusal. ctx: {kind: "label"|"tool", selfRef, toolkeys,
// keymap, fixed} -- selfRef identifies the thing being re-keyed so its own
// current key never counts as a collision (a label's "group/name", or a tool
// action name).
function validateKey(key, ctx) {
  if (!key || key.length !== 1) return "a key is exactly one character";
  const k = key.toLowerCase();
  if (ctx.kind !== "sub" && (ctx.fixed || new Set()).has(k))
    return "'" + key + "' is a fixed key (playback / verdicts / actors)";
  const label = ctx.keymap ? ctx.keymap[k] : null;
  const labelRef = label ? label.group + "/" + label.label : null;
  if (ctx.kind === "sub") {
    // Subcode keys live in per-parent namespaces, active only inside their
    // parent span, so they may repeat across parents and may use digits --
    // but never shadow a top-level label or a tool key, whose global meaning
    // would silently die inside every parent span.
    if (label) return "'" + key + "' is the codebook label '" + label.label + "'";
    for (const tk of Object.keys(ctx.toolkeys || {}))
      if (ctx.toolkeys[tk] && tk.toLowerCase() === k)
        return "'" + key + "' is the '" + ctx.toolkeys[tk] + "' tool key";
    return null;
  }
  if (ctx.kind === "label") {
    if (label && labelRef !== ctx.selfRef) return "'" + key + "' is already " + label.label;
    for (const tk of Object.keys(ctx.toolkeys || {}))
      if (ctx.toolkeys[tk] && tk.toLowerCase() === k) return "'" + key + "' is the '" + ctx.toolkeys[tk] + "' tool key";
    return null;
  }
  // tool key: labels always win at dispatch, so a collision would dead-key the tool
  if (label) return "'" + key + "' is the codebook label '" + label.label + "'";
  for (const tk of Object.keys(ctx.toolkeys || {}))
    if (ctx.toolkeys[tk] && tk === key && ctx.toolkeys[tk] !== ctx.selfRef)
      return "'" + key + "' is already the '" + ctx.toolkeys[tk] + "' tool key";
  return null;
}
