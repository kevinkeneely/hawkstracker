"""Print o_prior/o_impact/d_prior/d_impact for specific players.

IMPORTANT (Dec 30 2026 Night 2 learning): o_impact and d_impact in the DataFrame
returned by fit_split_prior_rapm_multiyear are the FULL beta_hat values
(prior + RAPM_delta), NOT just the RAPM delta. So:
  o_impact = o_prior + (RAPM delta on offense)
  total_impact = o_impact + d_impact  (correct — do NOT add priors back in)
  o_delta = o_impact - o_prior  (useful for diagnosing RAPM over-claim)
"""
import json
import pandas as pd
from pipeline.nba_split_prior_rapm import fit_split_prior_rapm_multiyear

stints = pd.DataFrame(json.loads(open('app/public/stints-2026-27.json').read())['stints'])
pg_rows = json.loads(open('app/public/player_games-2026-27.json').read())['rows']
player_games = pd.DataFrame(pg_rows)
names = {r['player_id']: r.get('player_name') for r in pg_rows}

v = fit_split_prior_rapm_multiyear(
    stints, player_games,
    alpha_off=12000.0, alpha_def=10000.0,  # HIM v3 Night 2
    half_life_days=30.0,  # HIM v3 Night 1
    use_leverage=True,
)

targets = ['Dyson Daniels', 'Victor Wembanyama', 'Matisse Thybulle',
           'Jaren Jackson Jr.', 'Herbert Jones', 'Bam Adebayo',
           'OG Anunoby', 'Alex Caruso',
           'Neemias Queta', 'Paul Reed', 'Walker Kessler', 'Nikola Jokić',
           'Day\'Ron Sharpe', 'Donovan Clingan', 'Isaiah Hartenstein']
print(f"{'Player':25s} {'o_prior':>8s} {'o_imp':>8s} {'o_delt':>8s} | "
      f"{'d_prior':>8s} {'d_imp':>8s} {'d_delt':>8s} | {'TOTAL':>8s} | {'MP':>6s}")
print('-' * 115)
mp_tot = player_games.groupby('player_id')['mp'].sum()
for name in targets:
    pids = [pid for pid, n in names.items() if n == name]
    if not pids:
        print(f'{name:25s} NOT FOUND')
        continue
    pid = pids[0]
    row = v[v['player_id'] == pid]
    if row.empty:
        print(f'{name:25s} NO ROW (filtered)')
        continue
    r = row.iloc[0]
    o_delta = r['o_impact'] - r['o_prior']
    d_delta = r['d_impact'] - r['d_prior']
    mp = int(mp_tot.get(pid, 0))
    print(f"{name:25s} {r['o_prior']:>+8.2f} {r['o_impact']:>+8.2f} {o_delta:>+8.2f} | "
          f"{r['d_prior']:>+8.2f} {r['d_impact']:>+8.2f} {d_delta:>+8.2f} | "
          f"{r['total_impact']:>+8.2f} | {mp:>6d}")
