import frida
import json
import os
import sys
import time
import logging
from . import config
from . import file_utilities
from pathlib import Path

DUMP_FILE = config.RAW_DIR / "alliances dump.json"
OUTPUT_FILENAME = "alliances.json"
logger = logging.getLogger(__name__)
ACTIVE_STATES = config.GROUP_SERVERS

if __name__ == "__main__":
    if len(sys.argv) > 1:
        MAX_ALLIANCES_TO_CAPTURE = int(sys.argv[1])

captured_by_state = {}

def on_message(m, d):
    if m['type'] == 'send':
        p = m['payload']
        kind = p.get('kind')
        if kind == 'state_queried':
            logger.debug(f"[QUERY] State {p.get('state')} dispatched ({p.get('remaining')} remaining)...")
        elif kind == 'state_alliances_response':
            payload = p.get('payload', {})
            ranking = payload.get('allianceRanking') or payload.get('serverRanking') or payload.get('list') or {}
            if isinstance(ranking, dict) and ranking:
                # determine state from first item
                first = next(iter(ranking.values()))
                s_id = first.get('serverId')
                if s_id:
                    captured_by_state[s_id] = ranking
                    logger.debug(f"[RECV] >>> State {s_id}: Successfully captured {len(ranking)} ranked alliances! <<<")
        elif kind == 'all_states_queried':
            logger.debug("[DONE] All state queries sent and settled.")
        elif kind == 'error':
            logger.error(f"[ERROR] {p.get('error')}")
    elif m['type'] == 'error':
        logger.error(f"[FRIDA ERROR] {m.get('description')}")

def get_state_alliances_json_filepath(state_id):
    return config.get_state_dir(state_id) / OUTPUT_FILENAME

def fetch_state_alliances(states):
    global ACTIVE_STATES
    if type(states) == list:
        ACTIVE_STATES = states
    else:
        ACTIVE_STATES = [states]

    results = fetch_active_state_data()
    if len(ACTIVE_STATES) == 1:
        state_id = ACTIVE_STATES[0]
        return next((ranking for key, ranking in results.items() if str(key) == str(state_id)), {})
    return results

def fetch_active_state_data():
    global captured_by_state
    captured_by_state = {}
    if not ACTIVE_STATES:
        return {}

    js_path = config.FRIDA_SCRIPTS_DIR / "fetch_all_bracket_alliances.js"
    js = js_path.read_text(encoding="utf-8").replace("__ACTIVE_STATES__", json.dumps(ACTIVE_STATES))

    session = frida.attach(config.GAME_PROCESS)
    script = session.create_script(js)
    script.on('message', on_message)
    script.load()

    start_t = time.time()
    while time.time() - start_t < 25:
        if len(captured_by_state) >= len(ACTIVE_STATES):
            break
        time.sleep(0.5)

    session.detach()

    logger.info(f"Captured {len(captured_by_state)} / {len(ACTIVE_STATES)} States")
    file_utilities.save_json_file(DUMP_FILE.with_stem(", ".join(map(str,ACTIVE_STATES))), captured_by_state
        , indent=3, wrapByTimestamp = False, saveMinified=True
                    )

    saved_rankings = extract_state_rankings(ACTIVE_STATES, captured_by_state)

    logger.info("Finished gathering alliances info for server group")
    return saved_rankings

def extract_state_rankings(states_list, captured_data):
    saved_rankings = {}
    for state_id in sorted(states_list):
        ranking = next(
            (value for key, value in captured_data.items() if str(key) == str(state_id)),
            {},
        )
        if not ranking:
            logger.info(f"No alliance ranking captured for state {state_id}; leaving existing data unchanged")
            continue

        json_file_path = config.get_state_dir(state_id) / OUTPUT_FILENAME
        save_result = file_utilities.save_new_json_file(
            json_file_path, ranking, indent=3, wrapByTimestamp=False, saveMinified=True
        )
        if save_result is not True:
            raise RuntimeError(f"Could not save alliance ranking for state {state_id}: {save_result}")
        saved_rankings[state_id] = ranking
        logger.info(f"State {state_id} alliances saved to '{json_file_path}'")
    return saved_rankings

def fetch_server_group_alliances():
    global ACTIVE_STATES
    ACTIVE_STATES = config.GROUP_SERVERS
    return fetch_active_state_data()

def main():
    fetch_active_state_data()

if __name__ == "__main__":
    main()