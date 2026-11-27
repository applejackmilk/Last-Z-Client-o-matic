import argparse

import frida
import json
import os
import sys
import time
from pathlib import Path
import logging

from . import (
    GROUP_SERVERS, MAX_ALLIANCES_TO_CAPTURE, GAME_PROCESS, RAW_DIR,
    get_state_dir, OUTPUT_JSON_ENCODING
    )
from . import file_utilities, config
from .fetch_all_bracket_alliances import get_state_alliances_json_filepath

DUMP_FILE = RAW_DIR / "alliance_members_dump.json"
logger = logging.getLogger(__name__)
OUTPUT_FILENAME = "alliance_members.json"
ACTIVE_STATES = GROUP_SERVERS
QUERY_TIMEOUT_SECONDS = 90

alliance_queue = []
alliance_metadata = {} # aid -> {state, abbr, name, rank, fightpower}

def get_state_alliance_member_data_json_filepath(state_id):
    return get_state_dir(state_id) / OUTPUT_FILENAME

def populate_alliance_data_objects():
    global alliance_queue, alliance_metadata
    alliance_queue = []
    alliance_metadata = {}
    for s in ACTIVE_STATES:
        server_alliances_jsonPath = get_state_alliances_json_filepath(s)
        if not server_alliances_jsonPath.exists():
            logger.warn(f"Warning: {server_alliances_jsonPath} does not exist!")
            continue
        alliances_list = json.load(open(server_alliances_jsonPath, "r", encoding="utf-8"))
        for alliance in alliances_list.values():
            aid = alliance.get("uid")
            if aid:
                alliance_queue.append(aid)
                alliance_metadata[aid] = {
                    "state": s,
                    "abbr": alliance.get("abbr", ""),
                    "name": alliance.get("alliancename", ""),
                    "rank": alliance.get("rank"),
                    "fightpower": alliance.get("fightpower", 0)
                }
    logger.info(f"Loaded {len(alliance_queue)} alliances to fetch across {len(ACTIVE_STATES)} states.")

captured_rosters = {} # aid -> list of members

def on_message(m, d):
    if m['type'] == 'send':
        p = m['payload']
        kind = p.get('kind')
        if kind == 'progress':
            rem = p.get('remaining')
            logger.debug(f"Dispatched queries... {rem} alliances remaining")
        elif kind == 'al_rank_response':
            payload = p.get('payload', {})
            aid = payload.get('allianceId')
            members = payload.get('list', {})
            if aid and isinstance(members, dict):
                member_list = list(members.values())
                captured_rosters[aid] = member_list
                meta = alliance_metadata.get(aid, {})
                s = meta.get("state", "?")
                abbr = meta.get("abbr", "?")
                logger.debug(f"[RECV] State {s} | [{abbr}] -> {len(member_list)} members ({len(captured_rosters)}/{len(alliance_queue)} total)")
        elif kind == 'all_dispatched':
            logger.debug("All alliance roster queries completed.")
        elif kind == 'error':
            logger.error("ERROR:", p.get('error'))
    elif m['type'] == 'error':
        logger.error("FRIDA ERROR:", m.get('description'))

def fetch_state_alliance_member_data(states):
    global ACTIVE_STATES
    if type(states) == list:
        ACTIVE_STATES = states
    else:
        ACTIVE_STATES = [states]

    return fetch_active_alliance_data()

def fetch_active_alliance_data():
    global captured_rosters
    captured_rosters = {}
    populate_alliance_data_objects()
    if not alliance_queue:
        logger.info("No alliances available to query; skipping roster fetch")
        return {}

    js_path = config.FRIDA_SCRIPTS_DIR / "fetch_alliance_ranks.js"
    js = js_path.read_text(encoding="utf-8").replace("__ALLIANCES_QUEUE__", json.dumps(alliance_queue))

    session = frida.attach('Survival.exe')
    script = session.create_script(js)


    script.on('message', on_message)
    script.load()

    start_t = time.time()
    while time.time() - start_t < QUERY_TIMEOUT_SECONDS:
        if len(captured_rosters) >= len(alliance_queue):
            break
        time.sleep(0.5)

    session.detach()

    logger.info(f"ALLIANCE ROSTER FETCH COMPLETE: {len(captured_rosters)} / {len(alliance_queue)} ALLIANCES CAPTURED")
    file_utilities.save_new_json_file(DUMP_FILE, captured_rosters, indent=3, wrapByTimestamp = True, saveMinified=True)

    # Organize by state and save
    rosters_by_state = {}
    for s in ACTIVE_STATES:
        server_alliances_jsonPath = get_state_alliances_json_filepath(s)
        if not server_alliances_jsonPath.exists():
            logger.info(f"No alliance ranking for state {s}; skipping roster output")
            continue
        with open(server_alliances_jsonPath, "r", encoding=OUTPUT_JSON_ENCODING) as f:
            alliances = json.load(f)

        state_rosters = []
        total_state_players = 0
        for al in alliances.values():
            aid = al.get("uid")
            members = captured_rosters.get(aid, [])
            total_state_players += len(members)
            state_rosters.append({
                "allianceId": aid,
                "memberCount": len(members),
                "members": members
            })
            
        jsonFilePath = get_state_dir(s) / OUTPUT_FILENAME
        save_result = file_utilities.save_new_json_file(
            jsonFilePath, state_rosters, indent=3, wrapByTimestamp=False, saveMinified=True
        )
        if save_result is not True:
            raise RuntimeError(f"Could not save alliance rosters for state {s}: {save_result}")
        rosters_by_state[s] = state_rosters

        logger.info(f"State {s}: Saved {len(state_rosters)} rosters with {total_state_players} total players to {jsonFilePath}")

    logger.info("finished gathering alliance member info")
    return rosters_by_state


def main():
    fetch_active_alliance_data()

if __name__ == "__main__":
    if(arg)
    main()