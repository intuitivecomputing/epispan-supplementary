#!/usr/bin/env python3
"""Inter-rater reliability over two coders' annotations. Stdlib only, pure.

Two kinds of agreement, matching the two kinds of codes:

  * time-span groups: the window is cut at every span boundary of BOTH
    coders; each elementary interval gets each coder's label (None where
    uncoded); agreement and Cohen's kappa are computed with SECONDS as the
    weights. "uncoded" is a real category -- two coders who both left a
    stretch blank agree about it -- so observed agreement is reported both
    including and excluding the both-uncoded time.

  * categorical (episode labels, verdict tags): plain count-based Cohen's
    kappa over the episodes both coders assigned a value.

Kappa is None (printed as blank) when it is undefined: no data, or expected
agreement is 1 (both coders constant). The disagreement intervals double as
an adjudication worklist: results/irr/irr_disagreements.csv names every
stretch where the two coders' labels differ, seekable in the coder.

Used by scripts/irr_report.py; tested by tests/test_irr.py.
"""


def group_segments(spans, group, w0, w1):
    """[(a, b, label_or_None)] elementary intervals of [w0, w1] labeled by
    the given group's spans (clipped to the window). Where spans of the same
    group overlap, the latest-starting one wins -- exclusive groups never
    overlap, so this only decides pathological input, deterministically."""
    if w0 is None or w1 is None or w1 <= w0:
        return []
    clipped = []
    for sp in spans or []:
        if sp.get("group") != group or sp.get("t1") is None:
            continue
        a, b = max(float(sp["t0"]), w0), min(float(sp["t1"]), w1)
        if b > a:
            clipped.append((a, b, sp.get("label"), float(sp["t0"])))
    cuts = sorted({w0, w1} | {c[0] for c in clipped} | {c[1] for c in clipped})
    out = []
    for i in range(len(cuts) - 1):
        a, b = cuts[i], cuts[i + 1]
        mid = (a + b) / 2
        cover = [c for c in clipped if c[0] <= mid < c[1]]
        lab = max(cover, key=lambda c: c[3])[2] if cover else None
        if out and out[-1][2] == lab and abs(out[-1][1] - a) < 1e-9:
            out[-1] = (out[-1][0], b, lab)
        else:
            out.append((a, b, lab))
    return out


def time_confusion(spans_a, spans_b, group, w0, w1):
    """{(label_a, label_b): seconds} over the window, labels None where
    uncoded. The two coders' segmentations are merged exactly (no sampling
    grid), so the seconds are exact."""
    segs_a = group_segments(spans_a, group, w0, w1)
    segs_b = group_segments(spans_b, group, w0, w1)
    cuts = sorted({t for seg in segs_a + segs_b for t in seg[:2]})
    conf = {}
    for i in range(len(cuts) - 1):
        a, b = cuts[i], cuts[i + 1]
        if b <= a:
            continue
        mid = (a + b) / 2
        la = next((l for s0, s1, l in segs_a if s0 <= mid < s1), None)
        lb = next((l for s0, s1, l in segs_b if s0 <= mid < s1), None)
        conf[(la, lb)] = conf.get((la, lb), 0.0) + (b - a)
    return conf


def kappa(conf):
    """Cohen's kappa from a {(cat_a, cat_b): weight} confusion map, or None
    when undefined (no weight, or expected agreement is 1)."""
    total = sum(conf.values())
    if total <= 0:
        return None
    cats = sorted({a for a, _ in conf} | {b for _, b in conf}, key=lambda x: (x is None, x))
    pa = {c: sum(v for (a, _), v in conf.items() if a == c) / total for c in cats}
    pb = {c: sum(v for (_, b), v in conf.items() if b == c) / total for c in cats}
    po = sum(v for (a, b), v in conf.items() if a == b) / total
    pe = sum(pa[c] * pb[c] for c in cats)
    if abs(1 - pe) < 1e-12:
        return None
    return (po - pe) / (1 - pe)


def agreement(conf):
    """(observed, positive): fraction of weight where the categories agree,
    overall and with the both-None weight excluded. Either is None when the
    relevant denominator is empty."""
    total = sum(conf.values())
    if total <= 0:
        return None, None
    agree = sum(v for (a, b), v in conf.items() if a == b)
    both_none = conf.get((None, None), 0.0)
    pos_total = total - both_none
    observed = agree / total
    positive = (agree - both_none) / pos_total if pos_total > 1e-12 else None
    return observed, positive


def disagreement_intervals(spans_a, spans_b, group, w0, w1, min_s=0.25):
    """[(a, b, label_a, label_b)] stretches >= min_s where the coders differ,
    adjacent same-disagreement stretches merged: the adjudication worklist."""
    segs_a = group_segments(spans_a, group, w0, w1)
    segs_b = group_segments(spans_b, group, w0, w1)
    cuts = sorted({t for seg in segs_a + segs_b for t in seg[:2]})
    out = []
    for i in range(len(cuts) - 1):
        a, b = cuts[i], cuts[i + 1]
        if b <= a:
            continue
        mid = (a + b) / 2
        la = next((l for s0, s1, l in segs_a if s0 <= mid < s1), None)
        lb = next((l for s0, s1, l in segs_b if s0 <= mid < s1), None)
        if la == lb:
            continue
        if out and out[-1][2] == la and out[-1][3] == lb and abs(out[-1][1] - a) < 1e-9:
            out[-1] = (out[-1][0], b, la, lb)
        else:
            out.append((a, b, la, lb))
    return [(a, b, la, lb) for a, b, la, lb in out if b - a >= min_s]


def categorical_confusion(pairs):
    """[(cat_a, cat_b)] -> {(cat_a, cat_b): count}, for kappa()/agreement()
    over episode-level labels and verdict tags."""
    conf = {}
    for a, b in pairs:
        conf[(a, b)] = conf.get((a, b), 0) + 1
    return conf
