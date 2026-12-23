"""Vertical data video (1080x1920, Reels / Shorts): does running long win positions?

Renders every frame with matplotlib from the real long-stint analysis and encodes an
MP4 with ffmpeg. Captions are burned in (the video works muted) and follow a
voiceover script that is also written out, with timings, for recording a voice over
the video. No stock footage, logos or AI-generated imagery: every number on screen
comes from long_stint_correlation.py.

    python f1/video_long_stints.py --year 2026
    python f1/video_long_stints.py --year 2026 --voice my_recording.m4a

With --voice, a recording of the script (one take) is transcribed with Whisper
(faster-whisper, word timestamps) when available: the transcript is matched to the
script to find where each scene starts, and the captions show the words actually
spoken, timed word by word (--fix corrects misheard words, e.g. --fix "by track=buys
track"). Without Whisper it falls back to splitting at the longest pauses (pause 1-2 s
between scenes). The cleaned-up voice (rumble filter, light noise reduction, loudness
evened to -16 LUFS) is then added.

Outputs in f1/output/video_long_stints/: the MP4, voiceover_script.txt (timed) and
captions.srt.
"""

import argparse
import difflib
import json
import re
import subprocess
import sys

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

import long_stint_correlation as lsc  # noqa: E402
import pit_windows as pw  # noqa: E402
from correlation_carousel import window_example  # noqa: E402
from practice_race_pace import HERE  # noqa: E402
from track_dominance import BG, INK, INK_2, MUTED  # noqa: E402

W, H, FPS = 1080, 1920, 30
ACCENT = "#FFB000"
DOT = "#3987E5"
PANEL = "#16223A"
GRIDLINE = "#2A3854"
WORDS_PER_S = 2.6          # comfortable voiceover pace
FADE = 0.35                # seconds of fade at each scene edge
LABEL_BOX = dict(boxstyle="round,pad=0.25", fc="#142A4B", ec="none")  # window band colour
plt.rcParams["font.family"] = "Liberation Sans"


# ------------------------------------------------------------------ helpers
def ease(p):
    """Ease-out cubic, clamped to 0..1."""
    p = min(max(p, 0.0), 1.0)
    return 1 - (1 - p) ** 3


def prog(t, start, dur):
    return ease((t - start) / dur) if dur > 0 else float(t >= start)


def txt(fig, x, y, s, size, color=INK, weight="normal", alpha=1.0, ha="center", **kw):
    fig.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va="center",
             alpha=alpha, **kw)


def box(fig, x, y, w, h, color=PANEL, alpha=1.0):
    fig.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012",
                                      transform=fig.transFigure, facecolor=color,
                                      edgecolor="none", alpha=alpha))


def style(ax):
    ax.set_facecolor(BG)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRIDLINE)
    ax.tick_params(colors=MUTED, labelsize=20)
    ax.grid(color=GRIDLINE, lw=1)
    ax.set_axisbelow(True)


# ------------------------------------------------------------------ scenes
def scene_hook(fig, t, d, ctx):
    txt(fig, 0.5, 0.80, f"F1 {ctx['year']} · DATA STORY", 34, ACCENT, "bold",
        alpha=prog(t, 0.1, 0.5))
    for i, line in enumerate(["DOES STAYING", "OUT LONGER", "ON TYRES WIN", "POSITIONS?"]):
        p = prog(t, 0.3 + 0.25 * i, 0.6)
        txt(fig, 0.5, 0.68 - 0.062 * i - 0.02 * (1 - p), line, 84, INK, "bold", alpha=p)
    txt(fig, 0.5, 0.39, "Every completed stint, analysed", 36, INK_2, alpha=prog(t, 1.6, 0.6))


def scene_data(fig, t, d, ctx):
    txt(fig, 0.5, 0.82, "THE DATA", 34, ACCENT, "bold", alpha=prog(t, 0, 0.4))
    items = [(ctx["races"], "races"), (4, "top teams"), (ctx["stints"], "stints"),
             (ctx["long"], "ran past the\npit window")]
    for i, (v, lab) in enumerate(items):
        x = 0.28 if i % 2 == 0 else 0.72
        y = 0.68 if i < 2 else 0.50
        a = prog(t, 0.2 + 0.3 * i, 0.5)
        box(fig, x - 0.2, y - 0.075, 0.4, 0.15, alpha=a)
        shown = int(round(v * prog(t, 0.2 + 0.3 * i, 1.4)))
        txt(fig, x, y + 0.02, f"{shown}", 88, ACCENT, "bold", alpha=a)
        txt(fig, x, y - 0.042, lab, 28, INK_2, alpha=a, linespacing=1.15)
    txt(fig, 0.5, 0.375, "Mercedes · Red Bull · Ferrari · McLaren", 30, INK_2,
        alpha=prog(t, 1.6, 0.6))


def scene_window(fig, t, d, ctx):
    ex = ctx["example"]
    txt(fig, 0.5, 0.84, "WHAT COUNTS AS 'RUNNING LONG'?", 32, ACCENT, "bold",
        alpha=prog(t, 0, 0.4))
    txt(fig, 0.5, 0.795, "The pit window comes from the field", 40, INK, "bold",
        alpha=prog(t, 0.2, 0.5))
    ax = fig.add_axes([0.08, 0.50, 0.84, 0.24])
    style(ax)
    ax.grid(False)
    ax.set_yticks([])
    ax.set_ylim(-1, 1)
    x = ex.tyre_life.to_numpy()
    ax.set_xlim(x.min() - 3, x.max() + 4)
    ax.set_xlabel("laps on the tyres when they came off\nMexico City GP · Soft tyres",
                  color=MUTED, fontsize=22, linespacing=1.3)
    w0, med, w1 = ex.window_from.iloc[0], ex.window_median.iloc[0], ex.window_to.iloc[0]
    band = prog(t, 0.35 * d, 0.6)
    if band:
        ax.axvspan(w0, w1, color=DOT, alpha=0.25 * band, lw=0)
        ax.text((w0 + w1) / 2, 0.8, "middle half of the field", ha="center", fontsize=22,
                color=INK_2, alpha=band, zorder=5, bbox={**LABEL_BOX, "alpha": band})
    if t > 0.45 * d:
        ax.axvline(med, color=INK, lw=2.5, ls=(0, (6, 4)), alpha=prog(t, 0.45 * d, 0.4))
        a_med = prog(t, 0.45 * d, 0.4)
        ax.text(med, -0.85, f"median {med:.0f}", ha="center", fontsize=22, color=INK,
                alpha=a_med, zorder=5, bbox={**LABEL_BOX, "alpha": a_med})
    order = np.argsort(x)
    jit = np.random.default_rng(3).uniform(-0.45, 0.45, len(x))
    for k, i in enumerate(order):
        a = prog(t, 0.6 + 0.12 * k, 0.3)
        if a:
            c = ACCENT if ex.exceeded.iloc[i] else DOT
            ax.scatter(x[i], jit[i], s=260, color=c, alpha=a, lw=0)
    ant = ex[ex.driver == "ANT"]
    if len(ant) and t > 0.62 * d:
        i = ex.index.get_loc(ant.index[0])
        a = prog(t, 0.62 * d, 0.5)
        ax.scatter(x[i], jit[i], s=900, facecolor="none", edgecolor=INK, lw=3, alpha=a)
        ax.annotate(f"Antonelli: {int(x[i])} laps", (x[i], jit[i]), xytext=(-40, 70),
                    textcoords="offset points", ha="right", fontsize=26, color=INK,
                    fontweight="bold", alpha=a, zorder=6, bbox={**LABEL_BOX, "alpha": a},
                    arrowprops=dict(arrowstyle="-", color=INK, alpha=a))
    txt(fig, 0.5, 0.40, f"Running long = past the window\nand {pw.EXTRA_LAPS}+ laps past the median",
        34, INK, "bold", alpha=prog(t, 0.55 * d, 0.5), linespacing=1.3)


def _scatter_scene(fig, t, d, ctx, y, kicker, title, r):
    df = ctx["df"]
    txt(fig, 0.5, 0.86, kicker, 32, ACCENT, "bold", alpha=prog(t, 0, 0.4))
    txt(fig, 0.5, 0.815, title, 48, INK, "bold", alpha=prog(t, 0.15, 0.5))
    ax = fig.add_axes([0.15, 0.50, 0.78, 0.28])
    style(ax)
    xs = df.beyond_median.to_numpy()
    ys = df[y].to_numpy() + np.random.default_rng(1).uniform(-0.2, 0.2, len(df))
    ax.set_xlim(xs.min() - 2, xs.max() + 2)
    ax.set_ylim(ys.min() - 1.5, ys.max() + 1.5)
    ax.axhline(0, color=MUTED, lw=1.2)
    ax.axvline(0, color=MUTED, lw=1.2)
    ax.set_xlabel("laps past the field's median", color=MUTED, fontsize=24)
    ax.set_ylabel("places gained", color=MUTED, fontsize=24)
    order = np.argsort(np.random.default_rng(5).random(len(df)))
    shown = int(len(df) * prog(t, 0.5, 0.3 * d))
    idx = order[:shown]
    long_ = df.exceeded.to_numpy()[idx]
    ax.scatter(xs[idx][~long_], ys[idx][~long_], s=70, color=DOT, alpha=0.6, lw=0)
    ax.scatter(xs[idx][long_], ys[idx][long_], s=110, color=ACCENT, alpha=0.95, lw=0)
    pl = prog(t, 0.45 * d, 0.2 * d)
    if pl:
        b1, b0 = np.polyfit(xs, df[y], 1)
        lx = np.linspace(xs.min(), xs.min() + (xs.max() - xs.min()) * pl, 40)
        ax.plot(lx, b0 + b1 * lx, color=INK, lw=4, ls=(0, (6, 4)))
    # Legend as text so it stays legible at phone size.
    txt(fig, 0.16, 0.425, "●", 26, DOT, ha="left")
    txt(fig, 0.19, 0.425, "normal stints", 24, INK_2, ha="left")
    txt(fig, 0.52, 0.425, "●", 26, ACCENT, ha="left")
    txt(fig, 0.55, 0.425, "past the pit window", 24, INK_2, ha="left")
    a = prog(t, 0.62 * d, 0.4)
    if a:
        box(fig, 0.07, 0.285, 0.86, 0.11, alpha=a)
        rho = r.spearman_rho * prog(t, 0.62 * d, 0.25 * d)
        txt(fig, 0.27, 0.352, f"{rho:+.2f}", 76, ACCENT, "bold", alpha=a)
        txt(fig, 0.27, 0.307, f"correlation ({r.strength})", 24, INK_2, alpha=a)
        txt(fig, 0.66, 0.352, f"{10 * r.places_per_extra_lap_adjusted:+.1f} places", 56, INK,
            "bold", alpha=a)
        txt(fig, 0.66, 0.307, "per 10 extra laps", 24, INK_2, alpha=a)


def scene_direct(fig, t, d, ctx):
    _scatter_scene(fig, t, d, ctx, "direct", "FINDING 1 · AROUND THE PIT STOP",
                   "Clear gain", ctx["r_direct"])


def scene_finish(fig, t, d, ctx):
    _scatter_scene(fig, t, d, ctx, "finish_gain", "FINDING 2 · AT THE CHEQUERED FLAG",
                   "Smaller by the finish", ctx["r_finish"])


def scene_caveat(fig, t, d, ctx):
    txt(fig, 0.5, 0.80, "READ WITH CARE", 34, ACCENT, "bold", alpha=prog(t, 0, 0.4))
    txt(fig, 0.5, 0.72, "Correlation\nisn't causation", 76, INK, "bold",
        alpha=prog(t, 0.2, 0.6), linespacing=1.1)
    a = prog(t, 1.2, 0.6)
    box(fig, 0.08, 0.43, 0.84, 0.16, alpha=a)
    txt(fig, 0.5, 0.51, "Cars that are kind to their tyres\ncan run long AND are often fast",
        34, INK_2, alpha=a, linespacing=1.35)


def scene_takeaway(fig, t, d, ctx):
    txt(fig, 0.5, 0.82, "THE TAKEAWAY", 34, ACCENT, "bold", alpha=prog(t, 0, 0.4))
    for i, line in enumerate(["Running long buys", "track position", "at the stop."]):
        txt(fig, 0.5, 0.74 - 0.05 * i, line, 60, INK, "bold", alpha=prog(t, 0.2 + 0.2 * i, 0.5))
    txt(fig, 0.5, 0.56, "Pace decides the finish.", 60, ACCENT, "bold",
        alpha=prog(t, 1.2, 0.5))
    a = prog(t, 2.6, 0.5)
    box(fig, 0.12, 0.40, 0.76, 0.09, color=ACCENT, alpha=a)
    txt(fig, 0.5, 0.445, "What should I analyse next?", 40, BG, "bold", alpha=a)
    txt(fig, 0.5, 0.355, f"Data: OpenF1 · F1 {ctx['year']}", 26, MUTED, alpha=a)


# ------------------------------------------------------------------ script
def build_script(ctx):
    rd, rf = ctx["r_direct"], ctx["r_finish"]
    ant = ctx["example"][ctx["example"].driver == "ANT"]
    ant_laps = int(ant.tyre_life.iloc[0]) if len(ant) else None
    return [
        (scene_hook, 4.5,
         "Does staying out longer on your tyres actually win you positions in F1?"),
        (scene_data, 6.5,
         f"I analysed every completed stint of the {ctx['year']} season for the top four "
         f"teams: {ctx['races']} races, {ctx['stints']} stints."),
        (scene_window, 11.5,
         "First, what counts as running long? In each race, the pit window is where the "
         "middle half of the field stopped."
         + (f" Antonelli's {ant_laps} laps in Mexico? Way past it." if ant_laps else "")),
        (scene_direct, 10.0,
         f"Around the pit stop, the effect is clear: the longer the stint, the more places "
         f"gained. Correlation: {rd.spearman_rho:+.2f}."),
        (scene_finish, 10.0,
         f"But by the chequered flag it shrinks to {rf.spearman_rho:+.2f}, about "
         f"{spoken_places(10 * rf.places_per_extra_lap_adjusted)} for every ten extra laps."),
        (scene_caveat, 6.5,
         "Careful though: correlation isn't causation. Cars that are easy on their tyres "
         "are often simply fast."),
        (scene_takeaway, 8.0,
         "So running long buys track position at the stop, but pace decides the finish. "
         "What should I analyse next?"),
    ]


def spoken_places(x):
    """A place count as it is said aloud: 'half a place', 'one place', '1.2 places'."""
    x = abs(x)
    if 0.4 <= x < 0.6:
        return "half a place"
    if 0.95 <= x < 1.05:
        return "one place"
    return f"{x:.1f} places"


def timeline(script):
    """Scene start times; each scene lasts long enough to speak its line."""
    out, t = [], 0.0
    for fn, min_d, line in script:
        d = max(min_d, len(line.split()) / WORDS_PER_S + 1.0)
        out.append((fn, t, d, line))
        t += d
    return out, t


def caption_chunks(line, start, dur, max_words=6):
    """Split a voiceover line into short caption chunks timed by word count."""
    words = line.split()
    chunks = [words[i:i + max_words] for i in range(0, len(words), max_words)]
    speak = len(words) / WORDS_PER_S
    lead = max(0.0, (dur - speak) / 2) * 0.5
    out, t = [], start + lead
    for c in chunks:
        cd = len(c) / WORDS_PER_S
        out.append((t, t + cd, " ".join(c)))
        t += cd
    return out


def draw_caption(fig, text_):
    """Caption pill above the bottom UI area of Reels/Shorts (below y=0.20 is covered)."""
    fig.text(0.5, 0.245, text_, fontsize=40, color=INK, fontweight="bold", ha="center",
             va="center", wrap=True,
             bbox=dict(boxstyle="round,pad=0.45", fc="#000000", ec="none", alpha=0.55))


def srt_time(s):
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(sec):02d},{int((sec % 1) * 1000):03d}"


# ------------------------------------------------------------------ voice
TAIL = 1.0        # seconds of video after the last word


def audio_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip())


def speech_segments(path, n_scenes, noise_db=-35, min_gap=0.7):
    """Split a recording into n_scenes speech segments at its longest pauses.

    Returns [(speech_start, speech_end), ...] or None when there are too few pauses.
    """
    dur = audio_duration(path)
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af",
                          f"silencedetect=noise={noise_db}dB:d=0.25", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    if len(ends) < len(starts):
        ends.append(dur)
    gaps = list(zip(starts, ends))
    lead = gaps[0][1] if gaps and gaps[0][0] <= 0.05 else 0.0     # silence before speech
    trail = gaps[-1][0] if gaps and gaps[-1][1] >= dur - 0.05 else dur
    # Short silences mark where speech starts and ends; only pauses of min_gap or
    # more can be scene breaks.
    inner = [g for g in gaps if g[0] > 0.05 and g[1] < dur - 0.05 and g[1] - g[0] >= min_gap]
    if len(inner) < n_scenes - 1:
        return None, dur
    cuts = sorted(sorted(inner, key=lambda g: g[1] - g[0], reverse=True)[:n_scenes - 1])
    segs, s0 = [], lead
    for a, b in cuts:
        segs.append((s0, a))
        s0 = b
    segs.append((s0, trail))
    return segs, dur


def voice_timeline(script, segs, total_audio):
    """Scenes timed to the speech: each scene ends halfway through the pause after it."""
    bounds = [0.0] + [(segs[i][1] + segs[i + 1][0]) / 2 for i in range(len(segs) - 1)]
    bounds.append(max(total_audio, segs[-1][1]) + TAIL)
    scenes = [(fn, bounds[i], bounds[i + 1] - bounds[i], line)
              for i, (fn, _, line) in enumerate(script)]
    return scenes, bounds[-1]


def voice_captions(scenes, segs, max_words=6):
    """Caption chunks spread over each scene's actual speech, in proportion to words."""
    out = []
    for (_, _, _, line), (a, b) in zip(scenes, segs):
        words = line.split()
        chunks = [words[i:i + max_words] for i in range(0, len(words), max_words)]
        per_word = (b - a) / max(len(words), 1)
        t = a
        for c in chunks:
            out.append((t, t + len(c) * per_word, " ".join(c)))
            t += len(c) * per_word
    return out


def transcribe(path, out_json, model="small.en"):
    """Word timestamps from faster-whisper (downloads the model on first use)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    prompt = ("Formula 1 data analysis. Stint, stints, tyres, pit window, chequered flag, "
              "correlation.")
    segs, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(
        audio, word_timestamps=True, beam_size=5, initial_prompt=prompt)
    words = [{"w": w.word.strip(), "s": w.start, "e": w.end} for seg in segs for w in seg.words]
    out_json.write_text(json.dumps(words, indent=1))
    return words


def _norm(w):
    return re.sub(r"[^a-z0-9.]", "", w.lower()).strip(".")


def apply_fixes(words, fixes):
    """Replace misheard word sequences; new words share the old words' time span."""
    for old, new in fixes:
        o, n = old.split(), new.split()
        i = 0
        while i <= len(words) - len(o):
            if [_norm(x["w"]) for x in words[i:i + len(o)]] == [_norm(x) for x in o]:
                a, b = words[i]["s"], words[i + len(o) - 1]["e"]
                tail = re.sub(r"^.*?([.,?!:;]*)$", r"\1", words[i + len(o) - 1]["w"])
                step = (b - a) / len(n)
                repl = [{"w": t, "s": a + k * step, "e": a + (k + 1) * step}
                        for k, t in enumerate(n)]
                repl[-1]["w"] += tail
                words[i:i + len(o)] = repl
                i += len(n)
            else:
                i += 1
    return words


def transcript_scenes(script, words, audio_len):
    """Scene times and captions from a transcript matched to the script."""
    s_tokens, s_scene = [], []
    for k, (_, _, line) in enumerate(script):
        for w in line.split():
            s_tokens.append(_norm(w))
            s_scene.append(k)
    t_tokens = [_norm(x["w"]) for x in words]
    matcher = difflib.SequenceMatcher(None, s_tokens, t_tokens, autojunk=False)
    first = {}  # scene -> transcript indices of matched words
    for blk in matcher.get_matching_blocks():
        for d in range(blk.size):
            first.setdefault(s_scene[blk.a + d], []).append(blk.b + d)
    if len(first) < len(script):
        return None
    starts = [0]
    for k in range(1, len(script)):
        lo, hi = max(first[k - 1]), min(first[k])
        if hi <= lo:
            return None
        # The scene break is the longest silence between the two scenes' matched words.
        j = max(range(lo, hi), key=lambda i: words[i + 1]["s"] - words[i]["e"])
        starts.append(j + 1)
    starts.append(len(words))
    bounds = [0.0] + [(words[starts[k] - 1]["e"] + words[starts[k]]["s"]) / 2
                      for k in range(1, len(script))] + [max(audio_len, words[-1]["e"]) + TAIL]
    scenes = [(fn, bounds[k], bounds[k + 1] - bounds[k], line)
              for k, (fn, _, line) in enumerate(script)]
    captions = []
    for k in range(len(script)):
        chunks = phrase_chunks(words[starts[k]:starts[k + 1]])
        for i, chunk in enumerate(chunks):
            end = chunks[i + 1][0]["s"] if i + 1 < len(chunks) else chunk[-1]["e"] + 0.3
            captions.append((chunk[0]["s"], min(end, bounds[k + 1]), join_words(chunk)))
    return scenes, bounds[-1], captions


def join_words(ws):
    """Join transcript words; pieces Whisper splits off ('.43', ',') attach to the last."""
    out = ""
    for x in ws:
        w = x["w"]
        out += w if (out and re.match(r"^[.,?!:;%]", w)) or not out else " " + w
    return out


def phrase_chunks(ws, max_words=6):
    """Caption chunks that break at sentence ends (and commas once long enough)."""
    chunks, cur = [], []
    for i, x in enumerate(ws):
        cur.append(x)
        nxt = ws[i + 1]["w"] if i + 1 < len(ws) else ""
        if re.match(r"^[.,?!]", nxt):   # a split-off piece follows: keep it with this word
            continue
        n = len(cur)
        ahead = [w["w"] for w in ws[i + 1:i + 3]]
        ends_soon = any(re.search(r"[.?!]$", w) for w in ahead)
        if n >= max_words and ends_soon and n < max_words + 2:
            continue  # stretch a little rather than strand a sentence's last words
        if (n >= max_words or (n >= 2 and re.search(r"[.?!]$", x["w"]))
                or (n >= 4 and x["w"].endswith(","))):
            chunks.append(cur)
            cur = []
    if cur:
        if chunks and len(cur) == 1 and len(chunks[-1]) < 8:
            chunks[-1].extend(cur)
        else:
            chunks.append(cur)
    return chunks


def add_voice(video, voice, out):
    """Clean the voice (rumble filter, light denoise, loudness -16 LUFS) and mux it."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(voice),
         "-filter_complex",
         "[1:a]highpass=f=80,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11,apad[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)],
        check=True)


# ------------------------------------------------------------------ main
def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--voice", help="your recording of voiceover_script.txt (any audio format)")
    parser.add_argument("--transcript", help="reuse a saved transcript_words.json instead of "
                        "transcribing the recording again")
    parser.add_argument("--fix", action="append", default=[], metavar="HEARD=MEANT",
                        help='correct a misheard phrase in the captions, e.g. "by track=buys track"')
    args = parser.parse_args()
    sys.argv = [sys.argv[0], "--year", str(args.year)]
    df, res = lsc.main()
    main_res = res[res["sample"] == "All kept stints"].set_index("outcome")
    ctx = {
        "year": args.year, "df": df, "races": len(pw.held_races(args.year)),
        "stints": len(df), "long": int(df.exceeded.sum()),
        "r_direct": main_res.loc["Start of stint -> 3 laps after stop"],
        "r_finish": main_res.loc["Start of stint -> race finish"],
        "example": window_example(args.year),
    }
    script = build_script(ctx)
    scenes, total = timeline(script)
    captions = [c for _, s, d, line in scenes for c in caption_chunks(line, s, d)]
    out = HERE / "output" / "video_long_stints"
    out.mkdir(parents=True, exist_ok=True)
    if args.voice:
        audio_len = audio_duration(args.voice)
        if args.transcript:
            words = json.loads(open(args.transcript).read())
        else:
            words = transcribe(args.voice, out / "transcript_words.json")
        timed = None
        if words:
            fixes = [tuple(f.split("=", 1)) for f in args.fix]
            words = apply_fixes(words, fixes)
            timed = transcript_scenes(script, words, audio_len)
        if timed:
            scenes, total, captions = timed
            print("Captions from the transcript:", " ".join(x["w"] for x in words))
        else:
            print("No usable transcript: splitting the recording at its longest pauses.")
            segs, audio_len = speech_segments(args.voice, len(script))
            if segs is None:
                raise SystemExit(
                    f"Couldn't find {len(script) - 1} pauses in the recording. Re-record with "
                    "a pause of about 1-2 seconds between scenes (see voiceover_script.txt).")
            scenes, total = voice_timeline(script, segs, audio_len)
            captions = voice_captions(scenes, segs)
        print("Scenes timed to your voice:",
              ", ".join(f"{d:.1f}s" for _, _, d, _ in scenes))

    mp4 = out / f"long_stints_{args.year}{'_silent_timed' if args.voice else ''}.mp4"
    if not args.voice:  # with a voice, keep the script the recording was made from
        with open(out / "voiceover_script.txt", "w") as f:
            f.write(f"Voiceover script · total {total:.0f}s · about {WORDS_PER_S} "
                    "words/second\n\nRecord it in one take and pause for 1-2 seconds "
                    "between scenes.\n\n")
            for i, (_, s, d, line) in enumerate(scenes, start=1):
                f.write(f"[{s:4.1f}s - {s + d:4.1f}s] Scene {i}\n{line}\n\n")
    with open(out / "captions.srt", "w") as f:
        for i, (a, b, c) in enumerate(captions, start=1):
            f.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{c}\n\n")

    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
         "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)],
        stdin=subprocess.PIPE)
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
    n = int(round(total * FPS))
    for k in range(n):
        t = k / FPS
        fig.clf()
        fig.patch.set_facecolor(BG)
        for fn, s, d, _ in scenes:
            if s <= t < s + d:
                fn(fig, t - s, d, ctx)
                edge = min(t - s, s + d - t)
                if edge < FADE:  # fade in/out at scene edges
                    fig.patches.append(Rectangle((0, 0), 1, 1, transform=fig.transFigure,
                                                 color=BG, alpha=1 - edge / FADE, zorder=50))
                break
        for a, b, c in captions:
            if a <= t < b:
                draw_caption(fig, c)
                break
        fig.canvas.draw()
        enc.stdin.write(bytes(fig.canvas.buffer_rgba()))
        if k % (FPS * 10) == 0:
            print(f"  frame {k}/{n}", flush=True)
    enc.stdin.close()
    enc.wait()
    plt.close(fig)
    if args.voice:
        final = out / f"long_stints_{args.year}_voice.mp4"
        add_voice(mp4, args.voice, final)
        mp4.unlink()
        print(f"Saved {final} ({total:.1f}s) and captions.srt")
    else:
        print(f"Saved {mp4} ({total:.1f}s), voiceover_script.txt and captions.srt")


if __name__ == "__main__":
    main()
