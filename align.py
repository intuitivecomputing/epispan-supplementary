#!/usr/bin/env python3
"""Audio cross-correlation over precomputed peak envelopes. Stdlib only.

Recovers the time offset between two recordings of the same event from their
waveform peak files (results/peaks/<source_id>.json, 50 pairs/second) -- no
ffmpeg and no full-rate audio needed at alignment time.

The result is a lag L in seconds such that  b_local = a_local + L.
If source a is mapped into an episode with offset_a, then
offset_b = offset_a + L.

Algorithm: loudness envelope (max |peak| per bin, mean-subtracted), a coarse
normalized cross-correlation at ~5 Hz over the full lag window, then a
refinement pass at the native rate around the coarse peak with parabolic
interpolation. Confidence is the ratio of the best peak to the best peak
found at least 1 s away from it -- flat or repetitive audio scores low and
must not be auto-applied.
"""


def active_regions(peaks, pps, min_quiet_s=2.0, min_active_s=1.0, threshold=0.1):
    """[(t0, t1)] stretches of audible activity in a peak envelope: bins whose
    loudness reaches `threshold` x the file's maximum, with quiet gaps shorter
    than `min_quiet_s` bridged and regions shorter than `min_active_s`
    dropped. Powers `build_episodes.py --suggest-quiet`: a long recording
    holding several distinct encounters separated by silence becomes one
    suggested episode per region. Suggestions only -- the reviewer decides."""
    env = [max(mx, -mn) for mn, mx in peaks]
    if not env:
        return []
    cut = max(env) * threshold
    if cut <= 0:
        return []
    regions = []
    start = None
    for i, e in enumerate(env + [0.0]):          # sentinel closes the last run
        if e >= cut and start is None:
            start = i
        elif e < cut and start is not None:
            regions.append([start / pps, i / pps])
            start = None
    merged = []
    for r in regions:
        if merged and r[0] - merged[-1][1] < min_quiet_s:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    return [(a, b) for a, b in merged if b - a >= min_active_s]


def envelope_from_peaks(peaks):
    """[[mn,mx],...] -> mean-subtracted loudness envelope."""
    env = [max(mx, -mn) for mn, mx in peaks]
    if not env:
        return []
    mean = sum(env) / len(env)
    return [e - mean for e in env]


def decimate(env, factor):
    """Mean-pool the envelope by an integer factor (>=1)."""
    if factor <= 1:
        return list(env)
    out = []
    for i in range(0, len(env), factor):
        chunk = env[i:i + factor]
        out.append(sum(chunk) / len(chunk))
    return out


def _ncc(a, b, lag, min_overlap):
    """Normalized cross-correlation of b shifted by `lag` samples against a.
    b[i + lag] pairs with a[i]... i.e. lag>0 means b's content happens LATER
    in its own file. Returns None when the overlap is too short."""
    lo = max(0, -lag)
    hi = min(len(a), len(b) - lag)
    if hi - lo < min_overlap:
        return None
    sab = saa = sbb = 0.0
    for i in range(lo, hi):
        x, y = a[i], b[i + lag]
        sab += x * y
        saa += x * x
        sbb += y * y
    if saa <= 0 or sbb <= 0:
        return None
    return sab / (saa * sbb) ** 0.5


def _scan(a, b, lags, min_overlap):
    best = None
    curve = {}
    for lag in lags:
        v = _ncc(a, b, lag, min_overlap)
        if v is None:
            continue
        curve[lag] = v
        if best is None or v > curve[best]:
            best = lag
    return best, curve


def best_lag(peaks_a, peaks_b, pps, max_lag_s=600, min_overlap_s=5):
    """(lag_seconds, confidence, overlap_s) or None when nothing correlates.

    lag is such that b_local = a_local + lag.
    """
    a = envelope_from_peaks(peaks_a)
    b = envelope_from_peaks(peaks_b)
    if not a or not b:
        return None
    coarse_pps = 5 if pps >= 10 else pps
    f = max(1, int(round(pps / coarse_pps)))
    ca, cb = decimate(a, f), decimate(b, f)
    cpps = pps / f
    max_lag = int(max_lag_s * cpps)
    min_ov = max(2, int(min_overlap_s * cpps))
    cbest, ccurve = _scan(ca, cb, range(-max_lag, max_lag + 1), min_ov)
    if cbest is None:
        return None
    # confidence: best vs best at least 1 s away from the peak
    away = int(1 * cpps)
    rivals = [v for lag, v in ccurve.items() if abs(lag - cbest) > away]
    peak = ccurve[cbest]
    second = max(rivals) if rivals else 0.0
    confidence = (peak / second) if second > 1e-9 else 99.0
    if peak <= 0:
        return None

    # refine at native rate around the coarse peak (+/- 2 s)
    center = int(round(cbest * f))
    span = int(2 * pps)
    rbest, rcurve = _scan(a, b, range(center - span, center + span + 1),
                          max(2, int(min_overlap_s * pps)))
    if rbest is None:
        lag_s = cbest / cpps
    else:
        # parabolic interpolation over the three points around the peak
        y0 = rcurve.get(rbest - 1)
        y1 = rcurve[rbest]
        y2 = rcurve.get(rbest + 1)
        frac = 0.0
        if y0 is not None and y2 is not None:
            denom = (y0 - 2 * y1 + y2)
            if abs(denom) > 1e-12:
                frac = 0.5 * (y0 - y2) / denom
                frac = max(-1.0, min(1.0, frac))
        lag_s = (rbest + frac) / pps
    overlap_s = min(len(a), len(b)) / pps
    return (round(lag_s, 3), round(confidence, 2), round(overlap_s, 1))
