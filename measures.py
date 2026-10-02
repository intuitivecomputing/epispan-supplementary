#!/usr/bin/env python3
"""Derived measures over span annotations. Stdlib only, all pure functions.

Shared by scripts/export_coding.py and mirrored by identically-behaving JS
twins in static/coder_logic.js (windowClip / dominantLabel / switchCount), so
the live summary in the UI and the exported numbers can never disagree --
the same doctrine as autoTag's clipping rule.

All times are episode-relative. A "window" is a [t0, t1] analysis interval;
the implicit window `full` is the episode's own bounds.
"""


def window_clip(spans, w0, w1):
    """The parts of the spans inside [w0, w1]: list of (span, a, b) with
    b > a. Zero-length windows clip everything away."""
    out = []
    if w1 is None or w0 is None or w1 <= w0:
        return out
    for sp in spans:
        if sp.get("t1") is None:
            continue
        a = max(float(sp["t0"]), w0)
        b = min(float(sp["t1"]), w1)
        if b > a:
            out.append((sp, a, b))
    return out


def label_seconds(spans, group, w0, w1):
    """{(label, sub_or_None): seconds} within the window, plus per-label and
    per-actor rollups: ({label: s}, {(label, sub): s}, {(label, actor): s})."""
    per_label, per_sub, per_actor = {}, {}, {}
    for sp, a, b in window_clip(spans, w0, w1):
        if sp.get("group") != group:
            continue
        d = b - a
        lab = sp.get("label")
        per_label[lab] = per_label.get(lab, 0.0) + d
        if sp.get("sub"):
            k = (lab, sp["sub"])
            per_sub[k] = per_sub.get(k, 0.0) + d
        if sp.get("actor"):
            k = (lab, sp["actor"])
            per_actor[k] = per_actor.get(k, 0.0) + d
    return per_label, per_sub, per_actor


def sub2_seconds(spans, group, w0, w1):
    """{(label, sub, sub2): seconds} within the window: the second subcode
    level. A sub2 without its sub is ignored -- it only exists under one."""
    out = {}
    for sp, a, b in window_clip(spans, w0, w1):
        if sp.get("group") != group or not sp.get("sub") or not sp.get("sub2"):
            continue
        k = (sp.get("label"), sp["sub"], sp["sub2"])
        out[k] = out.get(k, 0.0) + (b - a)
    return out


def dominant_label(per_label, tie_policy="null"):
    """The label with the most seconds. Ties (within 1 ms) and empty input
    resolve to None under the default policy -- the tool never manufactures a
    choice -- or to the first-ranked label under tie_policy="first"."""
    ranked = sorted(per_label.items(), key=lambda kv: -kv[1])
    if not ranked:
        return None
    if len(ranked) > 1 and abs(ranked[0][1] - ranked[1][1]) < 1e-3:
        return ranked[0][0] if tie_policy == "first" else None
    return ranked[0][0]


def switch_count(spans, group, w0, w1):
    """Transitions between consecutive DISTINCT labels of one group, among
    spans ordered by start time inside the window. Gaps do not reset the
    sequence; same-label adjacency is not a switch."""
    seq = [sp.get("label") for sp, _, _ in
           sorted(window_clip([s for s in spans if s.get("group") == group], w0, w1),
                  key=lambda x: x[1])]
    n = 0
    for i in range(1, len(seq)):
        if seq[i] != seq[i - 1]:
            n += 1
    return n
