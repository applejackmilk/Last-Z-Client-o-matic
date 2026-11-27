import csv
import json
import os
import sys
import time
import string
import logging
from pathlib import Path
import re
from datetime import datetime
from .config import (
    ALLIANCE_DATA_FIELDS, ALLIANCE_CSV_FIELDS, MEMBER_DATA_FIELDS, OUTPUT_CSV_ENCODING, OUTPUT_JSON_ENCODING
, ensure_dirs, DATA_DIR, TEMP_DIR, get_state_dir, GROUP_SERVERS
)

logger = logging.getLogger(__name__)

def get_alliance_data_json_to_csv_fields():
    return {'json': ['uid', 'abbr', 'alliancename', 'leader'],
    'csv' : ['allianceId', 'abbr', 'name', 'leader']}

def get_member_data_json_to_csv_fields():
    return {'json': ['uid', 'allianceId', 'name', 'rank', 'baseLevel', 'armyKill', 'playerMaxPower', 'vipLevel', 'battleWin', 'heroPower', 'tankPower', 'migratePower', 'armyPower', 'power', 'sciencePower']
    , 'csv': ['uid', 'alliance_id', 'name', 'rank', 'baseLevel', 'kills', 'playerMaxPower', 'vipLevel', 'wins', 'heroPower', 'tankPower', 'migratePower', 'armyPower', 'power', 'sciencePower']}

def _iter_alliances(node):
    """Yield alliance dicts, however deeply they are nested in lists."""
    if isinstance(node, list):
        for item in node:
            yield from _iter_alliances(item)
    elif isinstance(node, dict) and "members" in node:
        yield node

def load_list(input_path):
    if not os.path.exists(input_path) or os.path.getsize(input_path) == 0:
        return []

    """Read a comma/newline delimited list or a JSON array of numbers
    (or numeric strings). Returns a de-duplicated list of UID strings."""
    text = Path(input_path).read_text(encoding='utf-8-sig').strip()
    if not text:
        raise ValueError(f"Input file is empty: {input_path}")

    if text.startswith('['):
        raw = json.loads(text)
    else:
        raw = [token for token in re.split(r'[,\s\n]+', text) if token]

    row = [item for item in raw]
    return list(dict.fromkeys(row))  # drop duplicates, keep order

def members_data_json_to_csv(json_path, stateKey, output_dir):
    json_path = Path(json_path)
    csv_path = output_dir / json_path.with_suffix(".csv").with_stem(f"{stateKey}_members_data").name

    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    for alliance in _iter_alliances(data):
        alliance_info = {f"alliance_{k}": alliance.get(k) for k in ALLIANCE_CSV_FIELDS}
        for member in alliance["members"]:
            rows.append({**alliance_info, **member})

    if not rows:
        raise ValueError(f"No members found in the JSON file '{json_path}'.")

    fieldnames = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)

    with open(csv_path, "w", newline="", encoding=OUTPUT_CSV_ENCODING) as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return csv_path
    
def split_json_file(json_path):
    base_path = os.path.splitext(json_path)[0]
    n_chunks = 1000
    i = 0
    with open(json_path, 'r', encoding=OUTPUT_CSV_ENCODING) as f:
        objects = []
        data = json.load(f)
        print(f"objects found:{len(data)}")

        for line in data:
            print(f"objects new size: {len(objects)}")
            objects.append(line)
            if len(objects) > n_chunks:
                with open(f"{base_path}.part.{i}.json", "w", encoding=OUTPUT_JSON_ENCODING) as out:
                    json.dump(objects, out, indent=2)
                objects = []
                i = i + 1
        if objects:
            with open(f"{base_path}.part.{i}.json", "w", encoding=OUTPUT_JSON_ENCODING) as out:
                json.dump(objects, out, indent=2)

def wrap_json_with_timestamp(data, wrapByTimestamp=False):
    return {"timestamp": time.time_ns(), "data": data} if wrapByTimestamp else data

def save_json_file(filePath, data, indent=None, wrapByTimestamp=False, saveMinified=False):
    saveMinified = (0 if indent is None else int(indent)) > 0 and saveMinified
    logger.debug(f"saving json file: '{filePath}' and minified: {saveMinified}")
    if os.path.exists(filePath) and os.path.getsize(filePath) > 0:
        return append_json_file(filePath, data, indent, wrapByTimestamp, saveMinified)
    else:
        return save_new_json_file(filePath, data, indent, wrapByTimestamp, saveMinified)

def append_json_file(filePath, data, indent=None, wrapByTimestamp=False, saveMinified=False):
    try:
        if os.path.exists(filePath) and os.path.getsize(filePath) > 0:
            existing_data = {}
            with open(filePath, "r+") as existing_file:
                existing_data = json.load(existing_file)
                if type(existing_data) == list:
                    existing_data.append(wrap_json_with_timestamp(data, wrapByTimestamp))
                else:
                    existing_data.update(wrap_json_with_timestamp(data, wrapByTimestamp))

            if(saveMinified):
                miniFilePath = filePath.with_stem(f"{filePath.stem}.min")
                logger.debug(f"saving minified version of {filePath} to {miniFilePath}")
                with open(miniFilePath, "w") as mini_file:
                    json.dump(existing_data, mini_file, indent=None)

            with open(filePath, "w") as existing_file:
                json.dump(existing_data, existing_file, indent=indent)
                return True
        return False
    except (TypeError, ValueError) as e:
        logger.error(e)
        return f"Error serializing object: {e}"
        return false

def save_new_json_file(filePath, data, indent=None, wrapByTimestamp=False, saveMinified=False):
    try:
        filePath.parent.mkdir(parents=True, exist_ok=True)
        with open(filePath, 'w', encoding=OUTPUT_JSON_ENCODING) as f:
            json.dump(wrap_json_with_timestamp(data, wrapByTimestamp), f, indent=indent)
            if(saveMinified):
                miniFilePath = filePath.with_stem(f"{filePath.stem}.min")
                logger.debug(f"saving minified version of {filePath} to {miniFilePath}")
                with open(miniFilePath, "w") as mini_file:
                    json.dump(wrap_json_with_timestamp(data, wrapByTimestamp), mini_file, indent=None)

            return True
    except (TypeError, ValueError) as e:
        logger.error(e)
        return f"Error serializing object: {e}"
        return false
    except:
        logger.error(sys.exception())

def json_key_object_to_properties_csv(json_path, columns, id_column='userid', timestamp_column='lastSeen'):
    """
    Convert a JSON file keyed by user ID into a CSV file in the same folder.
    If the CSV already exists, new rows are appended to it. Each row gets a
    lastSeen timestamp.

    json_path        : path to the input .json file
    columns          : list of property names to output, in order
    id_column        : header name for the column holding each object's key
    timestamp_column : header name for the timestamp column
    """
    with open(json_path, 'r', encoding=OUTPUT_CSV_ENCODING) as f:
        data = json.load(f)

    csv_path = os.path.splitext(json_path)[0] + '.csv'
    fieldnames = [id_column] + list(columns) + [timestamp_column]
    file_exists = os.path.exists(csv_path) and os.path.getsize(csv_path) > 0

    if file_exists:
        # Reuse the existing header so appended rows always line up with it
        with open(csv_path, 'r', newline='', encoding=OUTPUT_CSV_ENCODING) as f:
            existing = next(csv.reader(f), None)
        if existing and existing != fieldnames:
            raise ValueError(
                f"Existing CSV header {existing} doesn't match requested "
                f"columns {fieldnames}. Delete/rename the CSV or use the same columns."
            )

    # One timestamp for the whole batch
    now = time.time_ns()

    with open(csv_path, 'a' if file_exists else 'w', newline='', encoding=OUTPUT_CSV_ENCODING) as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        if not file_exists:
            writer.writeheader()
        for user_id, props in data.items():
            row = {id_column: user_id, timestamp_column: now}
            for col in columns:
                row[col] = props.get(col, '')
            writer.writerow(row)

    return csv_path
    
def dump_flat_json_to_csv(jsonFile, csvFile, csvColumns = ['ids'], properties = ['uid']):
    with open(jsonFile, encoding="utf-8") as f:
        data = json.load(f)
        csvExists = os.path.exists(csvFile) and os.path.getsize(csvFile) > 0
        with open(csvFile, 'a' if csvExists else 'w', newline='', encoding=OUTPUT_CSV_ENCODING) as dest:
            writer = csv.DictWriter(dest, fieldnames=csvColumns, extrasaction='ignore')
            if not csvExists:
                writer.writeheader()
            for props in data:
                row = {}
                for i, col in enumerate(csvColumns):
                    row[col] = props.get(properties[i])
                writer.writerow(row)
    return True

def run_member_data_transformation(jsonFile, csvFile):
    memberDataFields = get_member_data_json_to_csv_fields()
    properties = memberDataFields['json']
    csvColumns = memberDataFields['csv']
    # flatJson = []
    csvExists = os.path.exists(csvFile) and os.path.getsize(csvFile) > 0
    with open(DATA_DIR / "user_ids.csv", 'a', newline='', encoding=OUTPUT_CSV_ENCODING) as global_file:
        global_writer = csv.DictWriter(global_file, fieldnames=['uid'], extrasaction='ignore')
        with open(csvFile, 'a' if csvExists else 'w', newline='', encoding=OUTPUT_CSV_ENCODING) as dest:
            writer = csv.DictWriter(dest, fieldnames=csvColumns, extrasaction='ignore')
            if not csvExists:
                writer.writeheader()
            with open(jsonFile, encoding="utf-8") as f:
                alliances = json.load(f)
                for alliance in alliances:
                    for member in alliance.get("members"):
                        row = {"alliance_id": alliance.get("allianceId")}
                        for i, col in enumerate(csvColumns):
                            if col != "alliance_id":
                                row[properties[i]] = member.get(properties[i])
                        writer.writerow(row)
                        global_writer.writerow({"uid": member.get('uid')})

    # dump_flat_json_to_csv(jsonFile, csvFile, csvColumns, properties)

def run_alliances_data_transformation():
    memberDataFields = get_alliance_data_json_to_csv_fields()
    properties = memberDataFields['json']
    csvColumns = memberDataFields['csv']
    csvFile = DATA_DIR / "all_alliances_data.csv"
    for s in GROUP_SERVERS:
        jsonFile = DATA_DIR / f"state_{s}" / "top10_alliances.json"
        dump_flat_json_to_csv(jsonFile, csvFile, csvColumns, properties)

def clear_data_state_directories():
    for state in GROUP_SERVERS:
        state_dir = get_state_dir(state)
        for file in os.listdir(state_dir):
            if file.endswith(".csv") or file.endswith(".json"):
                file_path = state_dir / file
                try:
                    os.remove(file_path)
                except PermissionError:
                    print(f"Error: Permission denied to delete '{file_path}'.")
                except OSError as e:
                    print(f"Error: Could not delete '{file_path}'. Reason: {e}")
        print(f"cleared '{state_dir}' successfully.")

ensure_dirs()
#if __name__ == "__main__":
#    if len(sys.argv) == 2:
#        inFile = sys.argv[1]
#        print(members_data_json_to_csv(inFile))
#    else:
#        run_alliances_data_transformation()
#        output_dir = DATA_DIR
#        for s in range(689,705):
#            t10_path = DATA_DIR / f"state_{s}" / "top10_alliance_rosters.json"
#            members_data_json_to_csv(t10_path, s, output_dir)

def create_append_csv_file(filePath, data):
    filePathExists = os.path.exists(filePath)
    if data:
        now = time.time_ns()
        rows = [{**row, 'lastSeen': now} for row in data]
        keys = list(rows[0].keys())
        with open(filePath, 'a' if filePathExists else 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            if not filePathExists:
                writer.writeheader()
            writer.writerows(rows)

