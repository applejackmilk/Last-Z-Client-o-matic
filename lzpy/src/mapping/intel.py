import frida
import json
import time
import os
import csv
import logging
from datetime import datetime
from pathlib import Path
from src import config, file_utilities
import winsound

logger = logging.getLogger(__name__)

MAP_INTEL_DATA = (config.FRIDA_SCRIPTS_DIR / "intel.lua").read_text(encoding="utf-8")
FRIDA_JS = (config.FRIDA_SCRIPTS_DIR / "intel.js").read_text(encoding="utf-8").replace("__MAP_INTEL_DATA__", json.dumps(MAP_INTEL_DATA))

def main():
    session = frida.attach(config.GAME_PROCESS)
    script = session.create_script(FRIDA_JS)
    res = []
    script.on('message', lambda m, d: res.append(m))
    script.load()
    for _ in range(100):
        if res: break
        time.sleep(0.1)
    session.detach()

    if not res:
        print("[-] Timeout waiting for data export")
        return

    payload = res[0].get('payload', {})
    if res[0].get('type') == 'error' or payload.get('type') == 'error':
        print(f"[-] Error: {payload.get('data') or res[0]}")
        return

    data_str = payload.get('data')
    data = json.loads(data_str)
    
    bases = data.get('bases', [])
    resources = data.get('resources', [])
    monsters = data.get('monsters', [])
    misc = data.get('misc', [])
    bounties = data.get('bounties', [])

    out_dir = config.DATA_DIR
    bases_csv = os.path.join(out_dir, "map_all_bases.csv")
    resources_csv = os.path.join(out_dir, "map_all_resources.csv")
    misc_csv = os.path.join(out_dir, "map_all_misc.csv")
    bounties_csv = os.path.join(out_dir, "map_all_bounties.csv")
    summary_json = os.path.join(out_dir, "map_intelligence_summary.json")
    hitlistFilePath = config.DATA_DIR / "found hit list.log"
    hit_list = file_utilities.load_list(hitlistFilePath)
    # Write Bases CSV
    if bases:
        file_utilities.create_append_csv_file(bases_csv, bases)
        for b in bases:
            for n in ['940796f83f614fa89dfa0c2658e1f6c9']:
                if b['alliance_id'] == n:
                    print(f"{b['name']} found {b['uid']} at: {b['x']}x{b['y']}")
                    hit_list.append([b['uid']])

    
    # Write Resources CSV
    if resources:
        file_utilities.create_append_csv_file(resources_csv, resources)

    # Write Misc CSV
    if misc:
        file_utilities.create_append_csv_file(misc_csv, misc)

    if bounties:
        file_utilities.create_append_csv_file(bounties_csv, bounties)
        for bounty in bounties:
            for preferred in [1103001, 1102004]:
                if bounty['missionId'] == preferred:
                    winsound.Beep(440, 500)
                    print(f"found preferred bounty at: {b['x']}x{b['y']}")
                    
    # Summary
    shielded_count = sum(1 for b in bases if b.get('has_shield'))
    unshielded_count = len(bases) - shielded_count
    misc_count = len(misc)
    bounties_count = len(bounties)
    
    summary = {
        "timestamp": datetime.now().isoformat(),
        "total_bases": len(bases),
        "shielded_bases": shielded_count,
        "unshielded_bases": unshielded_count,
        "total_resource_nodes": len(resources),
        "total_monsters": len(monsters),
        "misc": misc_count,
        "bounties": bounties_count
    }
    with open(summary_json, 'w', encoding='utf-8', errors='ignore') as f:
        json.dump(summary, f, indent=2)

    with open(hitlistFilePath, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerows([hit_list])
