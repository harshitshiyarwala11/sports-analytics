"""LinkedIn carousel: does running a stint long (past the pit window) gain positions?

Builds seven 1080x1350 slides from long_stint_correlation.py's results and joins
them into one PDF for a LinkedIn document post. Every number is computed from data.

    python f1/correlation_carousel.py --year 2026
"""

import argparse
import sys

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402
from PIL import Image  # noqa: E402

import long_stint_correlation as lsc  # noqa: E402
import pit_windows as pw  # noqa: E402
from practice_race_pace import HERE  # noqa: E402
from track_dominance import BG, INK, INK_2, MUTED  # noqa: E402

ACCENT = "#FFB000"
DOT = "#3987E5"
GRIDLINE = "#2A3854"
PANEL = "#16223A"
LABEL_BOX = dict(boxstyle="round,pad=0.25", fc="#142A4B", ec="none")  # = window band colour
plt.rcParams["font.family"] = "Liberation Sans"


def canvas():
    fig = plt.figure(figsize=(10.8, 13.5), dpi=100)
    fig.patch.set_facecolor(BG)
    return fig


def text(fig, x, y, s, size, color=INK, weight="normal", ha="center", **kw):
    fig.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va="center", **kw)


def footer(fig, page, total, year):
    text(fig, 0.07, 0.04, f"Data: OpenF1 timing, stints & positions · F1 {year}", 15, MUTED,
         ha="left")
    text(fig, 0.93, 0.04, f"{page} / {total}", 15, MUTED, ha="right")


def panel(fig, x, y, w, h):
    fig.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.015",
                                      transform=fig.transFigure, facecolor=PANEL,
                                      edgecolor="none"))


def style(ax):
    ax.set_facecolor(BG)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRIDLINE)
    ax.tick_params(colors=MUTED, labelsize=15)
    ax.grid(color=GRIDLINE, lw=0.8)
    ax.set_axisbelow(True)


def scatter_slide(path, df, y, title, kicker, r, page, total, year, note):
    fig = canvas()
    text(fig, 0.5, 0.93, kicker.upper(), 22, ACCENT, "bold")
    text(fig, 0.5, 0.885, title, 38, INK, "bold")
    ax = fig.add_axes([0.13, 0.36, 0.80, 0.44])
    style(ax)
    jitter = np.random.default_rng(1).uniform(-0.18, 0.18, len(df))
    long_ = df.exceeded.to_numpy()
    ax.scatter(df.beyond_median[~long_], df[y][~long_] + jitter[~long_], s=38, color=DOT,
               alpha=0.55, lw=0, label="Normal-length stints")
    ax.scatter(df.beyond_median[long_], df[y][long_] + jitter[long_], s=60, color=ACCENT,
               alpha=0.95, lw=0, label="Past the pit window")
    b1, b0 = np.polyfit(df.beyond_median, df[y], 1)
    xs = np.linspace(df.beyond_median.min(), df.beyond_median.max(), 50)
    ax.plot(xs, b0 + b1 * xs, color=INK, lw=2.5, ls=(0, (6, 4)))
    ax.axhline(0, color=MUTED, lw=1)
    ax.axvline(0, color=MUTED, lw=1)
    ax.set_xlabel("laps past the field's median tyre life", color=MUTED, fontsize=17)
    ax.set_ylabel("places gained", color=MUTED, fontsize=17)
    ax.legend(loc="upper left", frameon=False, fontsize=15, labelcolor=INK)
    panel(fig, 0.07, 0.13, 0.86, 0.15)
    text(fig, 0.24, 0.235, f"{r.spearman_rho:+.2f}", 52, ACCENT, "bold")
    text(fig, 0.24, 0.17, f"correlation ({r.strength})", 17, INK_2)
    text(fig, 0.62, 0.235, f"{10 * r.places_per_extra_lap_adjusted:+.1f} places", 40, INK,
         "bold")
    text(fig, 0.62, 0.17, "per 10 extra laps (adjusted)", 17, INK_2)
    text(fig, 0.5, 0.095, note, 15, MUTED)
    footer(fig, page, total, year)
    fig.savefig(path, facecolor=BG)
    plt.close(fig)


def window_example(year):
    """Mexico City soft-tyre stints (whole field) for the window illustration."""
    for s in pw.held_races(year):
        if s["location"] == "Mexico City":
            st = pw.add_windows(pw.race_stints(s))
            return st[st.compound == "SOFT"]
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--year", type=int, required=True)
    args = parser.parse_args()
    sys.argv = [sys.argv[0], "--year", str(args.year)]
    df, res = lsc.main()
    races = len(pw.held_races(args.year))
    main_res = res[res["sample"] == "All kept stints"].set_index("outcome")
    direct = main_res.loc["Start of stint -> 3 laps after stop"]
    finish = main_res.loc["Start of stint -> race finish"]
    n_long = int(df.exceeded.sum())
    out = HERE / "output" / "carousel_long_stints"
    out.mkdir(parents=True, exist_ok=True)
    total = 7
    paths = []

    # 1 · Hook
    fig = canvas()
    text(fig, 0.5, 0.80, f"F1 {args.year} · DATA STORY", 24, ACCENT, "bold")
    text(fig, 0.5, 0.65, "DOES RUNNING\nLONG ON TYRES\nWIN POSITIONS?", 64, INK, "bold",
         linespacing=1.12)
    text(fig, 0.5, 0.45, f"Every completed stint · {races} races\n"
         "Mercedes · Red Bull · Ferrari · McLaren", 26, INK_2, linespacing=1.5)
    text(fig, 0.5, 0.30, "Swipe →", 32, ACCENT, "bold")
    footer(fig, 1, total, args.year)
    paths.append(out / "01_hook.png")
    fig.savefig(paths[-1], facecolor=BG)
    plt.close(fig)

    # 2 · Data & method
    fig = canvas()
    text(fig, 0.5, 0.90, "THE DATA", 22, ACCENT, "bold")
    stats_ = [(f"{races}", "races"), ("4", "top teams"), (f"{len(df)}", "stints analysed"),
              (f"{n_long}", "ran past the pit window")]
    for i, (v, lab) in enumerate(stats_):
        x = 0.27 if i % 2 == 0 else 0.73
        y = 0.75 if i < 2 else 0.58
        panel(fig, x - 0.20, y - 0.065, 0.40, 0.13)
        text(fig, x, y + 0.02, v, 54, ACCENT, "bold")
        text(fig, x, y - 0.035, lab, 19, INK_2)
    text(fig, 0.5, 0.45, "Left out so luck doesn't skew it", 26, INK, "bold")
    for i, line in enumerate(["Races the driver didn't finish (DNF / DNS / DSQ)",
                              "Pit stops under a safety car or VSC",
                              "Stops where a time penalty was served",
                              "Red-flag tyre changes and wet tyres",
                              "Position changes on lap 1"]):
        text(fig, 0.5, 0.39 - 0.045 * i, line, 21, INK_2)
    footer(fig, 2, total, args.year)
    paths.append(out / "02_data.png")
    fig.savefig(paths[-1], facecolor=BG)
    plt.close(fig)

    # 3 · What is "past the pit window"
    fig = canvas()
    text(fig, 0.5, 0.90, "WHAT COUNTS AS 'RUNNING LONG'?", 22, ACCENT, "bold")
    text(fig, 0.5, 0.835, "The pit window comes from the field", 34, INK, "bold")
    ex = window_example(args.year)
    ax = fig.add_axes([0.10, 0.50, 0.80, 0.25])
    style(ax)
    ax.grid(False)
    if ex is not None and len(ex):
        w0, med, w1 = ex.window_from.iloc[0], ex.window_median.iloc[0], ex.window_to.iloc[0]
        ax.axvspan(w0, w1, color=DOT, alpha=0.25, lw=0)
        ax.axvline(med, color=INK, lw=2, ls=(0, (6, 4)))
        y = np.random.default_rng(3).uniform(-0.25, 0.25, len(ex))
        colours = np.where(ex.exceeded, ACCENT, DOT)
        ax.scatter(ex.tyre_life, y, s=140, c=colours, lw=0)
        ant = ex[ex.driver == "ANT"]
        if len(ant):
            ax.annotate(f"Antonelli: {int(ant.tyre_life.iloc[0])} laps",
                        (ant.tyre_life.iloc[0], y[ex.index.get_loc(ant.index[0])]),
                        xytext=(-70, 48), textcoords="offset points", ha="right",
                        color=INK, fontsize=16, fontweight="bold", bbox=LABEL_BOX,
                        arrowprops=dict(arrowstyle="-", color=INK))
        ax.text((w0 + w1) / 2, 0.62, "middle half of the field", ha="center", color=INK_2,
                fontsize=15, bbox=LABEL_BOX)
        ax.text(med, -0.62, f"median {med:.0f}", ha="center", color=INK, fontsize=15,
                bbox=LABEL_BOX)
        ax.set_ylim(-0.8, 0.8)
        ax.set_yticks([])
        ax.set_xlabel("laps on the tyres when they came off · Mexico City, Soft tyres",
                      color=MUTED, fontsize=16)
    for i, line in enumerate([
            "For each race and tyre, the window = where the middle half",
            "of the field made a normal pit stop",
            f"Running long = past the window AND {pw.EXTRA_LAPS}+ laps past the median"]):
        text(fig, 0.5, 0.36 - 0.05 * i, line, 22, INK_2 if i < 2 else INK,
             "bold" if i == 2 else "normal")
    footer(fig, 3, total, args.year)
    paths.append(out / "03_window.png")
    fig.savefig(paths[-1], facecolor=BG)
    plt.close(fig)

    # 4 · Around the stop
    paths.append(out / "04_around_stop.png")
    scatter_slide(paths[-1], df, "direct", "Clear gain around the stop", "Finding 1",
                  direct, 4, total, args.year,
                  f"Long stints: {direct.avg_gain_long_stints:+.1f} places on average · "
                  f"normal stints: {direct.avg_gain_other_stints:+.1f} "
                  f"(start of stint → 3 laps after stop)")

    # 5 · At the finish
    paths.append(out / "05_at_finish.png")
    scatter_slide(paths[-1], df, "finish_gain", "Smaller by the finish", "Finding 2",
                  finish, 5, total, args.year,
                  f"Long stints: {finish.avg_gain_long_stints:+.1f} places on average · "
                  f"normal stints: {finish.avg_gain_other_stints:+.1f} "
                  f"(start of stint → race finish)")

    # 6 · Caveats
    fig = canvas()
    text(fig, 0.5, 0.90, "READ WITH CARE", 22, ACCENT, "bold")
    text(fig, 0.5, 0.835, "Correlation isn't causation", 38, INK, "bold")
    caveats = [
        ("Pace", "Cars that are kind to their tyres can run long\nand are often fast too"),
        ("Sample", f"Only {n_long} long stints, so the exact effect\nhas a wide margin"),
        ("Luck", "Places gained when cars ahead retire\nor team orders aren't removed"),
        ("Adjusted", "Regression accounts for start position,\nteam and tyre compound"),
    ]
    for i, (h, body) in enumerate(caveats):
        y = 0.72 - 0.15 * i
        panel(fig, 0.07, y - 0.06, 0.86, 0.12)
        text(fig, 0.11, y, h, 26, ACCENT, "bold", ha="left")
        text(fig, 0.36, y, body, 20, INK_2, ha="left", linespacing=1.4)
    footer(fig, 6, total, args.year)
    paths.append(out / "06_caveats.png")
    fig.savefig(paths[-1], facecolor=BG)
    plt.close(fig)

    # 7 · Takeaway
    fig = canvas()
    text(fig, 0.5, 0.82, "THE TAKEAWAY", 22, ACCENT, "bold")
    text(fig, 0.5, 0.66, "Running long buys\ntrack position at the stop.\nPace decides the finish.",
         44, INK, "bold", linespacing=1.25)
    text(fig, 0.5, 0.47, f"Around the stop: {direct.spearman_rho:+.2f} (moderate)\n"
         f"At the finish: {finish.spearman_rho:+.2f} (weak)", 28, INK_2, linespacing=1.5)
    text(fig, 0.5, 0.32, "What would you add to the model?", 30, ACCENT, "bold")
    footer(fig, 7, total, args.year)
    paths.append(out / "07_takeaway.png")
    fig.savefig(paths[-1], facecolor=BG)
    plt.close(fig)

    pdf = out / f"long_stints_carousel_{args.year}.pdf"
    images = [Image.open(p).convert("RGB") for p in paths]
    images[0].save(pdf, save_all=True, append_images=images[1:], resolution=100)
    print("Saved", len(paths), "slides and", pdf)


if __name__ == "__main__":
    main()
