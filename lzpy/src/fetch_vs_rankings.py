import frida
import json
import time
import os
import sys
import logging
from . import config
from . import file_utilities
from pathlib import Path

logger = logging.getLogger(__name__)

LUA_REQUEST = r"""
if not SFSNetwork or not MsgDefines or not MsgDefines.AllianceCompeteRankList then
    return "[-] SFSNetwork or MsgDefines not found"
end

-- Request Day (0), Week (1), and History (3)
SFSNetwork.SendMessage(MsgDefines.AllianceCompeteRankList, 0)
SFSNetwork.SendMessage(MsgDefines.AllianceCompeteRankList, 1)
pcall(function() SFSNetwork.SendMessage(MsgDefines.AllianceCompeteRankList, 3) end)

return "[+] Sent VS Duel ranking requests"
"""

LUA_EXTRACT = r"""
local acm = DataCenter and DataCenter.AllianceCompeteDataManager
if not acm then return "{}" end

local function serializeVal(v)
    local t = type(v)
    if t == "number" or t == "boolean" then
        return tostring(v)
    elseif t == "string" then
        local s = v:gsub('\\', '\\\\'):gsub('"', '\\"'):gsub('\n', '\\n'):gsub('\r', '\\r'):gsub('\t', '\\t')
        return '"' .. s .. '"'
    elseif t == "table" then
        local isArr = true
        local maxI = 0
        local count = 0
        for k, _ in pairs(v) do
            count = count + 1
            if type(k) ~= "number" or k <= 0 or math.floor(k) ~= k then
                isArr = false
            elseif k > maxI then
                maxI = k
            end
        end
        if count == 0 then return "[]" end
        if isArr and maxI == count then
            local items = {}
            for i = 1, count do
                table.insert(items, serializeVal(v[i]))
            end
            return "[" .. table.concat(items, ",") .. "]"
        else
            local entries = {}
            for k, val in pairs(v) do
                table.insert(entries, string.format('"%s":%s', tostring(k), serializeVal(val)))
            end
            return "{" .. table.concat(entries, ",") .. "}"
        end
    else
        return "null"
    end
end

local data = {
    isOpen = acm:CheckIfAllianceCompeteOpen(),
    isInCompete = acm:CheckIfIsInCompete(),
    fightServerId = acm:GetFightServerId(),
    fightAllianceId = acm:GetFightAllianceId(),
    rushDataDay = acm:GetRushDataDay(),
    dayRank = acm:GetRankList(0) or {},
    weekRank = acm:GetRankList(1) or {},
    historyRank = acm:GetRankList(3) or {}
}

return serializeVal(data)
"""

FRIDA_JS = r"""
const mod = Process.getModuleByName('xlua.dll');
const nf = (name, ret, args) => new NativeFunction(mod.getExportByName(name), ret, args);
const top = nf('lua_gettop', 'int', ['pointer']);
const settop = nf('lua_settop', 'void', ['pointer', 'int']);
const loadstring = nf('luaL_loadstring', 'int', ['pointer', 'pointer']);
const pcallk = nf('lua_pcallk', 'int', ['pointer', 'int', 'int', 'int', 'pointer', 'pointer']);
const str = nf('lua_tolstring', 'pointer', ['pointer', 'int', 'pointer']);
const length = Memory.alloc(8);

function getString(L, index) {
    const p = str(L, index, length);
    const sz = Number(length.readU64());
    return sz === 0 ? '' : p.readUtf8String(sz);
}

function execLua(code, cb) {
    let done = false;
    const h = Interceptor.attach(mod.getExportByName('lua_pcallk'), {
        onEnter(args) {
            if (done) return;
            done = true;
            const L = args[0];
            const saved = top(L);
            try {
                const s = Memory.allocUtf8String(code);
                if (loadstring(L, s) === 0) {
                    if (pcallk(L, 0, 1, 0, ptr(0), ptr(0)) === 0) {
                        cb(null, getString(L, -1));
                    } else {
                        cb(getString(L, -1), null);
                    }
                } else {
                    cb('Syntax error: ' + getString(L, -1), null);
                }
            } catch(e) {
                cb(e.toString(), null);
            } finally {
                settop(L, saved);
                h.detach();
            }
        }
    });
}

rpc.exports = {
    evalLua(code) {
        return new Promise((resolve) => {
            execLua(code, (err, res) => {
                if (err) resolve({ success: false, error: err });
                else resolve({ success: true, result: res });
            });
        });
    }
};
"""

def get_historical_vs_ranking():
    session = frida.attach(config.GAME_PROCESS)
    script = session.create_script(FRIDA_JS)
    script.load()

    print("[+] Requesting latest VS duel ranking packets from game server...")
    req_res = script.exports_sync.eval_lua(LUA_REQUEST)
    if not req_res.get('success'):
        print(f"[-] Request failed: {req_res.get('error')}")
        session.detach()
        return

    # Wait for server response
    time.sleep(3.8)

    print("[+] Extracting ranking data from memory...")
    data_res = script.exports_sync.eval_lua(LUA_EXTRACT)
    session.detach()

    if not data_res.get('success'):
        print(f"[-] Extraction failed: {data_res.get('error')}")
        return

    raw_json = data_res.get('result', '{}')
    data = json.loads(raw_json)

    json_path = config.DATA_DIR / "vs_duel_rankings.json"
    if (file_utilities.save_json_file(json_path, data, indent=4, wrapByTimestamp=False, saveMinified=False)):
        print(f"[+] Saved raw JSON to: {json_path}")
    else:
        print(f"[+] Failed to save raw JSON to: {json_path}")
