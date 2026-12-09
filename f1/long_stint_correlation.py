"""Does running a stint longer (past the field's pit window) gain positions?

Correlates how far each completed stint ran past the field's median tyre life with
the places the driver gained, for the chosen teams, and adjusts for the main things
that can distort it.

Stints kept: completed dry stints (pit_windows.py rules) in races the driver
finished (no DNF / DNS / DSQ); stops under SC/VSC, red-flag tyre changes and stops
where a penalty was served are left out. For a first stint, the starting position is
taken after lap 1 so start-line chaos doesn't count.

Outcomes (positive = places gained):
  direct = position at stint start - position SETTLE_LAPS after the stop
  finish = position at stint start - finishing position

Statistics: Spearman rank correlation (positions are ranks), with a 95% interval
from resampling whole races; and an OLS regression of places gained on laps past
median, adjusted for position at stint start, team and compound (same resampling).

    python f1/long_stint_correlation.py --year 2026 \
        --teams Mercedes "Red Bull Racing" Ferrari McLaren
"""

import argparse

import numpy as np
import pandas as pd
from scipy import stats

import pit_windows as pw
from exceeded_positions import SETTLE_LAPS, position_lookup
from practice_race_pace import HERE, fetch

BOOT = 2000
RNG = np.random.default_rng(7)


def penalty_stops(session_key):
    """(car, lap) pairs within five laps of a 'PENALTY SERVED' message."""
    rc = pd.DataFrame(fetch("race_control", session_key=session_key))
    out = set()
    if rc.empty:
        return out
    for r in rc[rc.message.str.contains("PENALTY SERVED", na=False)].itertuples():
        car = pd.Series([r.message]).str.extract(r"CAR (\d+)")[0].iloc[0]
        if pd.notna(car) and pd.notna(r.lap_number):
            out.update((int(car), int(r.lap_number) - k) for k in range(0, 6))
    return out


def race_rows(session, stints):
    key = session["session_key"]
    at, grid = position_lookup(key)
    laps = pd.DataFrame(fetch("laps", session_key=key))
    laps["t"] = pd.to_datetime(laps.date_start, format="ISO8601")
    start_of = {(d, n): t for d, n, t in zip(laps.driver_number, laps.lap_number, laps.t)}
    result = pd.DataFrame(fetch("session_result", session_key=key))
    finish = {}
    for r in result.itertuples():
        bad = any(bool(getattr(r, f, False)) for f in ("dnf", "dns", "dsq"))
        if not bad and pd.notna(r.position):
            finish[r.driver_number] = int(r.position)
    pens = penalty_stops(key)
    rows = []
    for s in stints.itertuples():
        d = s.driver_number
        if d not in finish:
            continue  # retired, did not start or disqualified: whole race left out
        first_lap = int(s.lap_start)
        # First stint: position after lap 1, so the start itself doesn't count.
        ref_lap = 2 if first_lap <= 1 else first_lap
        rows.append({
            "stint_key": s.Index,
            "pos_stint_start": at(d, start_of.get((d, ref_lap))),
            "pos_after_stop": at(d, start_of.get((d, int(s.lap_end) + SETTLE_LAPS))),
            "finish": finish[d],
            "grid": grid.get(d),
            "penalty_at_stop": (d, int(s.lap_end)) in pens,
        })
    return pd.DataFrame(rows)


def spearman_ci(df, x, y):
    """Spearman rho, p-value and a 95% interval from resampling races."""
    rho, p = stats.spearmanr(df[x], df[y])
    races = df.race.unique()
    groups = {r: g for r, g in df.groupby("race")}
    boot = []
    for _ in range(BOOT):
        pick = RNG.choice(races, len(races), replace=True)
        b = pd.concat([groups[r] for r in pick])
        if b[x].nunique() > 1 and b[y].nunique() > 1:
            boot.append(stats.spearmanr(b[x], b[y])[0])
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return rho, p, lo, hi


def ols_effect(df, y):
    """Places gained per extra lap past median, adjusted for start position, team, compound."""
    def coef(d):
        X = pd.get_dummies(d[["team", "compound"]], drop_first=True, dtype=float)
        X.insert(0, "pos_stint_start", d.pos_stint_start.astype(float))
        X.insert(0, "beyond_median", d.beyond_median.astype(float))
        X.insert(0, "const", 1.0)
        beta, *_ = np.linalg.lstsq(X.to_numpy(), d[y].to_numpy(float), rcond=None)
        return beta[1]
    est = coef(df)
    races = df.race.unique()
    groups = {r: g for r, g in df.groupby("race")}
    boot = [coef(pd.concat([groups[r] for r in RNG.choice(races, len(races), replace=True)]))
            for _ in range(BOOT)]
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return est, lo, hi


def strength(rho):
    a = abs(rho)
    return ("none" if a < 0.1 else "weak" if a < 0.3 else "moderate" if a < 0.5
            else "strong")


def analyse(df, label):
    rows = []
    for y, name in (("direct", "Start of stint -> 3 laps after stop"),
                    ("finish_gain", "Start of stint -> race finish")):
        rho, p, lo, hi = spearman_ci(df, "beyond_median", y)
        eff, elo, ehi = ols_effect(df, y)
        ex, nx = df[df.exceeded][y], df[~df.exceeded][y]
        rows.append({
            "sample": label, "outcome": name, "stints": len(df),
            "spearman_rho": rho, "rho_95ci": f"{lo:+.2f} to {hi:+.2f}", "p_value": p,
            "strength": strength(rho),
            "places_per_extra_lap_adjusted": eff, "per_lap_95ci": f"{elo:+.3f} to {ehi:+.3f}",
            "avg_gain_long_stints": ex.mean(), "avg_gain_other_stints": nx.mean(),
            "long_stints": len(ex),
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--teams", nargs="+",
                        default=["Mercedes", "Red Bull Racing", "Ferrari", "McLaren"])
    args = parser.parse_args()
    sessions = [s for s in fetch("sessions", year=args.year, session_name="Race")
                if pd.Timestamp(s["date_end"]) < pd.Timestamp.now(tz="UTC")]
    frames = [pw.race_stints(s).assign(session_key=s["session_key"]) for s in sessions]
    # The window comes from the whole field, then we keep the chosen teams.
    st = pw.add_windows(pd.concat([f for f in frames if not f.empty], ignore_index=True))
    st = st[st.team.isin(args.teams)]
    by_session = {s["session_key"]: s for s in sessions}
    pos = pd.concat([race_rows(by_session[k], g) for k, g in st.groupby("session_key")])
    df = st.join(pos.set_index("stint_key"), how="inner")
    n_all = len(df)
    df = df.dropna(subset=["pos_stint_start", "pos_after_stop"])
    dropped = {
        "under SC/VSC": int(df.under_sc.sum()),
        "penalty served at stop": int((~df.under_sc & df.penalty_at_stop).sum()),
    }
    df = df[~df.under_sc & ~df.penalty_at_stop].copy()
    df["direct"] = df.pos_stint_start - df.pos_after_stop
    df["finish_gain"] = df.pos_stint_start - df.finish

    results = []
    results += analyse(df, "All kept stints")
    results += analyse(df[df.pos_stint_start > 1], "Without stints started in P1")
    results += analyse(df[df.race != "Monte Carlo"], "Without Monaco")
    res = pd.DataFrame(results)
    pd.set_option("display.width", 250)
    print(f"{len(sessions)} races; teams: {', '.join(args.teams)}")
    print(f"Stints in finished races: {n_all}; left out: {dropped}; kept: {len(df)} "
          f"({int(df.exceeded.sum())} past the window)")
    print(res.round(3).to_string(index=False))

    out = HERE / "output"
    out.mkdir(exist_ok=True)
    path = out / f"{args.year}_long_stint_correlation.xlsx"
    cols = ["date", "race", "driver", "team", "compound", "lap_start", "lap_end", "tyre_life",
            "window_median", "beyond_median", "exceeded", "pos_stint_start", "pos_after_stop",
            "finish", "direct", "finish_gain"]
    with pd.ExcelWriter(path) as xl:
        res.round(3).to_excel(xl, sheet_name="Results", index=False)
        df.sort_values(["date", "driver", "lap_start"])[cols].round(2).to_excel(
            xl, sheet_name="Stints used", index=False)
    print("Saved", path)
    return df, res


if __name__ == "__main__":
    main()
