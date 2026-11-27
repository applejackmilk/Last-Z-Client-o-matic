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
			buildType = pType,
			obj_class = obj._class_type and obj._class_type.__cname
		})
	-- Monsters
	elseif pType == 4 or (obj._class_type and obj._class_type.__cname == "WorldMonsterObject") then
		local mi = info and info.monsterInfo
		table.insert(monsters, {
			point_index = obj.pointIndex,
			x = px,
			y = py,
			monster_id = mi and mi.monsterId or 0,
			level = mi and mi.level or 0
		})
	-- Bounties
	elseif (pType == 22 or (obj._class_type and obj._class_type.__cname == "WorldHeroDispatchObjectInstanced")) then
		local dmInfo = info and (info.dispatchMission or info._parsedExtra) or nil
		local exin = dmInfo and dmInfo.missionId
		local serverid = dmInfo and dmInfo.serverId
		local row = (LocalController and LocalController.instance and TableName and TableName.LwDispatchTask) and LocalController.instance():getLine(TableName.LwDispatchTask, cfgId) or nil
		local color = tonumber((row and row:getValue('color')) or dmInfo.color or 0) or 0
		local level = tonumber((row and row:getValue('level')) or dmInfo.level or 0) or 0
		local stealMax = tonumber((row and row:getValue('steal_maxtimes')) or 99) or 99
		local stealCnt = type(dmInfo.stealUids) == 'table' and #dmInfo.stealUids or 0
		local alreadyStole = false
		if type(dmInfo.stealUids) == 'table' then
			for _, su in pairs(dmInfo.stealUids) do
			  if tostring(su) == myUid then alreadyStole = true; break end
			end
		end
		table.insert(bounties, {
			point_index = obj.pointIndex,
			x = px,
			y = py,
			missionId = exin or 0,
			color = color,
			level = level,
			stealMax = stealMax,
			stealCnt = stealCnt,
			alreadyStole = alreadyStole,
			dispatchMissionInfo = dmp(dmInfo)
		})
	-- Something Else
	else
		local ok, d = pcall(string.dump, obj)
		if ok then
			local hex = {}
			for i = 1, #d do hex[i] = string.format('%02X', string.byte(d, i)) end
			table.insert(misc, {
				point_index = obj.pointIndex,
				x = px,
				y = py,
				p_type = pType,
				class_name = table.concat(hex)
			})
		else
			table.insert(misc, {
				point_index = obj.pointIndex,
				x = px,
				y = py,
				p_type = pType,
				class_name = obj._class_type and obj._class_type.__cname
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
	monsters_count = #monsters,
	bases = bases,
	monsters = monsters,
	misc = misc,
	misc_count = #misc,
	bounties = bounties,
	bounties_count = #bounties
}

return toJson(result)
