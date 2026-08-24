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
    return r.json() if r.status_code == 200 else None

@st.cache_data(ttl=300)
def get_user_picks(team_id, target_gw):
    headers = {"User-Agent": "Mozilla/5.0"}
    for gw in range(target_gw, 0, -1):
        url = f"https://fantasy.premierleague.com/api/entry/{team_id}/event/{gw}/picks/"
        r = requests.get(url, headers=headers)
        if r.status_code == 200:
            return r.json(), gw
    return None, 0

@st.cache_data(ttl=300)
def get_league_standings(league_id):
    url = f"https://fantasy.premierleague.com/api/leagues-classic/{league_id}/standings/"
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(url, headers=headers)
    return r.json() if r.status_code == 200 else None

bootstrap = get_bootstrap_data()
if not bootstrap:
    st.error("Unable to load FPL data. Please refresh shortly.")
    st.stop()

# Maps & Gameweek Tracking
events = bootstrap['events']
current_gw = next((e['id'] for e in events if e['is_current']), 1)
next_gw = next((e['id'] for e in events if e['is_next']), current_gw + 1)

elements = {p['id']: p for p in bootstrap['elements']}
teams = {t['id']: t['short_name'] for t in bootstrap['teams']}
element_types = {et['id']: et['singular_name_short'] for et in bootstrap['element_types']}

# Helper function to build structured squad DataFrame
def build_squad_df(picks):
    squad = []
    for pick in picks:
        p = elements[pick['element']]
        pos = element_types[p['element_type']]
        team = teams[p['team']]
        form = float(p.get('form', 0.0))
        ppg = float(p.get('points_per_game', 0.0))
        chance = p.get('chance_of_playing_next_round')
        avail = 1.0 if chance is None else (chance / 100.0)
        xp = round(((form * 0.6) + (ppg * 0.4)) * avail, 2)
        
        # Hold / Sell Diagnostic Engine Logic
        if p['status'] != 'a' or avail < 0.75:
            verdict = "🔴 PRIORITY SELL (Flagged)"
        elif form < 2.5 and ppg < 3.0:
            verdict = "🔴 PRIORITY SELL (Cold Form)"
        elif form >= 5.0 or (form >= 3.8 and ppg >= 4.5):
            verdict = "🟢 STRONG HOLD"
        else:
            verdict = "🟡 MONITOR (1 GW Leash)"

        squad.append({
            'ID': p['id'],
            'Name': p['web_name'],
            'Team': team,
            'Pos': pos,
            'Cost (£m)': p['now_cost'] / 10.0,
            'Form': form,
            'PPG': ppg,
            'xP': xp,
            'Verdict': verdict,
            'Status': p['status'],
            'Pos_Order': p['element_type']
        })
    return pd.DataFrame(squad)

# --- SIDEBAR CONTROLS ---
st.title("⚽ FPL Assistant Manager")
st.caption(f"Gameweek {current_gw} Active | Planning for GW {next_gw}")

st.sidebar.header("Manager Settings")
my_team_id = st.sidebar.number_input("Your Team ID", min_value=1, value=3240706, step=1)
league_id = st.sidebar.number_input("Mini-League ID (Optional)", min_value=0, value=0, step=1)
st.sidebar.caption("Find League ID in the URL on the FPL website under 'Leagues & Cups'")

# --- FETCH USER DATA ---
user_data, loaded_gw = get_user_picks(my_team_id, current_gw)
if not user_data:
    st.info(f"Squad data for Team ID {my_team_id} is unavailable until Gameweek 1 locks.")
    st.stop()

df_squad = build_squad_df(user_data['picks'])
bank = user_data.get('entry_history', {}).get('bank', 0) / 10.0

# --- TABS INTERFACE ---
tab1, tab2, tab3 = st.tabs(["📋 Lineup & Optimiser", "🩺 Hold / Sell Diagnostics", "🕵️ Mini-League Rival Spy"])

with tab1:
    st.subheader("Starting XI & Bench Priorities")
    gks = df_squad[df_squad['Pos'] == 'GKP'].sort_values(by='xP', ascending=False)
    outfield = df_squad[df_squad['Pos'] != 'GKP'].sort_values(by='xP', ascending=False)

    start_gk = gks.iloc[0:1]
    bench_gk = gks.iloc[1:2]

    base_defs = outfield[outfield['Pos'] == 'DEF'].iloc[:3]
    base_mids = outfield[outfield['Pos'] == 'MID'].iloc[:2]
    base_fwds = outfield[outfield['Pos'] == 'FWD'].iloc[:1]

    locked = pd.concat([base_defs, base_mids, base_fwds])
    pool = outfield[~outfield['ID'].isin(locked['ID'])].sort_values(by='xP', ascending=False)

    start_outfield = pd.concat([locked, pool.iloc[:4]]).sort_values(by=['Pos_Order', 'xP'], ascending=[True, False])
    bench_outfield = pool.iloc[4:].sort_values(by='xP', ascending=False)

    start_11 = pd.concat([start_gk, start_outfield])
    bench = pd.concat([bench_gk, bench_outfield])

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Optimal Starting 11**")
        st.dataframe(start_11[['Name', 'Team', 'Pos', 'Cost (£m)', 'Form', 'xP']], hide_index=True, use_container_width=True)
    with col2:
        st.markdown("**Bench Priority**")
        st.dataframe(bench[['Name', 'Team', 'Pos', 'Cost (£m)', 'Form', 'xP']], hide_index=True, use_container_width=True)

    st.divider()
    st.subheader("👑 Captain Matrix")
    cap = start_11.sort_values(by='xP', ascending=False).reset_index(drop=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Captain", f"{cap.iloc[0]['Name']} ({cap.iloc[0]['Team']})", f"{cap.iloc[0]['xP']} xP")
    c2.metric("Vice-Captain", f"{cap.iloc[1]['Name']} ({cap.iloc[1]['Team']})", f"{cap.iloc[1]['xP']} xP")
    c3.metric("Bank Balance", f"£{bank:.1f}m")

with tab2:
    st.subheader("🩺 Squad Health & Hold/Sell Diagnostics")
    st.dataframe(
        df_squad[['Name', 'Team', 'Pos', 'Cost (£m)', 'Form', 'PPG', 'xP', 'Verdict']],
        hide_index=True,
        use_container_width=True
    )
    
    st.divider()
    st.subheader("🔄 Direct Replacement Targets")
    weakest = df_squad.sort_values(by='xP').iloc[0]
    transfer_budget = weakest['Cost (£m)'] + bank

    transfers = []
    for p in bootstrap['elements']:
        if p['id'] not in df_squad['ID'].values and element_types[p['element_type']] == weakest['Pos']:
            cost = p['now_cost'] / 10.0
            if cost <= transfer_budget and p['status'] == 'a':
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
        df_trans = pd.DataFrame(transfers).sort_values(by='xP Gain', ascending=False).head(4)
        st.write(f"Top budget upgrades for **{weakest['Name']}** ({weakest['Pos']} - £{weakest['Cost (£m)']}m):")
        st.dataframe(df_trans, hide_index=True, use_container_width=True)
    else:
        st.info("No immediate statistical upgrades available within current bank budget.")

with tab3:
    st.subheader("🕵️ Mini-League Rival Spy & Catch-Up Tactics")
    if league_id == 0:
        st.info("Enter your Mini-League ID in the sidebar to activate Rival Spy and Catch-Up analysis.")
    else:
        league_data = get_league_standings(league_id)
        if not league_data or 'standings' not in league_data:
            st.warning("Could not fetch league standings. Verify the Mini-League ID is correct.")
        else:
            standings = league_data['standings']['results']
            st.write(f"**League: {league_data['league']['name']}**")
            
            # Identify Leader vs User
            leader = standings[0]
            leader_id = leader['entry']
            
            my_entry = next((s for s in standings if s['entry'] == my_team_id), None)
            my_rank = my_entry['rank'] if my_entry else "N/A"
            my_points = my_entry['total'] if my_entry else 0
            gap = leader['total'] - my_points

            r1, r2, r3 = st.columns(3)
            r1.metric("Your Mini-League Rank", f"#{my_rank}")
            r2.metric("League Leader", f"{leader['player_name']} ({leader['entry_name']})")
            r3.metric("Points to Bridge to 1st", f"{gap} pts")

            # Compare Squads
            leader_picks_data, _ = get_user_picks(leader_id, current_gw)
            if leader_picks_data:
                df_leader = build_squad_df(leader_picks_data['picks'])
                
                my_ids = set(df_squad['ID'])
                leader_ids = set(df_leader['ID'])
                
                shared_ids = my_ids.intersection(leader_ids)
                differential_ids = my_ids.difference(leader_ids)
                leader_differentials = leader_ids.difference(my_ids)

                overlap_pct = round((len(shared_ids) / 15.0) * 100, 1)

                st.divider()
                st.markdown(f"### Squad Similarity: **{overlap_pct}% Overlap** ({len(shared_ids)}/15 shared players)")
                
                c_lead1, c_lead2 = st.columns(2)
                with c_lead1:
                    st.markdown("**Your Active Differentials vs 1st Place**")
                    st.dataframe(df_squad[df_squad['ID'].isin(differential_ids)][['Name', 'Team', 'Pos', 'xP', 'Form']], hide_index=True, use_container_width=True)

                with c_lead2:
                    st.markdown("**1st Place's Differentials vs You**")
                    st.dataframe(df_leader[df_leader['ID'].isin(leader_differentials)][['Name', 'Team', 'Pos', 'xP', 'Form']], hide_index=True, use_container_width=True)

                # Catch-up transfer strategy
                if gap > 0:
                    st.divider()
                    st.markdown("### 🎯 Recommended Catch-Up Differentials")
                    st.caption("High expected points players who are NOT owned by the leader to help you gain ground:")
                    
                    diff_targets = []
                    for p in bootstrap['elements']:
                        if p['id'] not in leader_ids and p['id'] not in my_ids and p['status'] == 'a':
                            f = float(p.get('form', 0.0))
                            ppg = float(p.get('points_per_game', 0.0))
                            xp = round((f * 0.6) + (ppg * 0.4), 2)
                            if xp >= 4.5:
                                diff_targets.append({
                                    'Player': p['web_name'],
                                    'Team': teams[p['team']],
                                    'Pos': element_types[p['element_type']],
                                    'Cost (£m)': p['now_cost'] / 10.0,
                                    'Form': f,
                                    'xP': xp,
                                    'Overall Selected %': f"{p['selected_by_percent']}%"
                                })
                    
                    if diff_targets:
                        df_dt = pd.DataFrame(diff_targets).sort_values(by='xP', ascending=False).head(5)
                        st.dataframe(df_dt, hide_index=True, use_container_width=True)
