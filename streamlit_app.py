import streamlit as st
import pandas as pd
import requests

st.set_page_config(page_title="FPL Assistant Manager", layout="wide", page_icon="⚽")

# --- API HELPERS ---
@st.cache_data(ttl=1800)
def get_bootstrap_data():
    url = "https://fantasy.premierleague.com/api/bootstrap-static/"
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(url, headers=headers)
    if r.status_code == 200:
        return r.json()
    return None

@st.cache_data(ttl=300)
def get_user_picks(team_id, target_gw):
    # Try current/specified GW first, cascade down if GW1 hasn't locked
    for gw in range(target_gw, 0, -1):
        url = f"https://fantasy.premierleague.com/api/entry/{team_id}/event/{gw}/picks/"
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(url, headers=headers)
        if r.status_code == 200:
            return r.json(), gw
    return None, 0

bootstrap = get_bootstrap_data()

if not bootstrap:
    st.error("Unable to load FPL data. Please refresh or try again later.")
    st.stop()

# Determine Gameweeks
events = bootstrap['events']
current_gw = next((e['id'] for e in events if e['is_current']), 1)
next_gw = next((e['id'] for e in events if e['is_next']), current_gw + 1)

elements = {p['id']: p for p in bootstrap['elements']}
teams = {t['id']: t['short_name'] for t in bootstrap['teams']}
element_types = {et['id']: et['singular_name_short'] for et in bootstrap['element_types']}

# --- SIDEBAR & SQUAD FETCH ---
st.title("⚽ FPL Assistant Manager")
st.caption(f"Current GW: {current_gw} | Next GW: {next_gw}")

team_id = st.sidebar.number_input("FPL Team ID", min_value=1, value=3240706, step=1)
analyze_btn = st.sidebar.button("Refresh Data", type="primary")

user_data, loaded_gw = get_user_picks(team_id, current_gw)

if not user_data:
    st.info(f"Squad picks for Team ID {team_id} are not publicly available yet. Squads unlock on the official FPL API after the Gameweek 1 deadline locks.")
    st.stop()

picks = user_data['picks']
entry_history = user_data.get('entry_history', {})
bank = entry_history.get('bank', 0) / 10.0

# Build Squad Data
squad = []
for pick in picks:
    p = elements[pick['element']]
    pos = element_types[p['element_type']]
    team = teams[p['team']]
    form = float(p.get('form', 0.0))
    ppg = float(p.get('points_per_game', 0.0))
    chance = p.get('chance_of_playing_next_round')
    avail = 1.0 if chance is None else (chance / 100.0)
    
    # Expected points model: Form (60%) + PPG (40%) * Availability
    xp = round(((form * 0.6) + (ppg * 0.4)) * avail, 2)

    squad.append({
        'ID': p['id'],
        'Name': p['web_name'],
        'Team': team,
        'Pos': pos,
        'Cost (£m)': p['now_cost'] / 10.0,
        'Form': form,
        'PPG': ppg,
        'xP': xp,
        'Status': p['status'],
        'News': p['news'],
        'Pos_Order': p['element_type']
    })

df_squad = pd.DataFrame(squad)

# --- 1. STARTING XI & BENCH ---
st.subheader("📋 Lineup & Formation Optimiser")

gks = df_squad[df_squad['Pos'] == 'GKP'].sort_values(by='xP', ascending=False)
outfield = df_squad[df_squad['Pos'] != 'GKP'].sort_values(by='xP', ascending=False)

start_gk = gks.iloc[0:1]
bench_gk = gks.iloc[1:2]

# Enforce minimums: 3 DEF, 2 MID, 1 FWD
base_defs = outfield[outfield['Pos'] == 'DEF'].iloc[:3]
base_mids = outfield[outfield['Pos'] == 'MID'].iloc[:2]
base_fwds = outfield[outfield['Pos'] == 'FWD'].iloc[:1]

locked_core = pd.concat([base_defs, base_mids, base_fwds])
pool = outfield[~outfield['ID'].isin(locked_core['ID'])].sort_values(by='xP', ascending=False)

start_outfield = pd.concat([locked_core, pool.iloc[:4]]).sort_values(by=['Pos_Order', 'xP'], ascending=[True, False])
bench_outfield = pool.iloc[4:].sort_values(by='xP', ascending=False)

start_11 = pd.concat([start_gk, start_outfield])
bench = pd.concat([bench_gk, bench_outfield])

c1, c2 = st.columns(2)
with c1:
    st.markdown("**Recommended Starting 11**")
    st.dataframe(start_11[['Name', 'Team', 'Pos', 'Cost (£m)', 'Form', 'xP']], hide_index=True, use_container_width=True)

with c2:
    st.markdown("**Bench Priority Order**")
    st.dataframe(bench[['Name', 'Team', 'Pos', 'Cost (£m)', 'Form', 'xP']], hide_index=True, use_container_width=True)

# --- 2. CAPTAIN & VICE-CAPTAIN ---
st.subheader("👑 Captain Matrix")
cap_rank = start_11.sort_values(by='xP', ascending=False).reset_index(drop=True)
col_a, col_b, col_c = st.columns(3)
col_a.metric("Captain", f"{cap_rank.iloc[0]['Name']} ({cap_rank.iloc[0]['Team']})", f"{cap_rank.iloc[0]['xP']} xP")
col_b.metric("Vice-Captain", f"{cap_rank.iloc[1]['Name']} ({cap_rank.iloc[1]['Team']})", f"{cap_rank.iloc[1]['xP']} xP")
col_c.metric("In the Bank", f"£{bank:.1f}m")

# --- 3. TRANSFER PLANNER ---
st.subheader("🔄 Transfer Recommendations")
weakest = start_11.sort_values(by='xP').iloc[0]
budget = weakest['Cost (£m)'] + bank

transfers = []
for p in bootstrap['elements']:
    if p['id'] not in df_squad['ID'].values and element_types[p['element_type']] == weakest['Pos']:
        cost = p['now_cost'] / 10.0
        if cost <= budget and p['status'] == 'a':
            f = float(p.get('form', 0.0))
            ppg = float(p.get('points_per_game', 0.0))
            cand_xp = round((f * 0.6) + (ppg * 0.4), 2)
            if cand_xp > weakest['xP']:
                transfers.append({
                    'Player': p['web_name'],
                    'Team': teams[p['team']],
                    'Cost (£m)': cost,
                    'Form': f,
                    'xP': cand_xp,
                    'xP Gain': round(cand_xp - weakest['xP'], 2)
                })

if transfers:
    df_transfers = pd.DataFrame(transfers).sort_values(by='xP Gain', ascending=False).head(3)
    st.write(f"Replace **{weakest['Name']}** ({weakest['Pos']} - £{weakest['Cost (£m)']}m, {weakest['xP']} xP) with budget £{budget:.1f}m:")
    st.dataframe(df_transfers, hide_index=True, use_container_width=True)
else:
    st.info(f"No direct upgrades found within budget (£{budget:.1f}m) for {weakest['Name']}.")

# --- 4. CHIP ADVISOR ---
st.subheader("💡 Chip Radar")
flagged = df_squad[df_squad['Status'] != 'a']
if len(flagged) >= 3:
    st.warning(f"🚨 {len(flagged)} players flagged with injuries/suspensions. Consider using **Wildcard** or **Free Hit**.")
else:
    st.success("✅ Team is stable. Hold chips for Double Gameweeks.")
