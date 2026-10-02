#!/usr/bin/env python3
"""Generate the synthetic sample clip: a cartoon person waving at a cartoon
robot, 5 seconds, 480x270, with a synthesized soundtrack. Stdlib only +
ffmpeg on PATH.

    python3 scripts/make_sample_clip.py    # -> media/sample-clip.mp4
                                           #    media/sample-clip.wav  (linked audio demo)
                                           #    media/sample-clip.csv  (transcript demo)

The template ships no real footage -- video of study participants is
identifying data -- so the demo clip is drawn and synthesized from scratch
here. The "person" hums warbly low tones, the "robot" answers with clean
beeps, and the transcript rows are timed to match, so the waveform strip,
transcript sync and actor seeding all demo on this one item.
"""
import math
import os
import subprocess
import sys
import wave

W, H, FPS, SECONDS = 480, 270, 30, 5

SKY = (170, 215, 235)
GROUND = (110, 180, 90)
SUN = (250, 220, 90)
CLOUD = (255, 255, 255)
SKIN = (255, 214, 170)
SHIRT = (70, 110, 200)
PANTS = (60, 60, 70)
HAIR = (80, 55, 35)
BODY_METAL = (150, 160, 175)
HEAD_METAL = (185, 195, 208)
EYE_ON = (80, 230, 230)
DARK = (40, 40, 45)
MOUTH = (150, 80, 60)

GROUND_Y = 235


def make_bg():
    row_sky = bytes(SKY) * W
    row_ground = bytes(GROUND) * W
    return bytearray(row_sky * GROUND_Y + row_ground * (H - GROUND_Y))


def fill_rect(buf, x0, y0, x1, y1, c):
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(W, int(x1)), min(H, int(y1))
    px = bytes(c)
    for y in range(y0, y1):
        buf[(y * W + x0) * 3:(y * W + x1) * 3] = px * (x1 - x0)


def fill_circle(buf, cx, cy, r, c):
    px = bytes(c)
    for y in range(max(0, int(cy - r)), min(H, int(cy + r + 1))):
        dx = r * r - (y - cy) ** 2
        if dx < 0:
            continue
        dx = math.sqrt(dx)
        x0, x1 = max(0, int(cx - dx)), min(W, int(cx + dx + 1))
        if x1 > x0:
            buf[(y * W + x0) * 3:(y * W + x1) * 3] = px * (x1 - x0)


def thick_line(buf, x0, y0, x1, y1, w, c):
    """Filled capsule from (x0,y0) to (x1,y1); fine for arms at this scale."""
    steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(steps + 1):
        t = i / steps
        fill_circle(buf, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, w / 2, c)


def draw_person(buf, t):
    x, y = 130, 155                                    # head centre
    fill_circle(buf, x, y, 18, SKIN)
    fill_rect(buf, x - 18, y - 18, x + 18, y - 8, HAIR)          # hair
    fill_circle(buf, x - 7, y - 2, 2, DARK)                      # eyes
    fill_circle(buf, x + 7, y - 2, 2, DARK)
    fill_rect(buf, x - 5, y + 8, x + 5, y + 10, MOUTH)           # smile
    fill_rect(buf, x - 15, y + 18, x + 15, y + 62, SHIRT)        # torso
    fill_rect(buf, x - 12, y + 62, x - 3, y + 80 + 18, PANTS)    # legs
    fill_rect(buf, x + 3, y + 62, x + 12, y + 80 + 18, PANTS)
    thick_line(buf, x - 15, y + 25, x - 28, y + 55, 8, SHIRT)    # resting arm
    # waving arm: shoulder -> hand sweeps up and down toward the robot
    a = math.radians(35 + 35 * math.sin(t * 2 * math.pi * 1.2))
    hx, hy = x + 15 + 34 * math.cos(a), y + 25 - 34 * math.sin(a)
    thick_line(buf, x + 15, y + 25, hx, hy, 8, SHIRT)
    fill_circle(buf, hx, hy, 5, SKIN)


def draw_robot(buf, t):
    bob = 2 * math.sin(t * 2 * math.pi * 0.8)
    x, y = 330, 170 + bob                              # body top-left-ish
    fill_circle(buf, x + 12, 245, 9, DARK)             # wheels
    fill_circle(buf, x + 48, 245, 9, DARK)
    fill_rect(buf, x, y, x + 60, y + 70, BODY_METAL)   # body
    fill_rect(buf, x + 22, y + 25, x + 38, y + 40, DARK)         # chest panel
    fill_rect(buf, x + 10, y - 38, x + 50, y, HEAD_METAL)        # head
    blink = (t % 2.5) < 0.15
    for ex in (x + 18, x + 42):                        # eyes
        fill_rect(buf, ex - 5, y - 28, ex + 5, y - 28 + (2 if blink else 10),
                  DARK if blink else EYE_ON)
    fill_rect(buf, x + 22, y - 10, x + 38, y - 6, DARK)          # mouth grille
    fill_rect(buf, x + 29, y - 52, x + 31, y - 38, DARK)         # antenna
    tip_on = int(t * 3) % 2 == 0
    fill_circle(buf, x + 30, y - 54, 4, (240, 90, 80) if tip_on else (250, 220, 90))
    # waving arm toward the person
    a = math.radians(145 - 30 * math.sin(t * 2 * math.pi * 1.2))
    hx, hy = x + 36 * math.cos(a), y + 15 - 36 * math.sin(a)
    thick_line(buf, x, y + 15, hx, hy, 7, BODY_METAL)
    fill_circle(buf, hx, hy, 5, HEAD_METAL)


def draw_frame(bg, t):
    buf = bytearray(bg)
    fill_circle(buf, 55, 45, 22, SUN)
    fill_circle(buf, 230, 55, 14, CLOUD)
    fill_circle(buf, 252, 55, 17, CLOUD)
    fill_circle(buf, 274, 55, 13, CLOUD)
    draw_person(buf, t)
    draw_robot(buf, t)
    return bytes(buf)


# ---- audio: the person hums, the robot beeps, timed to the transcript ----
AR = 44100

# (t0, t1, kind): "person" = warbly low tone, "robot" = clean high beep
CUES = [(0.5, 1.4, "person"), (1.8, 2.1, "robot"), (2.3, 2.6, "robot"),
        (2.8, 3.1, "robot"), (3.6, 4.4, "person")]

TRANSCRIPT = [(0.5, 1.4, "P1", "Hi robot! Nice to see you."),
              (1.8, 2.6, "robot", "Beep boop. Hello P1."),
              (2.8, 3.1, "robot", "Beep!"),
              (3.6, 4.4, "P1", "See you around, robot.")]


def synth_audio(path):
    n = AR * SECONDS
    samples = [0.0] * n
    for t0, t1, kind in CUES:
        a, b = int(t0 * AR), int(t1 * AR)
        for i in range(a, min(b, n)):
            t = i / AR
            rel = (t - t0) / (t1 - t0)
            env = min(1.0, rel * 8, (1 - rel) * 8)     # quick fade in/out
            if kind == "person":
                f = 220 + 40 * math.sin(2 * math.pi * 5 * t)   # warble
                s = math.sin(2 * math.pi * f * t) * 0.5
            else:
                f = 880 if (t - t0) < (t1 - t0) / 2 else 1320  # two-note beep
                s = math.copysign(0.35, math.sin(2 * math.pi * f * t))  # squarish
            samples[i] += s * env
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(AR)
        w.writeframes(b"".join(
            int(max(-1, min(1, s)) * 32767).to_bytes(2, "little", signed=True)
            for s in samples))


def write_transcript(path):
    with open(path, "w", newline="") as f:
        f.write("start,end,speaker,text\n")
        for t0, t1, spk, text in TRANSCRIPT:
            f.write(f'{t0},{t1},{spk},"{text}"\n')


def encode(out, wav, n_frames, frame_fn):
    """Pipe n_frames of RGB into ffmpeg with `wav` as the audio track."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", wav,
           "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", "-movflags", "+faststart", out]
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    except FileNotFoundError:
        raise SystemExit("ffmpeg not found on PATH -- install it, or skip the "
                         "sample clips and use your own videos.")
    for i in range(n_frames):
        p.stdin.write(frame_fn(i / FPS))
    p.stdin.close()
    if p.wait() != 0:
        raise SystemExit("ffmpeg failed for " + out)


# ---- camera B: the same scene from a "second camera", started 1.5 s LATER
# in the file (1.5 s of empty pre-roll), recolored so the two are tellable
# apart. Ground truth for the alignment demo: src_B = episode_time + 1.5.
B_DELAY = 1.5

CAM_B_SKY = (215, 195, 170)
CAM_B_GROUND = (95, 150, 120)


def make_bg_b():
    row_sky = bytes(CAM_B_SKY) * W
    row_ground = bytes(CAM_B_GROUND) * W
    return bytearray(row_sky * GROUND_Y + row_ground * (H - GROUND_Y))


def draw_frame_b(bg_b, t_local):
    t = t_local - B_DELAY                # scene time
    buf = bytearray(bg_b)
    fill_circle(buf, 420, 45, 22, SUN)   # sun on the other side: another angle
    if 0 <= t <= SECONDS:
        draw_person(buf, t)
        draw_robot(buf, t)
    return bytes(buf)


def synth_audio_b(path):
    """The SAME soundtrack padded with B_DELAY seconds of near-silence, so
    cross-correlation can recover the offset (plus a whisper of noise to keep
    the encoder from collapsing the quiet part)."""
    import random
    rnd = random.Random(7)
    pad = int(AR * B_DELAY)
    with wave.open(path.replace(".wav", ".tmp.wav"), "rb") as src:
        frames = src.readframes(src.getnframes())
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(AR)
        w.writeframes(b"".join(int(rnd.gauss(0, 60)).to_bytes(2, "little", signed=True)
                               for _ in range(pad)))
        w.writeframes(frames)


# ---- the long recording: one file holding TWO distinct episodes, plus an
# event log that reconstructs them (the from-log construction demo).
LONG_SECONDS = 12
LONG_EPS = [(1.0, 4.0), (7.0, 11.0)]     # trial_1, trial_2 in source time


def synth_audio_long(path):
    n = AR * LONG_SECONDS
    samples = [0.0] * n
    for (t0, t1), kind in zip(LONG_EPS, ("person", "robot")):
        a, b = int(t0 * AR), int(t1 * AR)
        for i in range(a, min(b, n)):
            t = i / AR
            rel = (t - t0) / (t1 - t0)
            env = min(1.0, rel * 8, (1 - rel) * 8)
            if kind == "person":
                f = 220 + 40 * math.sin(2 * math.pi * 5 * t)
                s = math.sin(2 * math.pi * f * t) * 0.5
            else:
                f = 880 if (t * 2) % 1 < 0.5 else 1320
                s = math.copysign(0.35, math.sin(2 * math.pi * f * t))
            samples[i] += s * env
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(AR)
        w.writeframes(b"".join(
            int(max(-1, min(1, s)) * 32767).to_bytes(2, "little", signed=True)
            for s in samples))


def draw_frame_long(bg, t):
    buf = bytearray(bg)
    fill_circle(buf, 55, 45, 22, SUN)
    if LONG_EPS[0][0] <= t <= LONG_EPS[0][1]:
        draw_person(buf, t - LONG_EPS[0][0])
    if LONG_EPS[1][0] <= t <= LONG_EPS[1][1]:
        draw_robot(buf, t - LONG_EPS[1][0])
    return bytes(buf)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    media = os.path.join(os.path.dirname(here), "media")
    out = os.path.join(media, "sample-clip.mp4")
    wav = os.path.join(media, "sample-clip.wav")
    os.makedirs(media, exist_ok=True)
    synth_audio(wav)
    write_transcript(os.path.join(media, "sample-clip.csv"))
    bg = make_bg()
    encode(out, wav, FPS * SECONDS, lambda t: draw_frame(bg, t))
    print(f"wrote {out}  ({SECONDS}s, {W}x{H} @ {FPS}fps, with audio)")
    print(f"wrote {wav}  (same soundtrack, for the linked-audio demo)")
    print(f"wrote {os.path.join(media, 'sample-clip.csv')}  (transcript, 2 speakers)")

    # camera B (delayed + recolored) -- the alignment ground truth
    import shutil as _sh2
    _sh2.copyfile(wav, os.path.join(media, "sample-clip-b.tmp.wav"))
    wav_b = os.path.join(media, "sample-clip-b.wav")
    synth_audio_b(wav_b)
    os.remove(os.path.join(media, "sample-clip-b.tmp.wav"))
    bg_b = make_bg_b()
    n_b = int(FPS * (SECONDS + B_DELAY))
    encode(os.path.join(media, "sample-clip-b.mp4"), wav_b, n_b,
           lambda t: draw_frame_b(bg_b, t))
    os.remove(wav_b)                     # sidecar convention would double-link it
    print(f"wrote sample-clip-b.mp4  (second camera, true offset +{B_DELAY}s)")

    # the long recording + its event log
    wav_l = os.path.join(media, "sample-long.tmp.wav")
    synth_audio_long(wav_l)
    encode(os.path.join(media, "sample-long.mp4"), wav_l, FPS * LONG_SECONDS,
           lambda t: draw_frame_long(bg, t))
    os.remove(wav_l)
    with open(os.path.join(media, "sample-events.csv"), "w") as f:
        f.write("trial_id,t_start,t_end\n")
        for i, (t0, t1) in enumerate(LONG_EPS, 1):
            f.write(f"trial_{i},{t0},{t1}\n")
    print(f"wrote sample-long.mp4  ({LONG_SECONDS}s, two vignettes)"
          f" + sample-events.csv (their event log)")


if __name__ == "__main__":
    main()
