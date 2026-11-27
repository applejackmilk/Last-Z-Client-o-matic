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
function allocStr(s) {
    if (!stringCache.has(s)) stringCache.set(s, Memory.allocUtf8String(s));
    return stringCache.get(s);
}

function field(L, index, key) {
    push(L, allocStr(key));
    return raw(L, index);
}

function getString(L, index, maxLen = 256) {
    if (typ(L, index) !== 4) return null;
    const p = str(L, index, length);
    const sz = Number(length.readU64());
    if (sz === 0) return '';
    if (sz > maxLen) return null;
    return p.readUtf8String(sz);
}

function getNumber(L, index) {
    return typ(L, index) === 3 ? num(L, index, ptr(0)) : null;
}

function dumpLuaTable(L, index, depth = 0, maxDepth = 2) {
    if (depth > maxDepth) return '<truncated>';
    const saved = top(L);
    const obj = {};
    nil(L);
    let count = 0;
    while (next(L, index) && count++ < 150) {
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
    }
    settop(L, saved);
    return obj;
}

function getQueryInterval() {
    return Math.floor(Math.random() * 525) + 10;
}

let handler = null;
const stateQueue = __ACTIVE_STATES__;
let lastQueryTime = 0;
const QUERY_INTERVAL_MS = getQueryInterval();
let busy = false;
let done = false;

Interceptor.attach(mod.getExportByName('lua_pcallk'), {
    onEnter(args) {
        if (busy || done) return;
        const L = args[0];
        const nargs = args[1].toInt32();
        const saved = top(L);
        busy = true;

        try {
            if (nargs === 2) {
                if (handler === null) {
                    if (rawi(L, registry, 2) === 5) {
                        const g = top(L);
                        if (field(L, g, 'GameMain') === 5 && field(L, top(L), 'Protocal') === 6) {
                            handler = ptrfn(L, -1).toString();
                        }
                        settop(L, g);
                    }
                }
                if (ptrfn(L, saved - nargs).toString() === handler) {
                    const cmd = getString(L, saved - 1, 80);
                    if (cmd === 'al.rank') {
                        const payload = dumpLuaTable(L, saved, 0, 3);
                        send({ kind: 'al_rank_response', payload: payload });
                    }
                    else if (cmd === 'alliance.rank.limit' || cmd === 'alliance.rank') {
                        const payload = dumpLuaTable(L, saved, 0, 3);
                        send({ kind: 'state_alliances_response', cmd: cmd, payload: payload });
                    }
                }

            }

            const now = Date.now();
            if ((now - lastQueryTime) >= QUERY_INTERVAL_MS) {
                if (allianceRankQueue.length > 0) {
                    const aid = allianceRankQueue.shift();
                    lastQueryTime = now;
                    const lua = 'return SFSNetwork.SendMessage(MsgDefines.AlRank, "' + aid + '")';
                    if (loadstring(L, allocStr(lua)) === 0) {
                        pcall(L, 0, 0, 0);
                        if (allianceRankQueue.length % 10 === 0 || allianceRankQueue.length === 0) {
                            send({ kind: 'progress', remaining: allianceRankQueue.length });
                        }
                    }
                }
            }
            if (allianceRankQueue.length === 0 && (now - lastQueryTime) > 4000) {
                send({ kind: 'alliance rankings dispatched' });
                done = true;
            }
        } catch (e) {
            send({ kind: 'error', error: String(e) });
        } finally {
            settop(L, saved);
            busy = false;
        }
    }
});