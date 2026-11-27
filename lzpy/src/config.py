import os
import logging
from pathlib import Path

DEBUG = False

# file system config info
PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRIDA_SCRIPTS_DIR = PROJECT_ROOT / "scripts"
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = PROJECT_ROOT / "logs"
RAW_DIR = DATA_DIR / "raw"
TEMP_DIR = DATA_DIR / "temp"
STATES_DIR = TEMP_DIR if DEBUG else DATA_DIR / "states"

LOG_DIR.mkdir(parents=True, exist_ok=True)

LOGGING_LEVEL = logging.DEBUG
logging.basicConfig(
    level=LOGGING_LEVEL,
    format='%(asctime)s %(message)s',
    handlers=[
    logging.FileHandler(LOG_DIR / "current log.log", mode="a", encoding="utf-8")
    ]
)

def ensure_dirs():
    """Create the data folders if they don't exist yet."""
    for directory in (DATA_DIR, RAW_DIR, TEMP_DIR, STATES_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    ensure_state_dirs()

def ensure_state_dirs():
    for state_id in GROUP_SERVERS:
        ensure_state_dir(state_id)

def ensure_state_dir(state_id):
    get_state_dir(state_id).mkdir(parents=True, exist_ok=True)

def get_state_dir(state_id):
    state_dir = STATES_DIR / f"state_{state_id}"
    return STATES_DIR / f"state_{state_id}"

# game info
GAME_PROCESS = "Survival.exe"

# game structures
SERVER_RANK_RAW_RESPONSE = {
    "allianceId": {
        "json": "uid",
        "type": str,
        "hidden": False,
    },
    "name": {
        "json": "alliancename",
        "type": str,
        "hidden": False,
    },
    "abbr": {
        "json": "abbr",
        "type": str,
        "hidden": False,
    },
    "country": {
        "json": "country",
        "type": str,
        "hidden": False,
    },
    "rank": {
        "json": "rank",
        "type": int,
        "hidden": False,
    },
    "leader": {
        "json": "leader",
        "type": str,
        "hidden": False,
    },
    "memberCount": {
        "json": "curMember",
        "type": int,
        "hidden": False,
    },
    "maxMembers": {
        "json": "maxMember",
        "type": int,
        "hidden": False,
    },
    "power": {
        "json": "fightpower",
        "type": int,
        "hidden": False,
    },
    "serverId": {
        "json": "serverId",
        "type": int,
        "hidden": False,
    },

    # Hidden/internal fields
    "icon": {
        "json": "icon",
        "type": str,
        "hidden": True,
    },
    "wearFlagItem": {
        "json": "wearFlagItem",
        "type": int,
        "hidden": True,
    },
    "likes": {
        "json": "like",
        "type": int,
        "hidden": True,
    },
}

ALLIANCE_DATA_FIELDS = ["uid", "rank", "abbr", "alliancename", "leader", "curMember", "serverId"]
ALLIANCE_CSV_FIELDS = ["allianceId", "rank", "abbr", "name", "leader", "member_count", "serverId"]
MEMBER_DATA_FIELDS = [
    'uid', 'allianceId', 'name', 'rank', 'baseLevel', 'armyKill', 'playerMaxPower', 'vipLevel', 'battleWin'
    , 'heroPower', 'tankPower', 'migratePower', 'armyPower', 'power', 'sciencePower'
    , 'giftLevel'
    , 'monthCardEndTime', 'headSkinET', 'medals', 'serverId', 'gifts', 'isStrongServer', 'abbr'
    , 'exploitRank', 'maxExtraWinNum', 'serverName', 'mainBuildingLevel', 'pic'
    , 'notShowVip', 'countryflag', 'info', 'sex', 'armyDead', 'pageAndLev', 'level', 'headSkinId'
    , 'extraWinNum', 'battleLose', '_time', 'allianceName', 'exp', 'picVer', 'banType', 'careerLv'
    , 'likecount', '_id', 'buildingPower', 'careerType', '_ht', 'maxExtraWinNumTime', 'scoutCount', 'picVerList', 'createTime', 'alIcon'
    ]


# data gathering numbers
GROUP_SERVERS = list(range(689,705))
MAX_ALLIANCES_TO_CAPTURE = 40

# string handling
OUTPUT_CSV_ENCODING = "utf-8-sig"
OUTPUT_JSON_ENCODING = "utf-8"