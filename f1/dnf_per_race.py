"""Number of DNFs (did not finish) in every Grand Prix, for a range of seasons.

Source: Jolpica F1 API (api.jolpi.ca), the community continuation of the Ergast
database. Sprint races are not included. Responses are cached in f1/data/jolpica/.

DNFs (official) = cars that started but were not classified at the finish: Ergast's
positionText "R" (retired) or "N" (not classified). A car that stops after covering
90% of the distance is still classified, so it is NOT an official DNF; those appear
in "Retired before the flag", which counts every starter that did not take the
chequered flag (official DNFs + classified retirements). Disqualifications and cars
that did not start have their own columns and are in neither count.

    python f1/dnf_per_race.py --from 2022 --to 2026
"""

import argparse
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
CACHE = HERE / "data" / "jolpica"
API = "https://api.jolpi.ca/ergast/f1"
FINISHED = re.compile(r"^(Finished|Lapped|\+\d+ Laps?)$")


def season_results(year):
    """Every race result row of a season (all pages), cached."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"results_{year}.json"
    if path.exists():
        return json.loads(path.read_text())
    races, offset = {}, 0
    while True:
        for attempt in range(5):
            resp = requests.get(f"{API}/{year}/results.json",
                                params={"limit": 100, "offset": offset}, timeout=60)
            if resp.status_code != 429:
                break
            time.sleep(2 ** attempt)  # the API rate-limits bursts
        resp.raise_for_status()
        data = resp.json()["MRData"]
        for race in data["RaceTable"]["Races"]:
            key = int(race["round"])
            if key in races:
                races[key]["Results"].extend(race["Results"])
            else:
                races[key] = race
        offset += int(data["limit"])
        if offset >= int(data["total"]):
            break
        time.sleep(0.3)
    out = [races[k] for k in sorted(races)]
    path.write_text(json.dumps(out))
    return out


def race_table(first, last):
    rows = []
    for year in range(first, last + 1):
        for race in season_results(year):
            res = race["Results"]
            text = [r["positionText"] for r in res]
            status = [r["status"] for r in res]
            dns = sum(t in ("W", "F") or s == "Did not start" for t, s in zip(text, status))
            dsq = sum(t in ("D", "E") or s == "Disqualified" for t, s in zip(text, status))
            dnf = sum(t in ("R", "N") and s not in ("Did not start", "Disqualified")
                      for t, s in zip(text, status))
            classified_ret = sum(t.isdigit() and s != "Disqualified" and not FINISHED.match(s)
                                 for t, s in zip(text, status))
            causes = pd.Series([s for t, s in zip(text, status)
                                if t in ("R", "N") and s != "Did not start"]).value_counts()
            rows.append({
                "Season": year,
                "Round": int(race["round"]),
                "Grand Prix": race["raceName"],
                "Circuit": race["Circuit"]["circuitName"],
                "Country": race["Circuit"]["Location"]["country"],
                "Date": race["date"],
                "Entries": len(res),
                "Starters": len(res) - dns,
                "Classified finishers": len(res) - dns - dnf - dsq,
                "DNFs": dnf,
                "Retired before the flag": dnf + classified_ret,
                "Disqualified": dsq,
                "Did not start": dns,
                "DNF causes": ", ".join(f"{k} ({v})" if v > 1 else k
                                        for k, v in causes.items()),
            })
    return pd.DataFrame(rows)


def write_workbook(path, df, first, last):
    """Formatted workbook (imports cleanly into Google Sheets): data + notes."""
    wb = Workbook()
    ws = wb.active
    ws.title = "DNFs per race"
    ws.append(list(df.columns))
    for row in df.itertuples(index=False):
        ws.append(list(row))
    widths = {"Season": 8, "Round": 7, "Grand Prix": 26, "Circuit": 34, "Country": 14,
              "Date": 11, "Entries": 8, "Starters": 9, "Classified finishers": 11,
              "DNFs": 7, "Retired before the flag": 11, "Disqualified": 11,
              "Did not start": 9, "DNF causes": 40}
    for c, name in enumerate(df.columns, start=1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(name="Arial", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="1C5CAB")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = widths.get(name, 12)
    ws.row_dimensions[1].height = 32
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.font = Font(name="Arial", bold=cell.column == df.columns.get_loc("DNFs") + 1)
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = ws.dimensions

    notes = wb.create_sheet("Notes")
    lines = [
        f"F1 DNFs per Grand Prix, {first}-{last} seasons ({len(df)} races; sprint races not "
        "included).",
        "Source: Jolpica F1 API (api.jolpi.ca), the community continuation of the Ergast "
        "Developer API. Retrieved " + pd.Timestamp.now().strftime("%d %b %Y") + ".",
        "",
        "DNFs = cars that started the race but were not classified at the finish (the "
        "official definition).",
        "A car that stops after completing 90% of the race distance is still classified, "
        "so it is not an official DNF.",
        "Retired before the flag = every starter that did not take the chequered flag "
        "(official DNFs + classified retirements).",
        "Disqualified and Did not start are counted separately and are in neither DNF "
        "column.",
        "Starters = entries minus cars that did not start. Classified finishers = starters "
        "minus DNFs minus disqualified.",
        "DNF causes: the retirement reason recorded by the source; recent seasons mostly "
        "record only 'Retired'.",
        "Cancelled races (e.g. 2023 Emilia Romagna) have no row.",
    ]
    for i, line in enumerate(lines, start=1):
        notes.cell(row=i, column=1, value=line).font = Font(name="Arial", bold=i == 1)
    notes.column_dimensions["A"].width = 115
    wb.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="first", type=int, required=True)
    parser.add_argument("--to", dest="last", type=int, required=True)
    args = parser.parse_args()
    df = race_table(args.first, args.last)
    out = HERE / "output"
    out.mkdir(exist_ok=True)
    stem = f"f1_dnfs_per_race_{args.first}_{args.last}"
    df.to_csv(out / f"{stem}.csv", index=False)
    write_workbook(out / f"{stem}.xlsx", df, args.first, args.last)
    print(df.groupby("Season").agg(races=("Round", "count"), dnfs=("DNFs", "sum"),
                                   mean=("DNFs", "mean"), max=("DNFs", "max")).round(2))
    print("Saved", out / f"{stem}.csv", "and", out / f"{stem}.xlsx")
    return df


if __name__ == "__main__":
    main()
