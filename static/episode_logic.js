// Pure episode-model logic: time mapping, coverage, alignment math, exception
// predicates. No DOM. Extracted by name by tests/test_coder_logic.js.
//
// THE core convention (mirrors ep_to_src / src_to_ep in dataset.py):
//     source_local_time = episode_time * (1 + sync.drift) + mapping.offset
// drift defaults to 0, where this is exactly src = ep + offset (drift * 0
// multiplies by 1.0, which is exact -- v1 parity is preserved bit-for-bit).
// A nonzero drift corrects a clock that runs fast (>0) or slow (<0) relative
// to the episode timeline, set from two bookmark pairs (driftFromAnchors).
// epToSrc / srcToEp below are the only places that arithmetic may appear.
"use strict";

function epToSrc(t, mapping) {
  const d = mapping && mapping.sync && mapping.sync.drift || 0;
  return t * (1 + d) + (mapping && mapping.offset || 0);
}
function srcToEp(t, mapping) {
  const d = mapping && mapping.sync && mapping.sync.drift || 0;
  return (t - (mapping && mapping.offset || 0)) / (1 + d);
}

// The episode's own duration: t1 - t0 when both bounds are known, else null
// (the caller falls back to the primary source's extent).
function epDurationOf(ep) {
  if (!ep || ep.t1 == null || ep.t0 == null) return null;
  return ep.t1 - ep.t0;
}

// The interval of episode time a mapped source can actually show:
// [srcToEp(0), srcToEp(duration)] intersected with an optional explicit
// mapping.coverage. Returns null when the source has no known duration and
// no coverage.
function sourceCoverage(mapping, source) {
  let lo = null, hi = null;
  if (source && source.duration != null) {
    lo = srcToEp(0, mapping);
    hi = srcToEp(source.duration, mapping);
  }
  if (mapping && mapping.coverage) {
    const [c0, c1] = mapping.coverage;
    lo = lo == null ? c0 : Math.max(lo, c0);
    hi = hi == null ? c1 : Math.min(hi, c1);
  }
  return lo == null || hi == null ? null : [lo, Math.max(lo, hi)];
}

// Stretches of [t0, t1] episode time not covered by any of the given
// video-source mappings -> [[a,b], ...]. Sources with unknown extent are
// treated as covering nothing (a gap is a prompt to look, not a verdict).
function coverageGaps(t0, t1, mappings, sourcesById) {
  if (t0 == null || t1 == null || t1 <= t0) return [];
  const ivs = [];
  for (const m of mappings || []) {
    const s = sourcesById[m.source_id];
    if (!s || (s.type || "video") !== "video") continue;
    const cov = sourceCoverage(m, s);
    if (cov) ivs.push(cov);
  }
  ivs.sort((a, b) => a[0] - b[0]);
  const gaps = [];
  let at = t0;
  for (const [a, b] of ivs) {
    if (a > at) gaps.push([at, Math.min(a, t1)]);
    at = Math.max(at, b);
    if (at >= t1) break;
  }
  if (at < t1) gaps.push([at, t1]);
  return gaps.filter(([a, b]) => b - a > 1e-9 && a < t1);
}

// Bookmark sync: the user marked the same real-world instant at episode time
// `epT` (via an already-mapped source) and at local time `srcT` in the source
// being aligned. src = ep + offset  =>  offset = srcT - epT.
function offsetFromAnchors(epT, srcT) { return srcT - epT; }

// Drift from TWO bookmark pairs {epT, srcT} on the same source: the linear
// map through both. Returns {offset, drift} for epToSrc, or null when the
// anchors are too close (< 5 s of episode time) to estimate a slope, or the
// implied clock runs backwards / is off by more than 5% (almost certainly a
// mis-marked anchor, not drift -- real clock drift is parts per million).
function driftFromAnchors(a, b) {
  const dep = b.epT - a.epT;
  if (Math.abs(dep) < 5) return null;
  const scale = (b.srcT - a.srcT) / dep;
  if (!(scale > 0.95 && scale < 1.05)) return null;
  return {offset: a.srcT - a.epT * scale, drift: scale - 1};
}

// ---------------------------------------------------------------- flags
const EPISODE_FLAGS = ["missing_video", "split_recording", "partial_coverage",
                       "timestamp_uncertain", "manually_corrected"];

// Auto-computable flags, derived exactly like autoTag derives verdicts: the
// stored flags list holds the human's word; these are the machine's word,
// shown dimly and adoptable. Returns the auto set.
function autoEpisodeFlags(ep, sourcesById) {
  const auto = [];
  const vids = (ep.sources || []).filter(m => {
    const s = sourcesById[m.source_id];
    return s && (s.type || "video") === "video";
  });
  if (!vids.length) auto.push("missing_video");
  else if (coverageGaps(ep.t0, ep.t1, ep.sources, sourcesById).length)
    auto.push("partial_coverage");
  if (vids.length > 1) {
    // consecutive (non-overlapping) videos = a recording split across files
    const covs = vids.map(m => sourceCoverage(m, sourcesById[m.source_id]))
                     .filter(Boolean).sort((a, b) => a[0] - b[0]);
    for (let i = 1; i < covs.length; i++)
      if (covs[i][0] >= covs[i - 1][1] - 0.5) { auto.push("split_recording"); break; }
  }
  return auto;
}

// ---------------------------------------------------------------- exceptions
// One predicate drives the episodes-view filter AND the nav counters, so the
// two can never disagree. Returns a list of short reason strings ([] = clean).
function episodeExceptions(ep, sourcesById, cfg) {
  if (ep.deleted) return [];
  const out = [];
  if (ep.review) out.push("needs review");
  for (const f of ep.flags || []) out.push(f);
  for (const f of autoEpisodeFlags(ep, sourcesById))
    if (!(ep.flags || []).includes(f)) out.push(f + " (auto)");
  for (const m of ep.sources || []) {
    if (m.offset == null) out.push("unaligned: " + m.source_id);
    else if (m.sync && m.sync.method === "auto" && m.sync.low_confidence)
      out.push("low-confidence sync: " + m.source_id);
  }
  return out;
}

// ---------------------------------------------------------------- misc
function primaryMapping(ep) {
  return (ep && ep.sources || []).find(m => m.role === "primary") || null;
}

// ---------------------------------------------------------------- entities
// Generalized identity review (results/entities.json): entities are produced
// by ANY external plug-in (face clustering, speaker matching, hand-made CSVs
// -- the tool is agnostic to how), candidates propose that two entities are
// the same real-world one, and a human accepts or rejects each. Accepting b≈a
// records merged_into on b; nothing is ever deleted, so decisions are audit-
// able and reversible by hand.

// Follow merged_into links to the canonical entity id (cycle-safe).
function entityResolve(entDoc, eid) {
  const by = {};
  for (const e of (entDoc && entDoc.entities) || []) by[e.entity_id] = e;
  const seen = new Set();
  let cur = eid;
  while (by[cur] && by[cur].merged_into && !seen.has(cur)) {
    seen.add(cur);
    cur = by[cur].merged_into;
  }
  return cur;
}

function pendingEntityCandidates(entDoc) {
  return ((entDoc && entDoc.candidates) || []).filter(c =>
    (c.status || "pending") === "pending"
    // already the same entity (an earlier accept covered this pair)
    && entityResolve(entDoc, c.a) !== entityResolve(entDoc, c.b));
}

// Decide one candidate in place. Accepting merges b into a's canonical
// entity; both verdicts stamp who/when. Returns the candidate, or null.
function applyCandidate(entDoc, cid, accept, who, whenIso) {
  const c = ((entDoc && entDoc.candidates) || []).find(x => x.id === cid);
  if (!c) return null;
  c.status = accept ? "accepted" : "rejected";
  c.decided_by = who || "";
  c.decided_at = whenIso || "";
  if (accept) {
    const canon = entityResolve(entDoc, c.a);
    const loser = entityResolve(entDoc, c.b);
    if (canon !== loser) {
      const e = (entDoc.entities || []).find(x => x.entity_id === loser);
      if (e) e.merged_into = canon;
    }
  }
  return c;
}

// Split one source [0, duration] into episodes at the given local times.
// Returns [{t_in, t_out}] source-local intervals (the caller turns them into
// episodes with offset = t_in, t0 = 0).
function sliceSourceIntoEpisodes(duration, cuts) {
  const cs = (cuts || []).filter(c => c > 0 && c < duration).sort((a, b) => a - b);
  const edges = [0, ...cs, duration];
  const out = [];
  for (let i = 0; i + 1 < edges.length; i++)
    if (edges[i + 1] - edges[i] > 1e-9)
      out.push({t_in: edges[i], t_out: edges[i + 1]});
  return out;
}
