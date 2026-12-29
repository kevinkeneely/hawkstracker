"""
Correlate HIM v1 against Dunks & Threes EPM.

Reads a manual-paste file from the DT leaderboard (one field per line,
41 lines per player: name, team·pos·age, GP, /GP_max, then 18 pairs of
(stat_value, stat_percentile), then rank).

Joins to HIM v1 by normalized player name and prints Pearson/Spearman
correlations plus the biggest HIM-vs-EPM disagreements.

Usage:
    python3 -m scripts.validate_him_vs_epm \
        --paste ~/Projects/hawkstracker/data/third-party/dt_epm_paste.txt
"""
import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.config import SEASON as DEFAULT_SEASON
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm

APP_PUBLIC = Path("app/public")
FIELDS_PER_PLAYER = 41


def norm_name(s) -> str:
    """Normalize a name to compare across sources — strip accents, lowercase,
    remove punctuation and whitespace. Returns empty string for non-string input."""
    if not isinstance(s, str) or not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def parse_dt_paste(path: Path) -> pd.DataFrame:
    """Parse the Dunks & Threes manual-paste file into a DataFrame."""
    text = path.read_text()
    lines = text.split("\n")
    # Strip trailing empties
    while lines and not lines[-1].strip():
        lines.pop()

    if len(lines) % FIELDS_PER_PLAYER != 0:
        print(f"[parse] WARNING: {len(lines)} lines, not divisible by {FIELDS_PER_PLAYER}")
        print(f"[parse] expected {FIELDS_PER_PLAYER} lines per player; parsing as many whole records as possible")
        lines = lines[:(len(lines) // FIELDS_PER_PLAYER) * FIELDS_PER_PLAYER]

    def _f(v):
        v = v.strip()
        if v == "":
            return float("nan")
        v = v.replace("−", "-").replace("+", "")  # unicode minus + leading plus
        try:
            return float(v)
        except ValueError:
            return float("nan")

    records = []
    for i in range(0, len(lines), FIELDS_PER_PLAYER):
        c = [x.strip() for x in lines[i:i + FIELDS_PER_PLAYER]]
        name = c[0]
        tpa_parts = [p.strip() for p in c[1].split("·")]
        team = tpa_parts[0] if len(tpa_parts) >= 1 else ""
        pos  = tpa_parts[1] if len(tpa_parts) >= 2 else ""
        try:
            age = int(tpa_parts[2]) if len(tpa_parts) >= 3 else None
        except ValueError:
            age = None
        try:
            gp = int(c[2])
        except ValueError:
            gp = None
        gp_max_s = c[3].lstrip("/")
        try:
            gp_max = int(gp_max_s)
        except ValueError:
            gp_max = None

        records.append({
            "name": name,
            "norm_name": norm_name(name),
            "team": team,
            "pos": pos,
            "age": age,
            "gp": gp,
            "gp_max": gp_max,
            "mp": _f(c[4]),
            "poss": _f(c[6]),
            "o_epm": _f(c[8]),
            "d_epm": _f(c[10]),
            "epm": _f(c[12]),
            "epm_wins": _f(c[14]),
            "rank_dt": int(c[40]) if c[40].isdigit() else None,
        })
    return pd.DataFrame(records)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default=DEFAULT_SEASON)
    ap.add_argument("--paste", required=True, help="path to dt_epm_paste.txt")
    ap.add_argument("--min-mp", type=int, default=300)
    args = ap.parse_args()
    season = args.season

    paste_path = Path(args.paste).expanduser()
    if not paste_path.exists():
        print(f"ERROR: paste file not found: {paste_path}")
        sys.exit(1)

    print(f"\n[validate] HIM v1 vs Dunks & Threes EPM — {season}\n")

    # Parse DT paste
    print(f"[dt] parsing {paste_path}")
    dt = parse_dt_paste(paste_path)
    print(f"[dt] parsed {len(dt)} players (ranks {int(dt['rank_dt'].min())}-{int(dt['rank_dt'].max())})")
    print(f"[dt] EPM range: [{dt['epm'].min():+.2f}, {dt['epm'].max():+.2f}]")

    # Fit HIM v1
    sp = APP_PUBLIC / f"stints-{season}.json"
    pp = APP_PUBLIC / f"player_games-{season}.json"
    stints = pd.DataFrame(json.loads(sp.read_text())["stints"])
    pg_rows = json.loads(pp.read_text())["rows"]
    player_games = pd.DataFrame(pg_rows)
    names = {r["player_id"]: r.get("player_name") or str(r["player_id"]) for r in pg_rows}

    print(f"\n[him] fitting HIM v1 on {len(stints):,} stints...")
    t0 = time.time()
    use_lev = "w_lev" in stints.columns
    ratings = fit_split_prior_rapm(stints, player_games, use_leverage=use_lev)
    print(f"[him] ✓ fit in {time.time()-t0:.1f}s ({len(ratings):,} players rated)")
    ratings["name"] = ratings["player_id"].map(names)
    ratings["norm_name"] = ratings["name"].apply(norm_name)

    # Join on normalized name
    merged = ratings.merge(dt, on="norm_name", how="inner", suffixes=("_him", "_dt"))
    # Attach MP filter
    mp_total = player_games.groupby("player_id")["mp"].sum().rename("mp_total")
    merged = merged.merge(mp_total, on="player_id", how="left")

    print(f"\n[join] matched {len(merged)} / {len(dt)} DT players to HIM output")
    unmatched = dt.loc[~dt["norm_name"].isin(ratings["norm_name"])]
    if len(unmatched) > 0:
        print(f"[join] unmatched DT names (likely different formatting):")
        for n in unmatched["name"].head(10):
            print(f"       - {n}")

    rot = merged.loc[merged["mp_total"] >= args.min_mp].copy()
    print(f"[join] rotation filter: {len(rot)} players with {args.min_mp}+ MP")
    if len(rot) < 10:
        print("[join] too few overlapping players for meaningful correlation; stopping")
        return

    # Correlations
    r_tot_p  = rot["total_impact"].corr(rot["epm"])
    r_tot_s  = rot["total_impact"].corr(rot["epm"], method="spearman")
    r_off_p  = rot["o_impact"].corr(rot["o_epm"])
    r_def_p  = rot["d_impact"].corr(rot["d_epm"])

    print(f"\n━━━━━ HIM v1 vs EPM correlations (N={len(rot)}) ━━━━━")
    print(f"  total_impact ↔ EPM:    Pearson = {r_tot_p:+.3f}   Spearman = {r_tot_s:+.3f}")
    print(f"  o_impact     ↔ O-EPM:  Pearson = {r_off_p:+.3f}")
    print(f"  d_impact     ↔ D-EPM:  Pearson = {r_def_p:+.3f}")
    print(f"\n  Expected for a real RAPM-style metric vs the gold standard:")
    print(f"    r = 0.80+  →  HIM is in the real-metric neighborhood")
    print(f"    r = 0.60-0.80  →  HIM has signal but diverges meaningfully (could be OK or a real gap)")
    print(f"    r = 0.40-0.60  →  weak alignment; something's probably off")
    print(f"    r < 0.40  →  something is wrong")

    # Side-by-side table
    tbl = rot[["name_him", "epm", "total_impact", "o_epm", "o_impact", "d_epm", "d_impact", "mp_total"]] \
          .copy().rename(columns={"name_him": "name"})
    tbl["him_vs_epm_diff"] = tbl["total_impact"] - tbl["epm"]

    print(f"\n━━━━━ Side-by-side (all {len(tbl)} matched rotation players, sorted by EPM) ━━━━━")
    for _, r in tbl.sort_values("epm", ascending=False).iterrows():
        print(f"  {r['name']:<24s}  EPM {r['epm']:+5.2f}  HIM {r['total_impact']:+5.2f}  "
              f"Δ={r['him_vs_epm_diff']:+5.2f}   "
              f"(off: EPM {r['o_epm']:+.2f} vs HIM {r['o_impact']:+.2f}; "
              f"def: EPM {r['d_epm']:+.2f} vs HIM {r['d_impact']:+.2f})")

    print(f"\n━━━━━ Biggest HIM-OVER-ranks EPM (HIM says star, EPM says role player) ━━━━━")
    for _, r in tbl.nlargest(5, "him_vs_epm_diff").iterrows():
        print(f"  {r['name']:<24s}  EPM {r['epm']:+.2f}  →  HIM {r['total_impact']:+.2f}  (Δ=+{r['him_vs_epm_diff']:.2f})")

    print(f"\n━━━━━ Biggest HIM-UNDER-ranks EPM (EPM says star, HIM is skeptical) ━━━━━")
    for _, r in tbl.nsmallest(5, "him_vs_epm_diff").iterrows():
        print(f"  {r['name']:<24s}  EPM {r['epm']:+.2f}  →  HIM {r['total_impact']:+.2f}  (Δ={r['him_vs_epm_diff']:+.2f})")

    print(f"\n[validate] done.")


if __name__ == "__main__":
    main()
