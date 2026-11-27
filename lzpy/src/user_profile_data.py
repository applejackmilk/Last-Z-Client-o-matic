import argparse
import csv
import json
import os
import re
import sys
import time
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path
from . import (
    GROUP_SERVERS, MAX_ALLIANCES_TO_CAPTURE, GAME_PROCESS, RAW_DIR,
    get_state_dir, OUTPUT_JSON_ENCODING
    )
from . import file_utilities
import frida

DUMP_FILE = RAW_DIR / "alliances dump.json"
OUTPUT_FILENAME = "alliances.json"
logger = logging.getLogger(__name__)

# Fixed column order for CSV output. Headers are NOT verified when appending,
# so every write must use this same order.
CSV_COLUMNS = [
    'serverId', 'uid', 'name', 'vipLevel', 'allianceId', 'createTime', '_time', 'rank',
    'armyKill', 'heroPower', 'armyPower', 'sciencePower', 'tankPower',
    'migratePower', 'buildingPower', 'playerMaxPower', 'power', 'exploitRank',
]


# --------------------------------------------------------------------------
# Input parsing
# --------------------------------------------------------------------------

def _to_uid(value):
    """Validate that value is (or can be converted to) a whole number and
    return it as a string, which is what fetch_profiles expects."""
    if isinstance(value, bool):
        raise ValueError(f"Not a number: {value!r}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        raise ValueError(f"Not a whole number: {value!r}")
    if isinstance(value, str):
        text = value.strip()
        try:
            return str(int(text))
        except ValueError:
            pass
        try:
            d = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"Cannot convert to a number: {value!r}") from None
        if d.is_finite() and d == d.to_integral_value():
            return str(int(d))
        raise ValueError(f"Not a whole number: {value!r}")
    raise ValueError(f"Cannot convert to a number: {value!r}")


def load_uids(input_path):
    """Read a comma/newline delimited list or a JSON array of numbers
    (or numeric strings). Returns a de-duplicated list of UID strings."""
    text = Path(input_path).read_text(encoding='utf-8-sig').strip()
    if not text:
        raise ValueError(f"Input file is empty: {input_path}")

    if text.startswith('['):
        raw = json.loads(text)
    else:
        raw = [token for token in re.split(r'[,\s\n]+', text) if token]

    uids = [_to_uid(item) for item in raw]
    return list(dict.fromkeys(uids))  # drop duplicates, keep order


# --------------------------------------------------------------------------
# Output writing (append to existing files)
# --------------------------------------------------------------------------

def _csv_cell(value):
    if value is None:
        return ''
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def append_csv(output_path, profiles):
    """Append one row per profile. A header row is written only when the file
    is new or empty; existing headers are never checked."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not output_path.exists() or output_path.stat().st_size == 0

    # utf-8-sig on a new file so Excel reads non-ASCII names correctly;
    # plain utf-8 when appending so no BOM lands mid-file.
    encoding = 'utf-8-sig' if is_new else 'utf-8'
    with open(output_path, 'a', newline='', encoding=encoding) as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS,
                                extrasaction='ignore', restval='')
        if is_new:
            writer.writeheader()
        for uid, profile in profiles.items():
            row = {**profile, 'uid': uid}
            writer.writerow({k: _csv_cell(v) for k, v in row.items()})


def append_json(output_path, profiles):
    """Merge profiles into the JSON file. Dict files (keyed by uid) are
    updated; list files get the profiles appended."""
    output_path = Path(output_path)
    existing = {}
    if output_path.exists() and output_path.stat().st_size > 0:
        # Deliberately raises on invalid JSON rather than overwriting the file
        with open(output_path, 'r', encoding='utf-8-sig') as f:
            existing = json.load(f)

    if isinstance(existing, dict):
        existing.update(profiles)
    elif isinstance(existing, list):
        existing.extend({**p, 'uid': uid} for uid, p in profiles.items())
    else:
        raise ValueError(f"{output_path} must contain a JSON object or array.")

    tmp_path = output_path.with_name(output_path.name + '.tmp')
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False)
    os.replace(tmp_path, output_path)


# --------------------------------------------------------------------------
# Frida fetch (unchanged)
# --------------------------------------------------------------------------

def fetch_profiles(uids_to_query):
    if not uids_to_query:
        print(f"{len(uids_to_query)} profiles requested for load!")
        return {}

    js_code = f"""
    const mod = Process.getModuleByName('xlua.dll');
    const nf = (name, ret, args) => new NativeFunction(mod.getExportByName(name), ret, args);
    const top = nf('lua_gettop', 'int', ['pointer']);
    const settop = nf('lua_settop', 'void', ['pointer', 'int']);
    const loadstring = nf('luaL_loadstring', 'int', ['pointer', 'pointer']);
    const pcall = nf('lua_pcall', 'int', ['pointer', 'int', 'int', 'int']);
    const str = nf('lua_tolstring', 'pointer', ['pointer', 'int', 'pointer']);
    const rawi = nf('lua_rawgeti', 'int', ['pointer', 'int', 'int64']);
    const raw = nf('lua_rawget', 'int', ['pointer', 'int']);
    const next = nf('lua_next', 'int', ['pointer', 'int']);
    const nil = nf('lua_pushnil', 'void', ['pointer']);
    const push = nf('lua_pushstring', 'pointer', ['pointer', 'pointer']);
    const typ = nf('lua_type', 'int', ['pointer', 'int']);
    const num = nf('lua_tonumberx', 'double', ['pointer', 'int', 'pointer']);
    const ptrfn = nf('lua_topointer', 'pointer', ['pointer', 'int']);
    const check = nf('lua_checkstack', 'int', ['pointer', 'int']);
    const length = Memory.alloc(8);
    const registry = nf('xlua_get_registry_index', 'int', [])();

    const stringCache = new Map();
    function allocStr(s) {{
        if (!stringCache.has(s)) stringCache.set(s, Memory.allocUtf8String(s));
        return stringCache.get(s);
    }}

    function field(L, index, key) {{
        push(L, allocStr(key));
        return raw(L, index);
    }}

    function getString(L, index, maxLen = 256) {{
        if (typ(L, index) !== 4) return null;
        const p = str(L, index, length);
        const sz = Number(length.readU64());
        if (sz === 0) return '';
        if (sz > maxLen) return null;
        return p.readUtf8String(sz);
    }}

    function getNumber(L, index) {{
        return typ(L, index) === 3 ? num(L, index, ptr(0)) : null;
    }}

    function dumpLuaTable(L, index, depth = 0, maxDepth = 2) {{
        if (depth > maxDepth) return '<truncated>';
        const saved = top(L);
        const obj = {{}};
        nil(L);
        let count = 0;
        while (next(L, index) && count++ < 80) {{
            let key = null;
            const kt = typ(L, -2);
            if (kt === 4) key = getString(L, -2, 80);
            else if (kt === 3) key = String(getNumber(L, -2));
            else key = 'k_' + kt;
            
            let val = null;
            const vt = typ(L, -1);
            if (vt === 1) val = true;
            else if (vt === 3) val = getNumber(L, -1);
            else if (vt === 4) val = getString(L, -1, 512);
            else if (vt === 5) val = dumpLuaTable(L, top(L), depth + 1, maxDepth);
            else val = '<type ' + vt + '>';
            
            if (key !== null) obj[key] = val;
            settop(L, top(L) - 1);
        }}
        settop(L, saved);
        return obj;
    }}

    let handler = null;
    const queue = {json.dumps(uids_to_query)};
    let lastQueryTime = 0;
    const QUERY_INTERVAL_MS = Math.floor(Math.random() * 100);;
    let busy = false;
    let drainedSent = false;

    Interceptor.attach(mod.getExportByName('lua_pcallk'), {{
        onEnter(args) {{
            if (busy) return;
            const L = args[0];
            const nargs = args[1].toInt32();
            const saved = top(L);
            busy = true;

            try {{
                if (nargs === 2) {{
                    if (handler === null) {{
                        if (rawi(L, registry, 2) === 5) {{
                            const g = top(L);
                            if (field(L, g, 'GameMain') === 5 && field(L, top(L), 'Protocal') === 6) {{
                                handler = ptrfn(L, -1).toString();
                            }}
                            settop(L, g);
                        }}
                    }}
                    if (ptrfn(L, saved - nargs).toString() === handler) {{
                        const cmd = getString(L, saved - 1, 80);
                        if (cmd === 'get.new.user.info' || cmd === 'migrate.user.info') {{
                            const payload = dumpLuaTable(L, saved, 0, 2);
                            send({{kind: 'user_info', payload: payload}});
                        }}
                    }}
                }}

                const now = Date.now();
                if (queue.length > 0 && (now - lastQueryTime) >= QUERY_INTERVAL_MS) {{
                    const targetUid = queue.shift();
                    lastQueryTime = now;
                    const lua = 'return DataCenter.PlayerInfoDataManager:GetPlayerInfoFromServer(\"' + targetUid + '\")';
                    if (loadstring(L, allocStr(lua)) === 0) {{
                        pcall(L, 0, 0, 0);
                        if (queue.length % 50 === 0 || queue.length === 0) {{
                            send({{kind: 'progress', remaining: queue.length}});
                        }}
                    }}
                }}

                if (queue.length === 0 && (now - lastQueryTime) > 3000 && !drainedSent) {{
                    drainedSent = true;
                    send({{kind: 'drained'}});
                }}
            }} catch (e) {{
                send({{kind: 'error', error: String(e)}});
            }} finally {{
                settop(L, saved);
                busy = false;
            }}
        }}
    }});

    send({{kind: 'ready', count: queue.length}});
    """

    session = frida.attach('Survival.exe')
    script = session.create_script(js_code)

    captured = {}
    drained = False

    def on_message(m, d):
        nonlocal drained
        if m['type'] == 'send':
            p = m['payload']
            kind = p.get('kind')
            if kind == 'user_info':
                pld = p.get('payload', {})
                uid = str(pld.get('uid'))
                if uid and uid != 'None':
                    captured[uid] = pld
            elif kind == 'progress':
                rem = p.get('remaining')
                print(f"progress: {len(uids_to_query) - rem}/{len(uids_to_query)} sent | {len(captured)} responses received", flush=True)
            elif kind == 'drained':
                drained = True
        elif m['type'] == 'error':
            print(f"Frida error: {m.get('description')}", flush=True)

    script.on('message', on_message)
    script.load()

    # Wait for completion
    timeout = time.time() + (len(uids_to_query) * 0.12) + 10
    while not drained and len(captured) < len(uids_to_query) and time.time() < timeout:
        time.sleep(0.5)

    session.detach()
    print(f"Finished fetching. Captured {len(captured)}/{len(uids_to_query)} profiles.")
    return captured


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def _unwrap_data(data):
    if isinstance(data, dict) and 'data' in data:
        return data['data']
    return data


def _ranked_alliances(state_id, top_n):
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n <= 0:
        raise ValueError("top_n must be a positive integer.")

    alliance_path = get_state_dir(state_id) / OUTPUT_FILENAME
    with open(alliance_path, 'r', encoding=OUTPUT_JSON_ENCODING) as f:
        alliances_data = _unwrap_data(json.load(f))

    if isinstance(alliances_data, dict):
        alliances = list(alliances_data.values())
    elif isinstance(alliances_data, list):
        alliances = alliances_data
    else:
        raise ValueError(f"Unexpected alliance data in {alliance_path}.")

    alliances = [
        (index, item) for index, item in enumerate(alliances)
        if isinstance(item, dict)
    ]

    def rank_key(indexed_alliance):
        index, item = indexed_alliance
        try:
            value = Decimal(str(item.get('rank')))
            if value.is_finite():
                return (0, value, index)
        except (InvalidOperation, TypeError, ValueError):
            pass
        return (1, Decimal(index), index)

    alliances.sort(key=rank_key)
    selected = [item for _, item in alliances[:top_n]]
    if not selected:
        raise ValueError(f"No ranked alliances found for state {state_id} in {alliance_path}.")
    return selected


def _uids_in_top_alliance_rosters(state_id, alliances):
    roster_path = get_state_dir(state_id) / 'alliance_members.json'
    with open(roster_path, 'r', encoding=OUTPUT_JSON_ENCODING) as f:
        roster_data = _unwrap_data(json.load(f))

    if isinstance(roster_data, dict):
        rosters = list(roster_data.values())
    elif isinstance(roster_data, list):
        rosters = roster_data
    else:
        raise ValueError(f"Unexpected alliance roster data in {roster_path}.")

    rosters_by_alliance = {
        str(roster.get('allianceId')): roster
        for roster in rosters
        if isinstance(roster, dict) and roster.get('allianceId') is not None
    }
    selected_ids = []
    for alliance in alliances:
        alliance_id = alliance.get('uid') or alliance.get('allianceId')
        if alliance_id is None:
            raise ValueError(f"A ranked alliance in state {state_id} has no alliance ID.")
        selected_ids.append(str(alliance_id))

    missing = [alliance_id for alliance_id in selected_ids if alliance_id not in rosters_by_alliance]
    if missing:
        raise ValueError(
            f"Roster data is missing for top alliances {', '.join(missing)} in state {state_id}. "
            "Fetch alliance member data for this state first."
        )

    uids = []
    for alliance_id in selected_ids:
        members = rosters_by_alliance[alliance_id].get('members', [])
        if not isinstance(members, list):
            raise ValueError(f"Invalid member list for alliance {alliance_id} in {roster_path}.")
        for member in members:
            if isinstance(member, dict) and member.get('uid') is not None:
                uids.append(_to_uid(member['uid']))
    return list(dict.fromkeys(uids))


def _fetch_and_write_profiles(uids, output_path, output_format):
    profiles = fetch_profiles(uids)
    if not profiles:
        print("No profiles captured; nothing written.")
        return 0

    file_utilities.save_json_file(DUMP_FILE, profiles, indent=3, wrapByTimestamp=False, saveMinified=True)
    if output_format == 'csv':
        append_csv(output_path, profiles)
    else:
        append_json(output_path, profiles)

    print(f"Appended {len(profiles)} profiles to {output_path} ({output_format})")
    return len(profiles)


def fetch_profile_data_by_ids(input_path, output_path, output_format):
    """Load UIDs, fetch their profiles, and append the results to output_path.
    Returns the number of profiles written."""
    output_format = output_format.lower()
    if output_format not in ('csv', 'json'):
        raise ValueError("output_format must be 'csv' or 'json'.")

    uids = load_uids(input_path)
    print(f"Loaded {len(uids)} unique UIDs from {input_path}")
    return _fetch_and_write_profiles(uids, output_path, output_format)


def get_top_alliance_member_uids(state_id, top_n=10):
    """Return unique member UIDs from the state's highest-ranked alliances."""
    alliances = _ranked_alliances(state_id, top_n)
    return _uids_in_top_alliance_rosters(state_id, alliances)


def fetch_top_alliance_profiles(state_id, output_path, top_n=10):
    """Fetch profiles for members of a state's highest-ranked alliances into a CSV.

    The state's alliances.json and alliance_members.json must already exist.
    """
    uids = get_top_alliance_member_uids(state_id, top_n)
    print(f"State {state_id}: loaded {len(uids)} unique UIDs from the top {top_n} alliances")
    return _fetch_and_write_profiles(uids, output_path, 'csv')


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Fetch player profiles for a list of UIDs and append them to a CSV or JSON file.")
    parser.add_argument('input_path',
                        help="Comma/newline delimited list, or JSON array, of UIDs")
    parser.add_argument('output_path', help="File to create or append to")
    parser.add_argument('output_format', type=str.lower, choices=['csv', 'json'],
                        help="Output format")
    args = parser.parse_args(argv)
    fetch_profile_data_by_ids(args.input_path, args.output_path, args.output_format)


if __name__ == "__main__":
    main()
