import random
import time

from src import config
from src import (
    fetch_all_bracket_alliances as fetch_server_alliance_data,
    fetch_alliance_members as alliance_member_data,
    user_profile_data as user_data,
)
from src import map_intel

config.ensure_dirs()

def fetch_profiles_for_states(states):
    for state_id in states:
        alliances = fetch_server_alliance_data.fetch_state_alliances(state_id)
        if not alliances:
            print(f"State {state_id}: no alliance ranking captured; skipping roster and profile fetches")
            continue

        rosters_by_state = alliance_member_data.fetch_state_alliance_member_data(state_id)
        state_rosters = rosters_by_state.get(state_id, []) if rosters_by_state else []
        if not state_rosters:
            print(f"State {state_id}: no alliance rosters captured; skipping profile fetch")
            continue

        uids = user_data.get_top_alliance_member_uids(state_id, top_n=10)
        if not uids:
            print(f"State {state_id}: no top-alliance member UIDs captured; skipping profile fetch")
            continue

        user_data.fetch_top_alliance_profiles(
            state_id, config.DATA_DIR / f"state_{state_id}_top10_profiles.csv", top_n=10
        )
        time.sleep(1 + random.random())


from src import fetch_vs_rankings

#map_intel.main()

fetch_profiles_for_states(list(range(689,705)))