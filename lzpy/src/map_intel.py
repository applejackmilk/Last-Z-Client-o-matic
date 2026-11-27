import frida
import json
import logging
import time
from src import config, file_utilities
import winsound

logger = logging.getLogger(__name__)

LUA_EXPORT = r"""
local dm = DataCenter and DataCenter.ActDispatchTaskDataManager
local wpm = DataCenter and DataCenter.WorldPointManager
local p = LuaEntry and LuaEntry.Player
local myUid = (p and p.GetUid) and tostring(p:GetUid() or '') or ''
local homeSid = (p and p.GetSelfServerId) and tonumber(p:GetSelfServerId() or 0) or (p and p.GetCurServerId and tonumber(p:GetCurServerId() or 0) or 0)
local scanned, sameStateCnt, lowTierCnt = 0, 0, 0

local now = os.time()
local bases = {}
local resources = {}
local monsters = {}
local misc = {}
local bounties = {}

local function snl(str)
    local cleaned = str:gsub("[\r\n]", "")
    return cleaned
end

local function gap(t, data)
    data = data or {}
    for k, v in pairs(t) do data[k] = v end
    local mt = getmetatable(t)
    if type(mt) == "table" then
        local index = mt.__index
        if type(index) == "table" then
            gap(index, data)
        end
    end
    return "{" .. table.concat(data, ", ") .. "}"
end

local function dmp(tbl)
    local result = "{ "
    for k, v in pairs(tbl) do
        result = result .. tostring(k) .. " = " .. tostring(v) .. ", "
    end
    return result .. "}"
end

for k, obj in pairs(wpm.allViewPoints) do
    local pType = obj.pointType or (obj.GetPointType and obj:GetPointType())
    local px, py = SceneUtils.IndexToTileXY(obj.pointIndex)
    local info = wpm:GetPointInfo(obj.pointIndex)
    
    -- Player Base (pType == 6 or WorldBuildObject)
    if pType == 6 or (obj._class_type and obj._class_type.__cname == "WorldBuildObject") then
        local bi = info and info.buildInfo
        local protectEnd = bi and bi.protectEndTime or 0
        local hasShield = (protectEnd > now)
        local shieldMinutes = hasShield and math.floor((protectEnd - now) / 60) or 0
        
        table.insert(bases, {
            point_index = obj.pointIndex,
            x = px,
            y = py,
            name = snl(bi and (bi.name or bi.nickName) or "Unknown"),
            level = bi and bi.level or 0,
            uid = bi and tostring(bi.uid or bi.ownerUid or "") or "",
            alliance_id = bi and tostring(bi.allianceId or "") or "",
            alliance_tag = bi and tostring(bi.alShortName or bi.alTag or "") or "",
            alliance_name = bi and tostring(bi.allianceName or "") or "",
            server_id = bi and (bi.srcServerId or bi.serverId) or 0,
            has_shield = hasShield,
            shield_minutes_left = shieldMinutes,
            shield_end_time = protectEnd,
            buildType = pType
        })
    elseif pType == 22 or (obj._class_type and obj._class_type.__cname == "WorldHeroDispatchObjectInstanced") then
        local dmInfo = info and (info.dispatchMission or info._parsedExtra) or nil
        local exin = dmInfo and dmInfo.missionId
        local serverid = dmInfo and dmInfo.serverId or -1
        local row = (LocalController and LocalController.instance and TableName and TableName.LwDispatchTask) and LocalController.instance():getLine(TableName.LwDispatchTask, cfgId) or nil
        local color = tonumber((row and row:getValue('color')) or dmInfo.color or 0) or 0
        local level = tonumber((row and row:getValue('level')) or dmInfo.level or 0) or 0
        local stealMax = tonumber((row and row:getValue('steal_maxtimes')) or 99) or 99
        local stealCnt = type(dmInfo.stealUids) == 'table' and #dmInfo.stealUids or 0
        if stealCnt < 3 then
            table.insert(bounties, {
                point_index = obj.pointIndex,
                x = px,
                y = py,
                missionId = exin or 0,
                serverId = serverId,
                dispatchMissionInfo = dmp(dmInfo),
                stealMax = stealMax,
                stealCnt = stealCnt,
                row = row,
                color = color,
                level = level,
                steals = dmp(dmInfo.stealUids)
            })
        end
    end
end

-- Pure Lua JSON Encoder
local function toJson(val)
    local t = type(val)
    if t == "number" or t == "boolean" then
        return tostring(val)
    elseif t == "string" then
        return string.format("%q", val)
    elseif t == "table" then
        local isArray = (#val > 0)
        local parts = {}
        if isArray then
            for i = 1, #val do
                table.insert(parts, toJson(val[i]))
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, v in pairs(val) do
                table.insert(parts, string.format("%q:%s", tostring(k), toJson(v)))
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    else
        return "null"
    end
end

local result = {
    total_objects = #(wpm.allViewPoints or {}),
    bases_count = #bases,
    bases = bases,
    bounties = bounties
}

return toJson(result)
"""

FRIDA_JS = r"""
const mod = Process.getModuleByName('xlua.dll');
const nf = (name, ret, args) => new NativeFunction(mod.getExportByName(name), ret, args);
const top = nf('lua_gettop', 'int', ['pointer']);
const settop = nf('lua_settop', 'void', ['pointer', 'int']);
const loadstring = nf('luaL_loadstring', 'int', ['pointer', 'pointer']);
const pcall = nf('lua_pcall', 'int', ['pointer', 'int', 'int', 'int']);
const str = nf('lua_tolstring', 'pointer', ['pointer', 'int', 'pointer']);
const length = Memory.alloc(8);

function getString(L, index) {
    const p = str(L, index, length);
    const sz = Number(length.readU64());
    return sz === 0 ? '' : p.readUtf8String(sz);
}

const luaPayload = %s;
const exportIntervalMs = 1000;
let busy = false;
let nextExportAt = 0;

Interceptor.attach(mod.getExportByName('lua_pcallk'), {
    onEnter(args) {
        const now = Date.now();
        if (busy || now < nextExportAt) return;

        busy = true;
        nextExportAt = now + exportIntervalMs;
        let L;
        let saved;
        try {
            L = args[0];
            saved = top(L);
            const s = Memory.allocUtf8String(luaPayload);
            const loadErr = loadstring(L, s);
            if (loadErr === 0) {
                if (pcall(L, 0, 1, 0) === 0) {
                    send({ type: 'result', data: getString(L, -1) });
                } else {
                    send({ type: 'error', data: getString(L, -1) });
                }
            } else {
                send({ type: 'error', data: 'Syntax error: ' + getString(L, -1) });
            }
        } catch(e) {
            send({ type: 'error', data: e.toString() });
        } finally {
            try {
                if (L !== undefined && saved !== undefined) settop(L, saved);
            } finally {
                busy = false;
            }
        }
    }
});
""" % json.dumps(LUA_EXPORT)

session = None
script = None
found_base_ids = set()
found_bounties = set()

def setup():
    logger.info("Map intel monitoring starting")
    global session, script
    if session is not None:
        raise RuntimeError("Map intel is already set up")

    new_session = frida.attach('Survival.exe')
    try:
        new_script = new_session.create_script(FRIDA_JS)
        new_script.on('message', on_message)
        new_script.load()
    except BaseException:
        new_session.detach()
        raise

    session = new_session
    script = new_script


def on_message(message, _data):
    if not isinstance(message, dict):
        logger.warning("Ignoring unexpected Frida message: %r", message)
        return

    if message.get('type') == 'error':
        error = message.get('description') or message
        logger.error("Frida script error: %s", error)
        _save_error(error)
        return

    payload = message.get('payload')
    if not isinstance(payload, dict):
        logger.warning("Ignoring Frida message with unexpected payload: %r", message)
        return

    if payload.get('type') == 'error':
        error = payload.get('data') or payload
        logger.error("Map export failed: %s", error)
        _save_error(error)
        return

    data_str = payload.get('data')
    if not isinstance(data_str, str):
        logger.warning("Ignoring Frida message without string data: %r", message)
        return

    try:
        exported_data = json.loads(data_str)
    except json.JSONDecodeError:
        logger.exception("Map export returned invalid JSON")
        _save_error(data_str)
        return

    process_bases(exported_data.get('bases', []))
    #process_bounties(exported_data.get('bounties', []))


def _save_error(error):
    file_utilities.save_json_file(
        config.DATA_DIR / f"map intel errors dump - {time.time()}.json",
        error,
        indent=3,
        wrapByTimestamp=False,
        saveMinified=True,
    )

preferred_missionIds = [600501, 1103001, 600401, 1102004]

def process_bounties(bounties):
    if len(bounties) == 0:
        return
    print(f"found {len(bounties)} bounties")
    file_utilities.save_json_file(config.DATA_DIR / "map bounties.json", bounties, indent=4, wrapByTimestamp=False, saveMinified=True)
    for bounty in bounties:
        if bounty.get('point_index') in found_bounties:
            continue
        if bounty.get('missionId') in preferred_missionIds:
            found_bounties.add(bounty.get('point_index'))
            winsound.Beep(440, 500)

            print(f"{bounty.get('x')}x{bounty.get('y')}")


def process_bases(bases):
    if len(bases) == 0:
        return
    file_utilities.save_json_file(config.DATA_DIR / "map bases.json", bases, indent=3, wrapByTimestamp=False, saveMinified=False)
    for base in bases:
        if not base.get('name') in ['Mr Pickles', 'J Λ T T', 'Black Panther 3']:
            continue

        base_id = base.get('uid') or base.get('point_index')
        if base_id is None:
            base_id = (base.get('x'), base.get('y'))
        if base_id in found_base_ids:
            continue

        found_base_ids.add(base_id)
        logger.warning(
            "%s found %s at: %sx%s",
            base.get('name'),
            base.get('uid'),
            base.get('x'),
            base.get('y'),
        )
        winsound.Beep(440, 500)


def tear_down():
    global session, script
    active_session, active_script = session, script
    session = None
    script = None

    if active_session is None:
        return

    try:
        if active_script is not None:
            active_script.unload()
    finally:
        active_session.detach()


def main():
    setup()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.info("Map intel monitoring stopped")
    finally:
        tear_down()

