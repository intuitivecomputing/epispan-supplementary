// Exercises the span/verdict logic lifted verbatim out of coder.html, so the
// rules that are easy to get subtly wrong -- exclusive-group open/close, and
// the majority-span verdict -- are checked against the shipped source rather
// than a reimplementation of it.
//
//     node scripts/test_coder_logic.js
//
// Extracts named functions by brace-matching, then evaluates them in a scope
// where their few dependencies (S, now, snapshot, touch) are test doubles.

const fs = require("fs");
const path = require("path");

// The app is coder.html plus plain static JS files (no build step). Functions
// are extracted by NAME from the concatenation, so it does not matter which
// file a function lives in as long as the name is unique.
const ROOT = path.join(__dirname, "..");
const HTML = fs.readFileSync(path.join(ROOT, "coder.html"), "utf8");
const INLINE = [...HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).join("\n");
const STATICS = ["episode_logic.js", "coder_logic.js", "coder_ui.js",
                 "coder_media.js", "coder_episodes.js", "coder_tour.js"]
  .map(f => fs.readFileSync(path.join(ROOT, "static", f), "utf8")).join("\n");
const JS = INLINE + "\n" + STATICS;

function extract(name) {
  const at = JS.indexOf("function " + name + "(");
  if (at < 0) throw new Error("function not found in coder.html: " + name);
  let i = JS.indexOf("{", at), depth = 0;
  for (let j = i; j < JS.length; j++) {
    if (JS[j] === "{") depth++;
    else if (JS[j] === "}" && --depth === 0) return JS.slice(at, j + 1);
  }
  throw new Error("unbalanced braces reading " + name);
}

const SRC = ["autoTag", "refreshTags", "fireLabel", "closeOpenSpans", "cycleTag",
             "groupIsExclusive", "dedupeGroup", "dragBounds",
             "utteranceAt", "actorId", "actorInitials", "seedActors",
             "summarizeItem", "validateKey", "isEmptyRecord",
             "validateSubcodeList", "validateHierarchy", "subcodesFor",
             "activeParentSpanAt", "armSubcodes", "spanFromOpen", "setSub",
             "tourExportCommand",
             "epToSrc", "srcToEp", "epDurationOf", "sourceCoverage",
             "coverageGaps", "offsetFromAnchors", "driftFromAnchors",
             "autoEpisodeFlags",
             "episodeExceptions", "primaryMapping", "sliceSourceIntoEpisodes",
             "entityResolve", "pendingEntityCandidates", "applyCandidate",
             "fireSub", "reviewWorklist",
             "tourSteps", "tourCurRec", "tourFindMapping",
             "fmt", "fmtShort", "refreshEps"]
  .map(extract).join("\n");

// --- test doubles for the handful of globals those functions touch
let S, T;
const ctx = {};
const harness = new Function("S_ref", "hooks", `
  ${SRC}
  return {autoTag, refreshTags, fireLabel, closeOpenSpans, cycleTag};
`);

function reset(spans, openMap, tags) {
  S = {
    codebook: {groups: [
      {name: "group_a", exclusive: true, labels: [
        {key: "h", name: "alpha", kind: "span"}, {key: "k", name: "beta", kind: "span"}]},
      {name: "group_b", exclusive: true, labels: [
        {key: "n", name: "gamma", kind: "span"}, {key: "b", name: "delta", kind: "span"}]},
      {name: "marks", exclusive: true, labels: [
        {key: "x", name: "ping", kind: "point"}]},
    ]},
    keymap: {
      h: {group: "group_a", label: "alpha", kind: "span"},
      k: {group: "group_a", label: "beta", kind: "span"},
      n: {group: "group_b", label: "gamma", kind: "span"},
      b: {group: "group_b", label: "delta", kind: "span"},
      x: {group: "marks", label: "ping", kind: "point"},
    },
    open: openMap || {},
  };
  T = {
    start: 0, end: 100, end_post: null,
    spans: spans || [], events: [], tags: tags || {},
  };
  T_time = 0;
}
let T_time = 0;

// Rebuild the harness against the current S/T on every call, since the
// extracted source closes over these names by reference at eval time.
function api() {
  return new Function("S", "T", "NOW", "V", `
    const inter = () => T;
    const now = () => NOW.t;
    const v = V;
    const MIN_W = 0.02;
    const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
    const snapshot = () => {};
    const toast = () => {};
    const touch = () => { T.__touched = (T.__touched||0)+1; S.__t=(S.__t||0)+1; };
    const epAxisEnd = () => V.duration;
    const rec = () => S.__rec;
    ${SRC}
    return {autoTag, refreshTags, fireLabel, closeOpenSpans, cycleTag,
            groupIsExclusive, dedupeGroup, dragBounds,
            utteranceAt, actorId, actorInitials, seedActors,
            summarizeItem, validateKey, isEmptyRecord,
            validateHierarchy, subcodesFor, activeParentSpanAt, armSubcodes,
            spanFromOpen, setSub,
            epToSrc, srcToEp, epDurationOf, sourceCoverage, coverageGaps,
            offsetFromAnchors, driftFromAnchors, autoEpisodeFlags,
            episodeExceptions,
            primaryMapping, sliceSourceIntoEpisodes,
            entityResolve, pendingEntityCandidates, applyCandidate,
            fireSub, reviewWorklist,
            tourSteps, tourCurRec, tourFindMapping,
            fmt, fmtShort, refreshEps};
  `)(S, T, {get t() { return T_time; }}, {duration: 300});
}

// ---------------------------------------------------------------- assertions
let pass = 0, fail = 0;
function ok(cond, what, detail) {
  if (cond) { pass++; console.log("  PASS  " + what); }
  else { fail++; console.log("  FAIL  " + what + (detail ? "\n          " + detail : "")); }
}
function eq(a, b, what) { ok(JSON.stringify(a) === JSON.stringify(b), what, `got ${JSON.stringify(a)} want ${JSON.stringify(b)}`); }

// ================================================================ exclusivity
console.log("\nexclusive groups");
reset();
{
  const A = api();
  T_time = 10; A.fireLabel("h");                 // open alpha at 10
  T_time = 40; A.fireLabel("k");                 // switching closes alpha, opens beta
  eq(T.spans, [{group: "group_a", label: "alpha", t0: 10, t1: 40}],
     "pressing a sibling closes the open span at exactly that instant");
  eq(S.open.group_a, {label: "beta", t0: 40}, "and opens the sibling with no gap");
}
reset();
{
  const A = api();
  T_time = 10; A.fireLabel("h");
  T_time = 25; A.fireLabel("h");                 // same key = toggle off
  eq(T.spans, [{group: "group_a", label: "alpha", t0: 10, t1: 25}], "same key toggles the span closed");
  eq(S.open.group_a, undefined, "and leaves nothing open");
}
reset();
{
  const A = api();
  T_time = 10; A.fireLabel("h");
  T_time = 20; A.fireLabel("n");                 // different group: independent
  ok(S.open.group_a && S.open.group_b, "a second group opens without disturbing the first");
  T_time = 30; A.fireLabel("h", true);           // shift+h closes group_a only
  eq(S.open.group_a, undefined, "shift+key closes that group");
  ok(!!S.open.group_b, "and leaves the other group untouched");
}
reset();
{
  const A = api();
  T_time = 15; A.fireLabel("x");
  eq(T.events, [{group: "marks", label: "ping", t: 15}], "point labels stamp an event, not a span");
  eq(T.spans, [], "and never open a span");
}
reset([], {group_a: {label: "alpha", t0: 5}});
{
  const A = api();
  const n = A.closeOpenSpans(80);
  ok(n === 1 && T.spans[0].t1 === 80, "closeOpenSpans closes stragglers at the given time");
}

// ================================================================ verdict tags
console.log("\nverdict tags");
reset([
  {group: "group_a", label: "alpha", t0: 0, t1: 40},
  {group: "group_a", label: "beta", t0: 40, t1: 60},
]);
{
  const A = api();
  eq(A.autoTag(T, "group_a"), "alpha", "majority span wins (40s alpha vs 20s beta)");
  eq(A.autoTag(T, "group_b"), null, "an unlabeled group is null, not an arbitrary pick");
}
reset([
  {group: "group_a", label: "alpha", t0: 0, t1: 30},
  {group: "group_a", label: "beta", t0: 30, t1: 60},
]);
ok(api().autoTag(T, "group_a") === null, "an exact tie resolves to null");

reset([{group: "group_b", label: "delta", t0: 120, t1: 160}]);
T.end = 100; T.end_post = 200;
ok(api().autoTag(T, "group_b") === null,
   "a span living entirely in the post-order stretch does not drive the verdict");

reset([{group: "group_a", label: "beta", t0: 80, t1: 140}]);
T.end = 100; T.end_post = 200;
{
  const A = api();
  eq(A.autoTag(T, "group_a"), "beta", "a span straddling `end` still counts...");
  // 20s inside [80,100] is all that should be credited; verify by adding a rival
  T.spans.push({group: "group_a", label: "alpha", t0: 60, t1: 85});
  eq(A.autoTag(T, "group_a"), "alpha",
     "...but only for the part inside the interaction (25s alpha beats 20s clipped beta)");
}

reset([{group: "group_a", label: "alpha", t0: 0, t1: 40}]);
{
  const A = api();
  A.refreshTags(T);
  eq(T.tags.group_a, {value: "alpha", auto: "alpha", edited: false}, "auto tag is seeded live");
  T.spans.push({group: "group_a", label: "beta", t0: 40, t1: 95});
  A.refreshTags(T);
  eq(T.tags.group_a.value, "beta", "auto tag follows the spans while untouched");
  T.tags.group_a.edited = true; T.tags.group_a.value = "alpha";
  T.spans.push({group: "group_a", label: "beta", t0: 95, t1: 99});
  A.refreshTags(T);
  eq(T.tags.group_a.value, "alpha", "an overridden tag stops tracking the spans");
  eq(T.tags.group_a.auto, "beta", "but the auto value is still recorded for override-rate analysis");
}

// ============================================== no overlap in exclusive groups
console.log("\nexclusive groups never overlap");
// The reported bug: dragging beta's start earlier ran it straight through alpha.
reset([
  {group: "group_a", label: "alpha", t0: 0, t1: 50},
  {group: "group_a", label: "beta", t0: 50, t1: 90},
]);
{
  const A = api();
  const [lo, hi] = A.dragBounds(T, T.spans[1], "l");
  ok(lo >= 0.02 - 1e-9, "left-edge drag is bounded by the preceding span, not by 0",
     `lo=${lo}`);
  T.spans[1].t0 = 30;                    // drag beta's start back into alpha
  A.dedupeGroup(T, 1);
  eq([T.spans[0].t0, T.spans[0].t1], [0, 30], "the preceding span's END follows, staying flush");
  eq([T.spans[1].t0, T.spans[1].t1], [30, 90], "and the dragged span keeps what you asked for");
  ok(T.spans[0].t1 === T.spans[1].t0, "flush: no gap and no overlap");
}
reset([
  {group: "group_a", label: "alpha", t0: 0, t1: 50},
  {group: "group_a", label: "beta", t0: 50, t1: 90},
]);
{
  const A = api();                        // now the mirror case: drag an end right
  T.spans[0].t1 = 70;
  A.dedupeGroup(T, 0);
  eq([T.spans[1].t0, T.spans[1].t1], [70, 90], "a following span's START is pushed out instead");
}
reset([
  {group: "group_a", label: "alpha", t0: 40, t1: 50},
  {group: "group_a", label: "beta", t0: 50, t1: 90},
]);
{
  const A = api();
  const [lo] = A.dragBounds(T, T.spans[1], "l");
  ok(Math.abs(lo - 40.02) < 1e-9,
     "the bound leaves the neighbour MIN_W wide, so a drag can never erase it", `lo=${lo}`);
}
reset([
  {group: "group_a", label: "alpha", t0: 40, t1: 50},
  {group: "group_a", label: "beta", t0: 50, t1: 90},
]);
{
  const A = api();                        // keyboard re-coding CAN fully cover one
  T.spans[1].t0 = 10;
  const gone = A.dedupeGroup(T, 1);
  eq(gone, ["alpha"], "a fully-covered span is removed rather than left overlapping");
  eq(T.spans.length, 1, "and really is gone from the list");
}
reset([
  {group: "group_b", label: "gamma", t0: 0, t1: 50},
  {group: "group_a", label: "alpha", t0: 20, t1: 60},
]);
{
  const A = api();
  A.dedupeGroup(T, 1);
  eq([T.spans[0].t0, T.spans[0].t1], [0, 50],
     "spans in DIFFERENT groups still overlap freely -- that is the whole point");
}
reset([{group: "group_a", label: "alpha", t0: 0, t1: 50}]);
S.codebook.groups[0].exclusive = false;
{
  const A = api();
  T.spans.push({group: "group_a", label: "beta", t0: 20, t1: 60});
  A.dedupeGroup(T, 1);
  eq([T.spans[0].t0, T.spans[0].t1], [0, 50],
     "a non-exclusive group is left alone even within one group");
}

console.log("\ntag cycling");
reset([{group: "group_a", label: "alpha", t0: 0, t1: 40}]);
{
  const A = api();
  A.refreshTags(T);
  A.cycleTag(0); eq([T.tags.group_a.value, T.tags.group_a.edited], ["alpha", true], "first press overrides to the first value");
  A.cycleTag(0); eq([T.tags.group_a.value, T.tags.group_a.edited], ["beta", true], "next press advances");
  A.cycleTag(0); eq([T.tags.group_a.value, T.tags.group_a.edited], ["alpha", false], "wrapping past the end releases back to auto");
}

// ================================================================ utteranceAt
console.log("\nutterance lookup");
reset();
{
  const A = api();
  const U = [{t0: 0, t1: 2}, {t0: 2, t1: 4}, {t0: 5, t1: 6}];
  eq(A.utteranceAt(U, 1, null), 0, "hit inside the first utterance");
  eq(A.utteranceAt(U, 2, null), 1, "a boundary belongs to the utterance it starts");
  eq(A.utteranceAt(U, 4.5, null), -1, "a gap between utterances is -1, not a neighbour");
  eq(A.utteranceAt(U, -1, null), -1, "before the first is -1");
  eq(A.utteranceAt(U, 10, null), -1, "after the last is -1");
  eq(A.utteranceAt(U, 2.1, 0), 1, "warm start advances to the next row");
  for (const t of [0, 1.9, 2, 3.7, 4.2, 5, 5.5, 7])
    ok(A.utteranceAt(U, t, 1) === A.utteranceAt(U, t, null),
       "warm-started lookup agrees with cold lookup at t=" + t);
  eq(A.utteranceAt([{t0: null, t1: null}], 1, null), -1, "an untimed transcript never matches");
  eq(A.utteranceAt([], 1, null), -1, "an empty transcript never matches");
}

// ================================================================ actors
console.log("\nactor seeding + attribution");
reset();
{
  const A = api();
  const utts = [{speaker: "P1"}, {speaker: "robot"}, {speaker: "P1"}, {speaker: ""}];
  const actors = A.seedActors(utts, ["#111111", "#222222"]);
  eq(actors.length, 2, "one actor per distinct speaker; blanks are skipped");
  eq(actors.map(a => a.id), ["p1", "robot"], "ids are stable slugs in first-appearance order");
  ok(actors.every(a => a.source === "transcript" && !a.interest),
     "seeded actors are marked transcript-sourced with no interest");
  const dup = A.seedActors([{speaker: "P 1"}, {speaker: "P-1"}], ["#111111"]);
  ok(dup[0].id !== dup[1].id, "colliding slugs are disambiguated", JSON.stringify(dup.map(a => a.id)));
}
reset();
{
  const A = api();
  S.activeActor = "p1";
  T_time = 10; A.fireLabel("h");
  T_time = 20; A.fireLabel("h");
  eq(T.spans[0].actor, "p1", "a span records the actor active when it was OPENED");
  S.activeActor = null;
  T_time = 30; A.fireLabel("h");
  T_time = 40; A.fireLabel("h");
  ok(!("actor" in T.spans[1]), "no active actor -> the span carries no actor key");
  S.activeActor = "robot";
  T_time = 50; A.fireLabel("x");
  eq(T.events[0].actor, "robot", "point events record the active actor too");
}
reset();
{
  const A = api();
  S.activeActor = "p1";
  T_time = 10; A.fireLabel("h");
  S.activeActor = "robot";              // switch actors while the span is open
  T_time = 20; A.fireLabel("h");
  eq(T.spans[0].actor, "p1", "switching actors mid-span keeps the opener's actor");
}

// ================================================================ summary
console.log("\nsummary");
reset([
  {group: "group_a", label: "alpha", t0: 0, t1: 40},
  {group: "group_a", label: "alpha", t0: 90, t1: 120},   // 10s inside [0,100]
  {group: "group_b", label: "gamma", t0: 10, t1: 20},
]);
{
  const A = api();
  T.events.push({group: "marks", label: "ping", t: 5});
  const sum = A.summarizeItem(T, S.codebook);
  const ga = sum.groups.find(g => g.name === "group_a").labels[0];
  eq([ga.n, ga.seconds], [2, 50], "counts every span but clips seconds to the segment");
  eq(sum.groups.find(g => g.name === "marks").labels[0],
     {label: "ping", n: 1, seconds: null}, "point labels report a count, no seconds");
  eq(sum.events, 1, "event total is carried");
}

// ================================================================ validateKey
console.log("\nkey validation");
reset();
{
  const A = api();
  const ctx = {kind: "label", selfRef: null, toolkeys: {d: "done"},
               keymap: S.keymap, fixed: new Set(["0", "tab"])};
  ok(A.validateKey("hh", ctx) !== null, "two characters are refused");
  ok(A.validateKey("0", ctx) !== null, "fixed keys are refused");
  ok(A.validateKey("h", ctx) !== null, "a key already held by a label is refused");
  ok(A.validateKey("d", ctx) !== null, "a key held by a tool binding is refused");
  ok(A.validateKey("h", Object.assign({}, ctx, {selfRef: "group_a/alpha"})) === null,
     "a label keeps its own key without a false collision");
  ok(A.validateKey("z", ctx) === null, "a free key is accepted");
  const tctx = {kind: "tool", selfRef: "done", toolkeys: {d: "done", s: "skip"},
                keymap: S.keymap, fixed: new Set()};
  ok(A.validateKey("h", tctx) !== null, "a tool key may not shadow a label (labels win at dispatch)");
  ok(A.validateKey("s", tctx) !== null, "a tool key may not take another action's key");
  ok(A.validateKey("d", tctx) === null, "a tool action keeps its own key");
}

// ============================================== empty-record mirror fixtures
// MIRRORED in scripts/test_server_logic.py (TestEmptyRecordMirror): the same
// v2 records must get the same verdict from isEmptyRecord (JS) and
// dataset.is_empty_record_v2 (Python), or the shrink guard misfires.
// Change BOTH files together.
console.log("\nempty-record mirror (v2)");
{
  const A = api();
  const base = () => ({status: "new", flagged: false, note: "",
                       actors: [], active_actor: null,
                       spans: [], events: [], tags: {}, episode_tags: {},
                       windows: [], bounds_edited: {t0: false, t1: false},
                       provenance: {annotator: "c1", created: "x", modified: "y"}});
  const cases = [];
  cases.push(["merely opened (provenance stamps alone are not work)", base(), true]);
  let r = base();
  r.actors = [{id: "p1", name: "P1", source: "transcript", interest: false}];
  cases.push(["transcript-seeded roster only", r, true]);
  r = base();
  r.actors = [{id: "x", name: "X", source: "manual", interest: false}];
  cases.push(["manually added actor", r, false]);
  r = base();
  r.actors = [{id: "p1", name: "P1", source: "transcript", interest: true}];
  cases.push(["person of interest marked", r, false]);
  r = base();
  r.active_actor = "p1";
  cases.push(["active actor chosen", r, false]);
  r = base();
  r.spans.push({group: "g", label: "l", t0: 1, t1: 2});
  cases.push(["a coded span", r, false]);
  r = base();
  r.windows.push({id: "w1", name: "post", t0: 1, t1: 2});
  cases.push(["a named window", r, false]);
  r = base();
  r.bounds_edited.t1 = true;
  cases.push(["edited bounds", r, false]);
  r = base();
  r.episode_tags = {fmt: {value: "solo", edited: true}};
  cases.push(["episode tag set", r, false]);
  r = base();
  r.status = "done";
  cases.push(["status done", r, false]);
  for (const [what, rc, want] of cases)
    eq(A.isEmptyRecord(rc), want, "isEmptyRecord: " + what);
}

// ================================================================ episode time
console.log("\nepisode time mapping");
{
  const A = api();
  const m = {source_id: "b", offset: 12.5};
  eq(A.epToSrc(10, m), 22.5, "src = ep + offset");
  eq(A.srcToEp(22.5, m), 10, "ep = src - offset");
  for (const t of [0, 1.25, 99.9])
    ok(A.srcToEp(A.epToSrc(t, m), m) === t, "round-trip is exact at t=" + t);
  eq(A.epToSrc(7, {offset: 0}), 7, "offset 0 is the identity (v1 parity)");
  eq(A.epToSrc(7, null), 7, "no mapping behaves as offset 0");
  eq(A.epDurationOf({t0: 2, t1: 10}), 8, "episode duration from bounds");
  eq(A.epDurationOf({t0: 2, t1: null}), null, "unknown end -> null");
  eq(A.offsetFromAnchors(30, 41.5), 11.5,
     "bookmark: marking ep 30 == src-local 41.5 gives offset 11.5");
}

// ---- clock drift (fixtures MIRRORED in test_dataset.py: ep_to_src/src_to_ep)
{
  const A = api();
  const near = (a, b, what) => ok(Math.abs(a - b) < 1e-9, what, `got ${a} want ${b}`);
  const md = {offset: 10, sync: {drift: 0.001}};
  near(A.epToSrc(100, md), 110.1, "drift: src = ep*(1+d) + offset");
  near(A.srcToEp(110.1, md), 100, "drift: srcToEp inverts");
  near(A.epToSrc(50, {offset: -5, sync: {drift: -0.002}}), 44.9,
       "negative drift: a slow clock");
  ok(A.epToSrc(7, {offset: 12.5, sync: {}}) === 19.5,
     "no drift key -> bit-exact v1 arithmetic");
  const d2 = A.driftFromAnchors({epT: 10, srcT: 11.5}, {epT: 610, srcT: 612.1});
  near(d2.drift, 0.001, "two anchors 600s apart: drift 0.001 (60ms/min)");
  near(d2.offset, 1.49, "and the offset that passes through both");
  near(A.epToSrc(610, {offset: d2.offset, sync: {drift: d2.drift}}), 612.1,
       "the fitted map reproduces the second anchor");
  eq(A.driftFromAnchors({epT: 10, srcT: 11}, {epT: 12, srcT: 13}), null,
     "anchors under 5s apart: refused");
  eq(A.driftFromAnchors({epT: 10, srcT: 11.5}, {epT: 110, srcT: 131.5}), null,
     "implied 20% clock error: refused (a mis-marked anchor)");
  eq(A.driftFromAnchors({epT: 10, srcT: 50}, {epT: 110, srcT: 40}), null,
     "clock running backwards: refused");
}

// ---- entity review
{
  const A = api();
  const doc = {version: 1, entities: [
    {entity_id: "e1", name: "P01", episode_id: "epA"},
    {entity_id: "e2", name: "P01", episode_id: "epB"},
    {entity_id: "e3", name: "P02", episode_id: "epC"}],
    candidates: [
      {id: "c1", a: "e1", b: "e2", status: "pending"},
      {id: "c2", a: "e2", b: "e3", status: "pending"}]};
  eq(A.pendingEntityCandidates(doc).length, 2, "both candidates start pending");
  const c = A.applyCandidate(doc, "c1", true, "c1", "2026-09-24T00:00:00");
  eq(c.status, "accepted", "accept marks the candidate");
  eq(c.decided_by, "c1", "and stamps who decided");
  eq(doc.entities[1].merged_into, "e1", "the losing entity records merged_into");
  eq(A.entityResolve(doc, "e2"), "e1", "resolution follows the merge");
  eq(A.pendingEntityCandidates(doc).length, 1, "the decided candidate leaves the queue");
  A.applyCandidate(doc, "c2", true, "c1", "");
  eq(A.entityResolve(doc, "e3"), "e1", "chained merges resolve to the root");
  doc.candidates.push({id: "c3", a: "e1", b: "e3", status: "pending"});
  eq(A.pendingEntityCandidates(doc).length, 0,
     "a candidate whose pair is already merged is not re-asked");
  eq(A.applyCandidate(doc, "nope", true), null, "unknown candidate id -> null");
}
{
  const A = api();
  const byId = {a: {source_id: "a", type: "video", duration: 60},
                b: {source_id: "b", type: "video", duration: 30},
                t: {source_id: "t", type: "transcript"}};
  const maps = [{source_id: "a", role: "primary", offset: 0},
                {source_id: "b", role: "secondary", offset: -40}];  // b covers [40,70]
  eq(A.sourceCoverage(maps[1], byId.b), [40, 70], "coverage = source extent in episode time");
  eq(A.coverageGaps(0, 80, maps, byId), [[70, 80]], "gap after every video ends");
  eq(A.coverageGaps(0, 60, maps, byId), [], "fully covered window has no gaps");
  eq(A.coverageGaps(0, 80, [maps[1]], byId), [[0, 40], [70, 80]],
     "gaps before and after a late-starting source");
  eq(A.coverageGaps(0, 10, [{source_id: "t", role: "primary", offset: 0}], byId),
     [[0, 10]], "non-video sources cover nothing");
  const flags = A.autoEpisodeFlags({t0: 0, t1: 80, sources: maps}, byId);
  ok(flags.includes("partial_coverage"), "partial coverage auto-flag fires");
  ok(A.autoEpisodeFlags({t0: 0, t1: 80, sources: []}, byId).includes("missing_video"),
     "no video sources -> missing_video");
  eq(A.sliceSourceIntoEpisodes(100, [30, 70]),
     [{t_in: 0, t_out: 30}, {t_in: 30, t_out: 70}, {t_in: 70, t_out: 100}],
     "split-chaptering slices a source at the cut points");
  eq(A.primaryMapping({sources: maps}).source_id, "a", "primaryMapping finds the primary");
}

// ================================================================ subcodes
console.log("\nsubcode firing + review worklist");
reset([{group: "group_a", label: "alpha", t0: 10, t1: 40}]);
{
  const A = api();
  T_time = 20;
  ok(A.fireSub({group: "group_a", label: "alpha", sub: "s1"}), "fireSub lands inside the parent");
  eq(T.spans[0].sub, "s1", "closed parent span gets the subcode");
  A.fireSub({group: "group_a", label: "alpha", sub: "s1"});
  ok(!("sub" in T.spans[0]), "same subcode again toggles it off");
  A.fireSub({group: "group_a", label: "alpha", sub: "s1"});
  A.fireSub({group: "group_a", label: "alpha", sub: "s2"});
  eq(T.spans[0].sub, "s2", "a different subcode replaces");
  T_time = 60;
  ok(!A.fireSub({group: "group_a", label: "alpha", sub: "s1"}), "outside the parent: refused");
}
reset();
{
  const A = api();
  T_time = 10; A.fireLabel("h");
  A.fireSub({group: "group_a", label: "alpha", sub: "s1"});   // on the OPEN span
  T_time = 30; A.fireLabel("h");
  eq(T.spans[0].sub, "s1", "a subcode chosen while open is stamped at close");
}
reset();
{
  // every close path keeps what was chosen while the span was open
  const A = api();
  S.open.group_a = {label: "alpha", t0: 5, actor: "p1", sub: "s1", sub2: "d1"};
  eq(A.spanFromOpen("group_a", S.open.group_a, 9),
     {group: "group_a", label: "alpha", t0: 5, t1: 9, actor: "p1", sub: "s1", sub2: "d1"},
     "spanFromOpen carries actor and both subcode levels");
  eq(A.spanFromOpen("group_a", {label: "alpha", t0: 5, sub2: "d1"}, 9).sub2, undefined,
     "a second level without its first is not carried");
  eq(A.closeOpenSpans(12), 1, "closeOpenSpans closes the open span");
  eq([T.spans[0].sub, T.spans[0].sub2], ["s1", "d1"],
     "closeOpenSpans keeps a pending subcode (it used to drop it)");
}
reset([{group: "group_a", label: "alpha", t0: 10, t1: 40}]);
{
  // second level: lives under a first-level subcode, and goes when it does
  const A = api();
  T_time = 20;
  const lvl2 = {group: "group_a", label: "alpha", sub: "s1", sub2: "d1"};
  ok(!A.fireSub(lvl2), "a second-level key is refused before its first level is set");
  A.fireSub({group: "group_a", label: "alpha", sub: "s1"});
  ok(A.fireSub(lvl2), "second level lands once its parent subcode is set");
  eq([T.spans[0].sub, T.spans[0].sub2], ["s1", "d1"], "both levels stored on the span");
  A.fireSub(lvl2);
  ok(!("sub2" in T.spans[0]) && T.spans[0].sub === "s1", "same second-level key toggles only that level");
  A.fireSub(lvl2);
  A.fireSub({group: "group_a", label: "alpha", sub: "s2"});
  eq([T.spans[0].sub, T.spans[0].sub2], ["s2", undefined],
     "changing the first level clears the second");
  const o = {sub: "s1", sub2: "d1"};
  A.setSub(o, 1, "s1");
  eq(o, {}, "setSub: toggling the first level off clears both");
  eq(A.setSub({}, 2, "d1"), undefined, "setSub: no second level without a first");
}
{
  const A = api();
  const eps = [{episode_id: "e1"}, {episode_id: "e2"}];
  const ann = {episodes: {
    e1: {spans: [{group: "g", label: "V", t0: 5, t1: 9},
                 {group: "g", label: "V", t0: 1, t1: 3, sub: "done"},
                 {group: "g", label: "other", t0: 0, t1: 2}]},
    e2: {spans: [{group: "g", label: "V", t0: 0, t1: 2}]},
  }};
  eq(A.reviewWorklist(ann, eps, "g", "V", false).length, 3, "worklist finds every parent span");
  const missing = A.reviewWorklist(ann, eps, "g", "V", true);
  eq(missing.length, 2, "onlyMissing skips spans that already have a subcode");
  eq(missing[0], {episode_id: "e1", idx: 0}, "episode order first, then t0 order");
  // with the codebook: a subcode that HAS a second level is still missing one
  const cb2 = {groups: [{name: "g", labels: [{name: "V", children: [
    {key: "1", name: "done", children: [{key: "j", name: "deep"}]},
    {key: "2", name: "flat"}]}]}]};
  eq(A.reviewWorklist(ann, eps, "g", "V", true, cb2).length, 3,
     "a first level whose second level is unset still needs review");
  ann.episodes.e1.spans[1].sub2 = "deep";
  eq(A.reviewWorklist(ann, eps, "g", "V", true, cb2).length, 2,
     "both levels set: no longer missing");
  ann.episodes.e1.spans[0].sub = "flat";
  eq(A.reviewWorklist(ann, eps, "g", "V", true, cb2).length, 1,
     "a subcode with no second level is complete on its own");
  delete ann.episodes.e1.spans[0].sub;
  delete ann.episodes.e1.spans[1].sub2;
  const sub = {kind: "sub", selfRef: null, toolkeys: {d: "done"},
               keymap: {h: {group: "g", label: "x"}}, fixed: new Set(["1"])};
  ok(A.validateKey("1", sub) === null, "a subcode MAY use a digit (contextual namespace)");
  ok(A.validateKey("h", sub) !== null, "a subcode may not shadow a top-level label");
  ok(A.validateKey("d", sub) !== null, "a subcode may not shadow a tool key");
}

// ================================================================ hierarchy
// MIRRORED with dataset.validate_hierarchy fixtures in scripts/test_dataset.py.
console.log("\ncodebook hierarchy");
{
  const A = api();
  const cbGood = {groups: [{name: "g", labels: [
    {key: "v", name: "V", kind: "span",
     children: [{key: "1", name: "sub1"}, {key: "2", name: "sub2"}]}]}]};
  ok(A.validateHierarchy(cbGood) === null, "a one-level hierarchy is accepted");
  const two = JSON.parse(JSON.stringify(cbGood));
  two.groups[0].labels[0].children[0].children = [{key: "j", name: "x"}, {key: "k", name: "y"}];
  ok(A.validateHierarchy(two) === null, "a two-level hierarchy is accepted");
  const deep = JSON.parse(JSON.stringify(two));
  deep.groups[0].labels[0].children[0].children[0].children = [{name: "z"}];
  ok(/nest/.test(A.validateHierarchy(deep)), "depth-3 nesting is refused");
  const clash = JSON.parse(JSON.stringify(two));
  clash.groups[0].labels[0].children[0].children[0].key = "2";
  ok(/first-level subcode key/.test(A.validateHierarchy(clash)),
     "a second-level key repeating a first-level key of the same label is refused");
  const dup2 = JSON.parse(JSON.stringify(two));
  dup2.groups[0].labels[0].children[0].children[1].name = "x";
  ok(/duplicate subcode name/.test(A.validateHierarchy(dup2)), "duplicate second-level names refused");
  eq(A.subcodesFor(two, "g", "V", "sub1").map(c => c.name), ["x", "y"],
     "subcodesFor with a subcode returns its second level");
  eq(A.subcodesFor(two, "g", "V", "sub2"), [], "a subcode without children has no second level");
  const dup = JSON.parse(JSON.stringify(cbGood));
  dup.groups[0].labels[0].children[1].key = "1";
  ok(/duplicate subcode key/.test(A.validateHierarchy(dup)), "duplicate sibling keys refused");
  const epPt = {groups: [{name: "e", scope: "episode",
                          labels: [{name: "solo", kind: "point"}]}]};
  ok(/point/.test(A.validateHierarchy(epPt)), "episode-scope point labels refused");
  eq(A.subcodesFor(cbGood, "g", "V").map(c => c.name), ["sub1", "sub2"], "subcodesFor finds children");
  eq(A.subcodesFor(cbGood, "g", "nope"), [], "unknown label has no children");
}

// ================================================================ subcode arming
console.log("\nsubcode arming");
reset([
  {group: "group_a", label: "alpha", t0: 10, t1: 40},
]);
{
  const A = api();
  S.codebook.groups[0].labels[0].children = [{key: "1", name: "s1"}];
  S.codebook.groups[1].labels[0].children = [{key: "1", name: "z1"}];  // shared key
  // closed parent containing t
  let hit = A.activeParentSpanAt(T, {}, 20, "group_a", "alpha");
  ok(hit && !hit.open && hit.span.t0 === 10, "closed parent span found at t");
  ok(A.activeParentSpanAt(T, {}, 50, "group_a", "alpha") === null, "outside the span: nothing");
  // open parent wins over closed
  hit = A.activeParentSpanAt(T, {group_a: {label: "alpha", t0: 15}}, 20, "group_a", "alpha");
  ok(hit && hit.open, "an open parent span wins over a closed one");
  // arming: only alpha active at 20 -> key 1 maps to s1
  let armed = A.armSubcodes(S.codebook, T, {}, 20);
  eq(armed["1"] && armed["1"].sub, "s1", "child key armed inside its parent");
  eq(A.armSubcodes(S.codebook, T, {}, 60)["1"], undefined, "child key dead outside its parent");
  // overlapping parents sharing key 1: innermost (later t0) wins
  T.spans.push({group: "group_b", label: "gamma", t0: 18, t1: 30});
  armed = A.armSubcodes(S.codebook, T, {}, 20);
  eq(armed["1"].sub, "z1", "with overlapping parents the innermost (latest start) wins");
}
reset([{group: "group_a", label: "alpha", t0: 10, t1: 40}]);
{
  // second-level keys arm only once the span carries their parent subcode
  const A = api();
  S.codebook.groups[0].labels[0].children = [
    {key: "1", name: "s1", children: [{key: "j", name: "d1"}]},
    {key: "2", name: "s2"}];
  eq(A.armSubcodes(S.codebook, T, {}, 20)["j"], undefined, "second level dead before its first is set");
  T.spans[0].sub = "s1";
  let armed = A.armSubcodes(S.codebook, T, {}, 20);
  eq([armed["j"].sub, armed["j"].sub2], ["s1", "d1"], "second level armed under its subcode");
  ok(armed["1"] && armed["2"] && !armed["1"].sub2, "first-level keys stay armed alongside");
  T.spans[0].sub = "s2";
  eq(A.armSubcodes(S.codebook, T, {}, 20)["j"], undefined, "another subcode: that second level is dead");
  armed = A.armSubcodes(S.codebook, {spans: []}, {group_a: {label: "alpha", t0: 15, sub: "s1"}}, 20);
  eq(armed["j"] && armed["j"].sub2, "d1", "an OPEN span's pending subcode arms its second level");
}

// ================================================================ tutorial
console.log("\ntutorial step table");
{
  const A = api();
  const steps = A.tourSteps();
  ok(steps.length >= 10 && steps.length <= 16,
     "a reasonable number of steps (" + steps.length + ")");
  const ids = steps.map(s => s.id);
  eq(new Set(ids).size, ids.length, "step ids are unique");
  ok(steps.every(s => s.title && s.body && Array.isArray(s.targets)),
     "every step has a title, body and targets list");
  ok(steps.slice(0, -1).every(s => typeof s.advanceWhen === "function"),
     "every step but the last auto-advances");
  eq(steps[steps.length - 1].advanceWhen, null, "the finish card is manual");

  const by = Object.fromEntries(steps.map(s => [s.id, s]));
  ok(!by.welcome.advanceWhen({}, {modalOpen: true}),
     "welcome waits while the identity modal is open");
  ok(by.welcome.advanceWhen({}, {modalOpen: false}), "and advances when it closes");
  ok(typeof by.welcome.onBack === "function",
     "going back to welcome reopens the identity editor");
  ok(typeof by["add-label"].hint === "function"
     && typeof by.verdicts.hint === "function",
     "add-label and verdicts carry live correction hints");
  {
    const km = {a: 1, b: 1, c: 1, d: 1, x: 1};
    ok(!by["add-label"].advanceWhen({keymap: km}, {modalOpen: false}),
       "add-label requires the new label to be on key w");
    ok(by["add-label"].advanceWhen({keymap: Object.assign({w: 1}, km)},
                                   {modalOpen: false}),
       "and fires once w is bound");
    eq(by["add-label"].hint({keymap: km}, {modalOpen: false}), "",
       "first hint call only takes the baseline");
    const off = Object.assign({q: 1}, km);
    ok(by["add-label"].hint({keymap: off}, {modalOpen: false})
         .indexOf("[q]") >= 0,
       "a label added on the wrong key is called out by name");
    eq(by["add-label"].hint({keymap: Object.assign({w: 1}, off)},
                            {modalOpen: false}), "",
       "the hint clears once w exists");
  }

  const fakeEp = {episode_id: "e1", sources: [{source_id: "a", role: "primary"}]};
  const fake = {i: 0, eps: [fakeEp], ann: {episodes: {e1: {spans: []}}},
                open: {}, keymap: {}, view: "coder", grid: false};
  ok(!by["open-span"].advanceWhen(fake), "open-span waits for an open span");
  fake.open.g = {label: "x", t0: 1};
  ok(by["open-span"].advanceWhen(fake), "and fires when one opens");
  ok(!by["close-span"].advanceWhen(fake), "close-span needs a finished span");
  fake.ann.episodes.e1.spans.push({group: "g", label: "x", t0: 1, t1: null});
  ok(!by["close-span"].advanceWhen(fake), "an open-ended span does not count");
  fake.ann.episodes.e1.spans[0].t1 = 4;
  ok(by["close-span"].advanceWhen(fake), "a closed span does");
  ok(!by.subcode.advanceWhen(fake), "subcode waits for a sub");
  fake.ann.episodes.e1.spans[0].sub = "Sub-Label 1";
  ok(by.subcode.advanceWhen(fake), "and fires once a span carries one");

  fake.eps.push({episode_id: "t1", origin: {method: "event_log"}, review: true,
                 sources: [{source_id: "b", role: "primary"}]});
  ok(!by["accept-suggestion"].advanceWhen(fake),
     "accept-suggestion waits while the suggestion is unreviewed");
  fake.eps[1].review = false;
  ok(by["accept-suggestion"].advanceWhen(fake), "and fires on accept");

  ok(!by.align.advanceWhen(fake), "align waits for a synced secondary");
  fake.eps[0].sources.push({source_id: "c", role: "secondary",
                            sync: {method: "bookmark"}});
  ok(by.align.advanceWhen(fake), "bookmark sync satisfies it");
  fake.eps[0].sources[1].sync.method = "auto";
  ok(by.align.advanceWhen(fake), "auto-align satisfies it too");
  ok(by.attach.advanceWhen(fake), "attach fires once an episode has 2 sources");

  ok(!by["flip-grid"].advanceWhen(fake), "flip-grid needs the grid on");
  fake.grid = true;
  ok(by["flip-grid"].advanceWhen(fake), "and fires in coder view with grid on");

  eq(A.tourCurRec(fake), fake.ann.episodes.e1, "tourCurRec finds the record");
  eq(A.tourFindMapping(fake, "e1", "c").sync.method, "auto",
     "tourFindMapping walks episodes and sources");
  eq(A.tourFindMapping(fake, "nope", "c"), null, "unknown episode -> null");
}

// ================================================================ time labels
// Episode time goes negative just before the episode's t0 (a source mapped
// with offset 34.355 puts source time 34.0 at about -0.36). The labels must
// carry one leading minus sign over the magnitude, never a signed field each.
console.log("\ntime labels");
{
  const A = api();
  eq(A.fmtShort(0), "0:00", "fmtShort zero");
  eq(A.fmtShort(59.9), "0:59", "fmtShort floors the seconds");
  eq(A.fmtShort(60), "1:00", "fmtShort rolls into minutes");
  eq(A.fmtShort(754.2), "12:34", "fmtShort minutes and padded seconds");
  eq(A.fmtShort(A.srcToEp(34.0, {offset: 34.355})), "-0:00",
     "fmtShort just before t0 is -0:00, not -1:-1");
  eq(A.fmtShort(-1.2), "-0:01", "fmtShort negative seconds");
  eq(A.fmtShort(-75), "-1:15", "fmtShort negative minutes");
  eq(A.fmtShort(-0), "0:00", "fmtShort negative zero has no sign");
  eq(A.fmtShort(NaN), "0:00", "fmtShort non-finite falls back");
  eq(A.fmtShort(undefined), "0:00", "fmtShort undefined falls back");

  eq(A.fmt(0), "0:00.00", "fmt zero");
  eq(A.fmt(65.5), "1:05.50", "fmt minutes and padded seconds");
  eq(A.fmt(-0.36), "-0:00.36", "fmt just before t0 is -0:00.36, not -1:59.64");
  eq(A.fmt(-75.25), "-1:15.25", "fmt negative minutes");
  eq(A.fmt(Infinity), "0:00.00", "fmt non-finite falls back");
  for (const t of [0, 0.5, 9.99, 59.5, 60, 61.25, 3599, 3600.75])
    ok(!/-/.test(A.fmt(t)) && !/-/.test(A.fmtShort(t)),
       "non-negative " + t + " never gains a sign");
}

// ================================================================ episode index
// S.i is an index into the live episode list; the coder's record, undo stack
// and open spans belong to the episode it points at. Deleting or rejecting an
// EARLIER episode in the episodes view must not slide the coder onto its
// neighbour (whose record may not exist yet, and whose coding an undo would
// then overwrite).
console.log("\nepisode index follows its episode");
{
  const mk = () => {
    reset();
    S.episodes = {episodes: ["e1", "e2", "e3", "e4"].map((id, k) =>
      ({episode_id: id, order: k + 1}))};
    S.eps = S.episodes.episodes.slice();
    S.coderStale = false;
    return api();
  };
  let A = mk();
  S.i = 2;                                         // coder on e3
  S.episodes.episodes[0].deleted = true;           // e1 tombstoned
  A.refreshEps();
  eq(S.eps.map(e => e.episode_id), ["e2", "e3", "e4"], "tombstoned episode leaves the list");
  eq(S.eps[S.i].episode_id, "e3", "the coder stays on its own episode");
  ok(!S.coderStale, "and needs no reload");

  A = mk();
  S.i = 1;                                         // coder on e2
  S.episodes.episodes.push({episode_id: "e0", order: 0});
  A.refreshEps();
  eq(S.eps[S.i].episode_id, "e2", "an episode inserted before it moves the index too");

  A = mk();
  S.i = 1;                                         // coder on e2, which is removed
  S.episodes.episodes = S.episodes.episodes.filter(e => e.episode_id !== "e2");
  A.refreshEps();
  eq(S.eps[S.i].episode_id, "e3", "its own episode gone: the index lands on a neighbour");
  ok(S.coderStale, "and the coder is told to reload it");

  A = mk();
  S.i = 3;                                         // coder on the last one, removed
  S.episodes.episodes[3].deleted = true;
  A.refreshEps();
  eq(S.i, 2, "the index is clamped into the shorter list");
  ok(S.coderStale, "and flagged stale");
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
