// Tutorial mode: a guided spotlight tour of the whole workflow. Started by
// ?tour=1 in the URL (scripts/tutorial.py builds a throwaway sandbox project
// and opens the app that way, so the tour can never touch real data).
//
// Doctrine: the tour only OBSERVES. It never synthesizes events or edits
// state -- each card tells the user what to do, a 300 ms tick watches S (and
// whether the modal is open) and advances when the step's predicate holds,
// so a mid-tour reload simply fast-forwards to where the user left off.
// Spotlight targets are re-queried every tick because most panels are
// rebuilt with innerHTML on render.
//
// tourSteps / tourCurRec / tourFindMapping are pure (no DOM) and extracted
// by name into tests/test_coder_logic.js.
"use strict";

function tourCurRec(S) {
  const ep = S.eps && S.eps[S.i];
  return (ep && S.ann.episodes[ep.episode_id]) || null;
}

function tourFindMapping(S, epId, srcId) {
  const ep = (S.eps || []).find(e => e.episode_id === epId);
  return ((ep && ep.sources) || []).find(m => m.source_id === srcId) || null;
}

// The export command for the project the page is on (the server supplies it;
// outside the app -- the test suite -- the plain command stands in).
function tourExportCommand() {
  return (typeof CFG !== "undefined" && CFG && CFG.export_command)
    || "python3 scripts/export_coding.py";
}

function tourSteps() {
  const rec = tourCurRec;
  const mem = {keys0: null};      // step-2 baseline, for the correction hint
  return [
    {id: "welcome", title: "welcome to the coder",
     body: "This is a guided tour in a THROWAWAY sandbox project - nothing "
       + "you do here touches real data. First: the tool stamps every "
       + "annotation with who made it. Type your name or initials and press "
       + "[enter] (or skip). Coming back to this step later reopens the box "
       + "so you can change it.",
     targets: ["#mbox"],
     onBack: function () { askIdentity(true); },
     advanceWhen: function (S, ui) { return !ui.modalOpen; }},

    {id: "add-label", title: "the codebook is yours",
     body: "Labels live in the codebook (right panel) - this sandbox ships "
       + "a placeholder set; real studies define their own. Two kinds exist: "
       + "a SPAN stretches over time (it has a start and an end), a POINT "
       + "stamps a single instant. Add a label now: click “+ add "
       + "label”, leave the first dropdown on span or point (your "
       + "choice), give it any name, type a NEW group name, and set the "
       + "key to [w]. (The same box also adds subcodes and episode "
       + "labels - later.)",
     targets: ["#cb", "button[data-act=addlabel]"],
     hint: function (S, ui) {
       if (ui.modalOpen) return "";
       const keys = Object.keys(S.keymap || {});
       if (mem.keys0 === null) { mem.keys0 = keys.slice(); return ""; }
       if (keys.indexOf("w") >= 0) return "";
       const extra = keys.filter(function (k) { return mem.keys0.indexOf(k) < 0; });
       if (extra.length)
         return "Almost - that label landed on [" + extra[0] + "], not [w]. "
           + "Either add one more label with key w, or rebind it: controls "
           + "▸ keys, click the key next to your label, press w.";
       return "";
     },
     advanceWhen: function (S, ui) {
       return Object.keys(S.keymap || {}).length >= 6
         && Object.keys(S.keymap || {}).indexOf("w") >= 0 && !ui.modalOpen;
     }},

    {id: "open-span", title: "code while it plays",
     body: "Read this whole card first, because the next part happens while "
       + "the video plays: [a] pressed ONCE starts a “Main Label A” "
       + "span at the current moment (the white line on the timeline), and "
       + "it keeps growing as the video runs. Let it grow for a second or "
       + "two, then press [a] AGAIN to end it. So: press [space] to play, "
       + "then [a] …wait… [a]. The next card only confirms what "
       + "happened - no need to read while coding.",
     targets: ["#vwrap", "#transport"],
     advanceWhen: function (S) {
       if (Object.keys(S.open || {}).length > 0) return true;
       const r = rec(S);      // a reload mid-tour: coded spans already exist
       return !!r && (r.spans || []).some(function (sp) { return sp.t1 != null; });
     }},

    {id: "close-span", title: "close the span",
     body: "When you press [a] the second time the span lands on the "
       + "timeline below (if you haven't yet: [a] closes it). You can drag "
       + "a span's edges to adjust it any time. Labels in the SAME group "
       + "close each other - exclusive, no overlap; labels from different "
       + "groups overlap freely.",
     targets: ["#tl"],
     advanceWhen: function (S) {
       const r = rec(S);
       return !!r && (r.spans || []).some(function (sp) { return sp.t1 != null; });
     }},

    {id: "verdicts", title: "one verdict per group, for the whole episode",
     body: "Look under VERDICT on the right: every group has one summary "
       + "answer for the whole episode. The tool pre-fills it with whichever "
       + "label got the most coded time (marked “auto”). You can "
       + "override it: click an empty spot on the timeline, outside your "
       + "span (clicking jumps the video there), then press [1] a few times "
       + "- watch the Group A row change each press, cycling through its "
       + "labels. [2] does Group B, and so on; clicking a row does the "
       + "same. Above it, EPISODE LABELS work the same way but have no "
       + "timing at all: one answer about the whole episode, set by its "
       + "digit or a click.",
     targets: ["#tags", "#eptags"],
     hint: function (S) {
       const r = rec(S);
       if (!r) return "";
       if ((r.spans || []).some(function (sp) { return !!sp.sub; }))
         return "A number pressed while the video is INSIDE your span sets "
           + "a subcode instead (that's the next step!). Click an empty "
           + "spot on the timeline to jump outside the span, then press [1].";
       return "";
     },
     advanceWhen: function (S) {
       const r = rec(S);
       if (!r) return false;
       const t = Object.keys(r.tags || {}).some(function (k) {
         const v = r.tags[k];
         return v && v.edited;
       });
       const e = Object.keys(r.episode_tags || {}).some(function (k) {
         const v = r.episode_tags[k];
         return v && (v.value || v.edited);
       });
       return t || e;
     }},

    {id: "subcode", title: "refine with subcodes",
     body: "“Main Label A” has children (Sub-Label 1/2). Click "
       + "your span on the timeline - that jumps the video inside it, and "
       + "the subcode keys light up in the codebook panel. Now press [1] to "
       + "tag the span with Sub-Label 1. Subcodes go two levels deep: "
       + "Sub-Label 1 has children of its own, whose keys light up once it "
       + "is set. (The ↻ button next to the label is REVIEW mode: it "
       + "replays every such span in turn for a second pass. To leave "
       + "review, press [esc] or click “exit review” on its bar.)",
     targets: ["#tl", "#cb"],
     advanceWhen: function (S) {
       const r = rec(S);
       return !!r && (r.spans || []).some(function (sp) { return !!sp.sub; });
     }},

    {id: "window", title: "analysis windows",
     body: "Sometimes your statistics should only cover PART of an episode "
       + "- the first minute, or right after some event. A WINDOW is a "
       + "named stretch of time you mark out for that. (When you're done "
       + "coding, one command turns everything into spreadsheet files - the "
       + "last card shows it - and you get one summary row for the whole "
       + "episode plus one per window.) Try it: press [I] - that's shift+i "
       + "- type any name into the box, press [enter]. A second bracket "
       + "appears above the timeline; drag its little end-handles to move "
       + "or resize it.",
     targets: ["#tl"],
     advanceWhen: function (S) {
       const r = rec(S);
       return !!r && (r.windows || []).length > 0;
     }},

    {id: "episodes-view", title: "the episodes view",
     body: "Coding is half the tool. An EPISODE is one interaction you "
       + "want to analyse - a stretch of a recording, together with every "
       + "camera, audio file or transcript that covers it, lined up on one "
       + "timeline. Everything you coded so far sits on one episode. Press "
       + "[e] to open the EPISODES view, the workspace where recordings "
       + "become episodes: cutting, multi-camera alignment, flags, review.",
     targets: ["#nav"],
     advanceWhen: function (S) { return S.view === "episodes"; }},

    {id: "accept-suggestion", title: "machine suggestions, human verdicts",
     body: "In the episode list, trial_1 and trial_2 are marked "
       + "“? suggested”: they were built automatically from an "
       + "event log (sample-events.csv) - one long recording, two "
       + "episodes. Click trial_1, then press [a] to accept it ([x] would "
       + "reject, keeping a tombstone). Nothing machine-made overwrites "
       + "human work.",
     targets: ["#eplist", "#epside"],
     hint: function (S) {
       return S.view === "episodes" ? ""
         : "This step happens in the EPISODES view - press [e] to open it. "
           + "(In the coder's list the same two episodes show a small ?.)";
     },
     advanceWhen: function (S) {
       return (S.eps || []).some(function (ep) {
         return (ep.origin || {}).method === "event_log" && ep.review === false;
       });
     }},

    {id: "attach", title: "a second camera",
     body: "Episodes can span several sources. Click the sample-clip "
       + "episode in the list, then “+ attach source” and pick "
       + "sample-clip-b - the same scene from a second camera that started "
       + "1.5 s later. It attaches unaligned (red).",
     targets: ["#ep-transport button[data-epact=attach]", "#lanes", "#eplist"],
     advanceWhen: function (S) {
       return (S.eps || []).some(function (ep) {
         return (ep.sources || []).length >= 2;
       });
     }},

    {id: "align", title: "bookmark sync",
     body: "Align it by marking the SAME instant twice: play the aligned "
       + "camera, pause at a recognizable moment (a beep, a wave) and press "
       + "[m]; the player flips to the new camera in its own time - find "
       + "that same moment there and press [m] again. Right-click the lane "
       + "for auto-align by audio instead. The ruler above the lanes shows "
       + "seconds; the mouse wheel over the lanes zooms in for fine work.",
     targets: ["#lanes"],
     advanceWhen: function (S) {
       return (S.eps || []).some(function (ep) {
         return (ep.sources || []).some(function (m) {
           return m.role !== "primary" && m.sync
             && (m.sync.method === "bookmark" || m.sync.method === "auto");
         });
       });
     }},

    {id: "flip-grid", title: "two cameras, one timeline",
     body: "Press [e] to return to the coder: source chips appeared above "
       + "the timeline. [`] flips cameras at the same episode moment (spans "
       + "never move - they live on episode time), and [~] shows them side "
       + "by side. Press [~] now.",
     targets: ["#sources", "#vwrap"],
     advanceWhen: function (S) { return S.view === "coder" && !!S.grid; }},

    {id: "finish", title: "that's the whole loop",
     body: "You defined labels, coded spans, verdicts, subcodes and a "
       + "window, accepted a machine-built episode, and aligned a second "
       + "camera. TO EXPORT: click “export” at the top right - it "
       + "writes CSV files into this project's results folder and shows "
       + "you where; episode_summary.csv is the one for analysis: one row "
       + "per episode and per window, with seconds/fractions per label, "
       + "verdicts, and more. The same from a terminal in the tool's "
       + "folder: “" + tourExportCommand() + "” (add --out "
       + "and a folder to write them anywhere else). Also there: "
       + "scripts/irr_report.py compares two coders, and ANNOTATOR=name "
       + "serve.py adds a blind second coder. “? help” (top "
       + "right) explains every term and key, and can replay this tour. "
       + "This sandbox is disposable. Happy coding!",
     targets: [],
     advanceWhen: null},
  ];
}

// ---------------------------------------------------------------- engine
(function () {
  const TOUR_CSS =
    "#tour-dim{position:fixed;z-index:18;pointer-events:none;border-radius:6px;"
    + "box-shadow:0 0 0 200vmax rgba(0,0,0,.55);transition:left .15s,top .15s,"
    + "width .15s,height .15s;}"
    + "#tour-card{position:fixed;z-index:40;width:320px;background:var(--panel,#1c1f26);"
    + "color:var(--fg,#ddd);border:1px solid var(--accent,#8ab4f8);border-radius:8px;"
    + "padding:12px 14px;font:13px/1.55 system-ui,sans-serif;"
    + "box-shadow:0 6px 30px rgba(0,0,0,.5);}"
    + "#tour-card b{color:var(--accent,#8ab4f8);display:block;margin-bottom:4px;"
    + "font-size:14px;}"
    + "#tour-card .tour-foot{display:flex;align-items:center;gap:8px;margin-top:10px;}"
    + "#tour-card .tour-n{color:var(--dim,#888);font-size:11px;margin-right:auto;}"
    + "#tour-card button{background:none;border:1px solid var(--line,#333);"
    + "color:var(--fg,#ddd);border-radius:4px;padding:3px 10px;cursor:pointer;"
    + "font:12px system-ui,sans-serif;}"
    + "#tour-card button:hover{border-color:var(--accent,#8ab4f8);}"
    + "#tour-card kbd{font-weight:700;font-style:italic;text-transform:uppercase;"
    + "background:#0d0f13;border:1px solid var(--line,#333);border-radius:4px;"
    + "padding:0 5px;margin:0 1px;font-size:12px;}"
    + "#tour-card .tour-hint{color:var(--warn,#e6c07b);margin-top:7px;"
    + "font-size:12px;line-height:1.5;}"
    + "#tour-card .tour-hint:empty{display:none;}";

  // [w] / [space] / [enter] tokens in card text render as keyboard keys
  function fmtTourBody(text) {
    return esc(text).replace(/\[([a-z0-9~`+ ]{1,7})\]/gi,
      function (_, k) { return "<kbd>" + k + "</kbd>"; });
  }

  let timer = null, lastStep = -1, dim = null, card = null;
  // Going BACK re-shows an earlier card whose predicate is (usually) already
  // satisfied, so auto-advance is held while revisiting: the user pages with
  // "next" until they are back at the frontier (maxReached), where live
  // detection resumes.
  let held = false, maxReached = 0;

  function el(id) { return document.getElementById(id); }

  function unionRect(sels) {
    let lo_x = 1e9, lo_y = 1e9, hi_x = -1e9, hi_y = -1e9, any = false;
    for (const sel of sels) {
      for (const node of document.querySelectorAll(sel)) {
        const r = node.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        any = true;
        lo_x = Math.min(lo_x, r.left); lo_y = Math.min(lo_y, r.top);
        hi_x = Math.max(hi_x, r.right); hi_y = Math.max(hi_y, r.bottom);
      }
    }
    return any ? {x: lo_x, y: lo_y, w: hi_x - lo_x, h: hi_y - lo_y} : null;
  }

  function position(steps, i) {
    const st = steps[i];
    const r = st ? unionRect(st.targets) : null;
    const pad = 6;
    if (r) {
      dim.style.display = "";
      dim.style.left = (r.x - pad) + "px";
      dim.style.top = (r.y - pad) + "px";
      dim.style.width = (r.w + 2 * pad) + "px";
      dim.style.height = (r.h + 2 * pad) + "px";
    } else {
      dim.style.display = "none";
    }
    const ch = card.offsetHeight || 160, cw = card.offsetWidth || 320;
    let x, y;
    if (r) {
      x = Math.max(10, Math.min(r.x, window.innerWidth - cw - 10));
      y = r.y + r.h + pad + 10;
      if (y + ch > window.innerHeight - 10) y = r.y - pad - ch - 10;
      if (y < 10) {                     // huge target: park at a side
        y = Math.max(10, (window.innerHeight - ch) / 2);
        x = (r.x > window.innerWidth / 2) ? 10
          : Math.max(10, window.innerWidth - cw - 10);
      }
    } else {
      x = (window.innerWidth - cw) / 2;
      y = (window.innerHeight - ch) / 2;
    }
    card.style.left = x + "px";
    card.style.top = y + "px";
  }

  function renderCard(steps, i) {
    const st = steps[i];
    const last = i === steps.length - 1;
    card.innerHTML = "<b>" + esc(st.title) + "</b>"
      + '<div>' + fmtTourBody(st.body) + "</div>"
      + '<div class="tour-hint"></div>'
      + '<div class="tour-foot">'
      + '<span class="tour-n">step ' + (i + 1) + " / " + steps.length + "</span>"
      + (i > 0 ? '<button data-tour="back" title="revisit the previous step">'
                 + "‹ back</button>" : "")
      + (held ? '<button data-tour="next">next ›</button>'
         : last ? '<button data-tour="done">done ✓</button>'
                : '<button data-tour="skip">skip step</button>'
                  + '<button data-tour="exit">exit tour</button>')
      + "</div>";
    // a stray click must not kill the tour: exit arms, a second click exits
    const ex = card.querySelector('[data-tour="exit"]');
    if (ex) ex.dataset.armed = "";
    const first = st.targets[0] && document.querySelector(st.targets[0]);
    if (first && first.scrollIntoView) first.scrollIntoView({block: "nearest"});
  }

  function stop() {
    clearInterval(timer);
    timer = null;
    window.removeEventListener("resize", onResize);
    if (dim) dim.remove();
    if (card) card.remove();
    try { sessionStorage.setItem("epispan_tour_done", "1"); } catch (e) {}
  }

  let steps = null, i = 0, lastHint = "";

  function onResize() { if (steps) position(steps, i); }

  function tick() {
    const ui = {modalOpen: el("modal") && el("modal").classList.contains("on")};
    if (i !== lastStep) {
      lastStep = i;
      lastHint = "";
      renderCard(steps, i);
    }
    const st = steps[i];
    // live correction: the step noticed the user did something adjacent to
    // the instruction, and says how to get back on track
    const hint = (st.hint && st.hint(S, ui)) || "";
    if (hint !== lastHint) {
      lastHint = hint;
      const hd = card.querySelector(".tour-hint");
      if (hd) hd.innerHTML = hint ? fmtTourBody(hint) : "";
    }
    position(steps, i);
    if (!held && st.advanceWhen && st.advanceWhen(S, ui) && i + 1 < steps.length) {
      i++;
      maxReached = Math.max(maxReached, i);
    }
  }

  // `force` replays a tour that was already finished or exited in this tab
  // (the help panel's "replay the guided tour here").
  window.startTour = function (force) {
    try {
      if (force) sessionStorage.removeItem("epispan_tour_done");
      else if (sessionStorage.getItem("epispan_tour_done")) return;
    } catch (e) {}
    if (timer) return;
    const style = document.createElement("style");
    style.textContent = TOUR_CSS;
    document.head.appendChild(style);
    dim = document.createElement("div");
    dim.id = "tour-dim";
    card = document.createElement("div");
    card.id = "tour-card";
    document.body.appendChild(dim);
    document.body.appendChild(card);
    card.addEventListener("click", function (e) {
      const b = e.target.closest("[data-tour]");
      if (!b) return;
      if (b.dataset.tour === "back") {
        if (i > 0) {
          i--;
          held = true;
          if (steps[i].onBack) steps[i].onBack();
        }
      }
      else if (b.dataset.tour === "next") {
        i++;
        if (i >= maxReached) held = false;
      }
      else if (b.dataset.tour === "skip") {
        if (i + 1 < steps.length) { i++; maxReached = Math.max(maxReached, i); }
      }
      else if (b.dataset.tour === "exit" && b.dataset.armed === "") {
        b.dataset.armed = "1";
        b.textContent = "exit? click again";
        setTimeout(function () {
          if (b.isConnected) { b.dataset.armed = ""; b.textContent = "exit tour"; }
        }, 2500);
      } else stop();
    });
    steps = tourSteps();
    i = 0;
    lastStep = -1;
    held = false;
    maxReached = 0;
    window.addEventListener("resize", onResize);
    timer = setInterval(tick, 300);
    tick();
  };
})();
