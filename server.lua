local playerData     = {}
local detectionLog   = {}
local playerReportTimers = {}
local webhookQueue   = {}
local totalTelemetryFrames = 0
local globalSums     = {}
local lastStatusReport = 0
local function getPlayerName(source)
    return GetPlayerName(source) or ("Player " .. source)
end
local function isAdmin(source)
    if not Config.AdminBypass.Enabled then return false end
    return IsPlayerAceAllowed(source, Config.AdminBypass.AcePermission)
end
local webhookBusy = false
local lastWebhookSend = 0
local function sendWebhook(embeds)
    if Config.Action.DiscordWebhook == "" then return end
    local now = os.time()
    if now - lastWebhookSend < 2 then
        for _, e in ipairs(embeds) do
            table.insert(webhookQueue, e)
        end
        return
    end
    lastWebhookSend = now
    PerformHttpRequest(Config.Action.DiscordWebhook, function() end, "POST",
        json.encode({ embeds = embeds }),
        { ["Content-Type"] = "application/json" }
    )
end
Citizen.CreateThread(function()
    while true do
        Citizen.Wait(3000)
        if #webhookQueue > 0 then
            local batch = {}
            for i = 1, math.min(#webhookQueue, 10) do
                table.insert(batch, table.remove(webhookQueue, 1))
            end
            lastWebhookSend = os.time()
            PerformHttpRequest(Config.Action.DiscordWebhook, function() end, "POST",
                json.encode({ embeds = batch }),
                { ["Content-Type"] = "application/json" }
            )
        end
    end
end)
local function logDetection(source, reason, detectionType, telemetry)
    local name = getPlayerName(source)
    print(string.format("[STOCKGUARD] ^3WOULD-FLAG^0: %s (ID: %d) -- %s",
        name, source, reason))
    table.insert(detectionLog, {
        player = name,
        source = source,
        reason = reason,
        time   = os.date("%Y-%m-%d %H:%M:%S"),
        type   = detectionType,
    })
    local telemetryStr = "N/A"
    if telemetry then
        telemetryStr = string.format(
            "velocity=%.1f, z_delta=%.1f, teleport=%.1f\n" ..
            "heading_delta=%.1f, events/sec=%d, nearby=%d\n" ..
            "health=%d, armor=%d, in_vehicle=%s",
            tonumber(telemetry.velocity) or 0,
            tonumber(telemetry.z_delta) or 0,
            tonumber(telemetry.teleport_dist) or 0,
            tonumber(telemetry.heading_delta) or 0,
            tonumber(telemetry.events_per_sec) or 0,
            tonumber(telemetry.nearby_total) or 0,
            tonumber(telemetry.health) or 0,
            tonumber(telemetry.armor) or 0,
            (tonumber(telemetry.is_in_vehicle) or 0) == 1 and "Yes" or "No"
        )
    end
    sendWebhook({{
        title = "⚠️ WOULD-FLAG: " .. name .. " (ID: " .. source .. ")",
        description = string.format(
            "**Detection:** %s\n**Reason:** %s\n**Action:** NONE (Training Mode)\n\n" ..
            "**Raw Telemetry:**\n```\n%s\n```",
            detectionType, reason, telemetryStr
        ),
        color = 16744448,
        footer = { text = "Stockguard Training Observer" },
        timestamp = os.date("!%Y-%m-%dT%H:%M:%SZ"),
    }})
end
local function checkSpeed(source, telemetry)
    if not Config.Detection.Speedhack then return false end
    local speed = tonumber(telemetry.velocity) or 0
    local isVehicle = (tonumber(telemetry.is_in_vehicle) or 0) == 1
    local maxSpeed = isVehicle and (Config.MaxSpeed * 3) or Config.MaxSpeed
    if speed > maxSpeed then
        logDetection(source, string.format("Speedhack (%.1f m/s, max: %.1f)", speed, maxSpeed), "SPEEDHACK", telemetry)
        return true
    end
    return false
end
local function checkGodMode(source, telemetry)
    if not Config.Detection.GodMode then return false end
    local data = playerData[source]
    if not data then return false end
    local health = tonumber(telemetry.health) or 200
    local healthDelta = tonumber(telemetry.health_delta) or 0
    if healthDelta > 0 and health >= 200 then
        data.godmode_strikes = (data.godmode_strikes or 0) + 1
    else
        data.godmode_strikes = 0
    end
    if data.godmode_strikes >= 5 then
        logDetection(source, "God Mode (Health never decreases)", "GODMODE", telemetry)
        data.godmode_strikes = 0
        return true
    end
    return false
end
local function checkEventSpam(source, telemetry)
    if not Config.Detection.EventSpam then return false end
    local eps = tonumber(telemetry.events_per_sec) or 0
    if eps > Config.MaxEventsPerSecond then
        logDetection(source, string.format("Event Spam (%d events/sec)", eps), "EVENT_SPAM", telemetry)
        return true
    end
    return false
end
local function sendPlayerReport(source, telemetry, mlVerdict)
    local now = os.time()
    local lastReport = playerReportTimers[source] or 0
    if now - lastReport < Config.PlayerReportInterval then return end
    playerReportTimers[source] = now
    local name = getPlayerName(source)
    local speed = tonumber(telemetry.velocity) or 0
    local zDelta = tonumber(telemetry.z_delta) or 0
    local tpDist = tonumber(telemetry.teleport_dist) or 0
    local headDelta = tonumber(telemetry.heading_delta) or 0
    local health = tonumber(telemetry.health) or 0
    local armor = tonumber(telemetry.armor) or 0
    local nearVeh = tonumber(telemetry.nearby_vehicles) or 0
    local nearPed = tonumber(telemetry.nearby_peds) or 0
    local nearObj = tonumber(telemetry.nearby_objects) or 0
    local eps = tonumber(telemetry.events_per_sec) or 0
    local inVeh = (tonumber(telemetry.is_in_vehicle) or 0) == 1
    local verdictStr = "Awaiting model..."
    local verdictColor = 8421504
    if mlVerdict then
        if mlVerdict.severity == "HIGH" then
            verdictStr = "SUSPICIOUS: " .. (mlVerdict.description or "Unknown")
            verdictColor = 16711680
        elseif mlVerdict.severity == "SAFE" then
            verdictStr = mlVerdict.description or "SAFE"
            verdictColor = 65280
        else
            verdictStr = mlVerdict.description or "Gathering..."
            verdictColor = 16776960
        end
    end
    sendWebhook({{
        title = "Player: " .. name .. " (ID: " .. source .. ")",
        fields = {
            { name = "Speed",         value = string.format("%.1f m/s", speed),  inline = true },
            { name = "Z-Delta",       value = string.format("%.1fm", zDelta),    inline = true },
            { name = "Teleport Dist", value = string.format("%.1fm", tpDist),    inline = true },
            { name = "Heading Delta", value = string.format("%.1f deg", headDelta), inline = true },
            { name = "Health/Armor",  value = string.format("%d / %d", health, armor), inline = true },
            { name = "In Vehicle",    value = inVeh and "Yes" or "No",          inline = true },
            { name = "Nearby",        value = string.format("%d veh, %d ped, %d obj", nearVeh, nearPed, nearObj), inline = true },
            { name = "Events/sec",    value = tostring(eps),                    inline = true },
            { name = "ML Verdict",    value = verdictStr,                       inline = false },
        },
        color = verdictColor,
        footer = { text = "Stockguard Training Observer" },
        timestamp = os.date("!%Y-%m-%dT%H:%M:%SZ"),
    }})
end
local function sendToMLBackend(source, telemetry)
    local url = Config.AuthServerURL .. "/api/v1/inference/live_telemetry"
    local payload = json.encode({
        player_id = tostring(source),
        player_name = getPlayerName(source),
        server_id = GetConvar("sv_hostname", "unknown-server"),
        telemetry = telemetry,
        is_training_mode = true,
    })
    PerformHttpRequest(url, function(statusCode, responseText, headers)
        if statusCode ~= 200 then return end
        local ok, response = pcall(json.decode, responseText)
        if not ok or not response then return end
        sendPlayerReport(source, telemetry, response)
        if response.severity == "HIGH" then
            logDetection(source, "ML: " .. (response.description or "Anomaly"), "ML_DETECTION", telemetry)
            escalateToVision(source)
        end
    end, "POST", payload, {
        ["Content-Type"]  = "application/json",
        ["Authorization"] = "Bearer " .. Config.APIKey,
    })
end
local visionCooldowns = {}
local function escalateToVision(source)
    local now = os.time()
    local lastVision = visionCooldowns[source] or 0
    if now - lastVision < 60 then return end
    visionCooldowns[source] = now
    print(string.format("[STOCKGUARD] ^5VISION^0: Requesting screenshots from %s (ID: %d)",
        getPlayerName(source), source))
    TriggerClientEvent("stockguard:capture_screenshots", source)
end
RegisterNetEvent("stockguard:vision_frames")
AddEventHandler("stockguard:vision_frames", function(frames)
    local source = source
    if not source or source <= 0 then return end
    if not frames or #frames == 0 then return end
    local name = getPlayerName(source)
    print(string.format("[STOCKGUARD] ^5VISION^0: Received %d frames from %s (ID: %d)",
        #frames, name, source))
    local url = Config.AuthServerURL .. "/api/v1/inference/vision"
    local payload = json.encode({
        player_id = tostring(source),
        player_name = name,
        server_id = GetConvar("sv_hostname", "unknown-server"),
        frames = frames,
    })
    PerformHttpRequest(url, function(statusCode, responseText, headers)
        if statusCode ~= 200 then
            print(string.format("[STOCKGUARD] ^1VISION ERROR^0: Server returned %d", statusCode or 0))
            return
        end
        local ok, response = pcall(json.decode, responseText)
        if not ok or not response then return end
        local color = 65280
        if response.severity == "CRITICAL" then color = 16711680 end
        if response.severity == "HIGH" then color = 16744448 end
        sendWebhook({{
            title = "Vision AI Analysis: " .. name .. " (ID: " .. source .. ")",
            description = string.format(
                "**Severity:** %s\n**Result:** %s\n**Frames Analyzed:** %d\n**Processing Time:** %dms",
                response.severity or "UNKNOWN",
                response.description or "No result",
                #frames,
                response.analysis_time_ms or 0
            ),
            color = color,
            footer = { text = "Stockguard Vision AI" },
            timestamp = os.date("!%Y-%m-%dT%H:%M:%SZ"),
        }})
        if response.severity == "CRITICAL" then
            logDetection(source, "VISION: " .. (response.description or "Cheat overlay detected"), "VISION_CRITICAL", nil)
        end
    end, "POST", payload, {
        ["Content-Type"]  = "application/json",
        ["Authorization"] = "Bearer " .. Config.APIKey,
    })
end)
local function updateGlobalAverages(telemetry)
    totalTelemetryFrames = totalTelemetryFrames + 1
    local keys = {"velocity", "z_delta", "teleport_dist", "heading_delta",
                  "events_per_sec", "nearby_total", "health", "armor"}
    for _, key in ipairs(keys) do
        globalSums[key] = (globalSums[key] or 0) + (tonumber(telemetry[key]) or 0)
    end
end
local function getGlobalAverages()
    if totalTelemetryFrames == 0 then return {} end
    local avgs = {}
    for key, sum in pairs(globalSums) do
        avgs[key] = sum / totalTelemetryFrames
    end
    return avgs
end
Citizen.CreateThread(function()
    Citizen.Wait(30000)
    while true do
        local playerCount = 0
        for _ in pairs(playerData) do playerCount = playerCount + 1 end
        local avgs = getGlobalAverages()
        local avgStr = "Not enough data yet."
        if totalTelemetryFrames > 10 then
            avgStr = string.format(
                "Avg Speed: %.1f m/s\n" ..
                "Avg Z-Delta: %.2fm\n" ..
                "Avg Teleport Dist: %.1fm\n" ..
                "Avg Heading Delta: %.1f deg\n" ..
                "Avg Events/sec: %.1f\n" ..
                "Avg Nearby Entities: %.1f\n" ..
                "Avg Health: %.0f\n" ..
                "Avg Armor: %.0f",
                avgs.velocity or 0, avgs.z_delta or 0,
                avgs.teleport_dist or 0, avgs.heading_delta or 0,
                avgs.events_per_sec or 0, avgs.nearby_total or 0,
                avgs.health or 0, avgs.armor or 0
            )
        end
        sendWebhook({{
            title = "Stockguard ML Training Status",
            description = string.format(
                "**Telemetry Frames:** %d\n" ..
                "**Players Monitored:** %d\n" ..
                "**Detections Logged:** %d\n" ..
                "**Mode:** Training Observer (No Bans)\n\n" ..
                "**Average Telemetry:**\n```\n%s\n```",
                totalTelemetryFrames, playerCount, #detectionLog, avgStr
            ),
            color = 3447003,
            footer = { text = "Stockguard Training Observer | Report every 5 min" },
            timestamp = os.date("!%Y-%m-%dT%H:%M:%SZ"),
        }})
        Citizen.Wait(Config.StatusReportInterval * 1000)
    end
end)
RegisterNetEvent("stockguard:telemetry")
AddEventHandler("stockguard:telemetry", function(telemetry)
    local source = source
    if not source or source <= 0 then return end
    if not playerData[source] then
        playerData[source] = {
            godmode_strikes = 0,
            join_time = os.time(),
        }
    end
    updateGlobalAverages(telemetry)
    checkSpeed(source, telemetry)
    checkGodMode(source, telemetry)
    checkEventSpam(source, telemetry)
    sendToMLBackend(source, telemetry)
end)
RegisterNetEvent("stockguard:entity_spike")
AddEventHandler("stockguard:entity_spike", function(data)
    local source = source
    if not source or source <= 0 then return end
    if not Config.Detection.EntitySpawning then return end
    local vDelta = tonumber(data.vehicle_delta) or 0
    local pDelta = tonumber(data.ped_delta) or 0
    local oDelta = tonumber(data.object_delta) or 0
    logDetection(source, string.format(
        "Mass Entity Spawning (Vehicles: +%d, Peds: +%d, Objects: +%d)",
        vDelta, pDelta, oDelta
    ), "ENTITY_SPAWN", nil)
end)
RegisterNetEvent("stockguard:weapon_anomaly")
AddEventHandler("stockguard:weapon_anomaly", function(data)
    local source = source
    if not source or source <= 0 then return end
    if not Config.Detection.WeaponSpawning then return end
    logDetection(source, string.format(
        "Unauthorized Weapon (Hash: %s)", data.weapon_hash or "unknown"
    ), "WEAPON_SPAWN", nil)
end)
RegisterNetEvent("stockguard:honeypot_triggered")
AddEventHandler("stockguard:honeypot_triggered", function(data)
    local source = source
    if not source or source <= 0 then return end
    logDetection(source, data.reason or "Aimbot/ESP locked onto Ghost Entity", "AIMBOT_TRAP", nil)
end)
RegisterNetEvent("stockguard:injection_key")
AddEventHandler("stockguard:injection_key", function(data)
    local source = source
    if not source or source <= 0 then return end
    if not Config.Detection.InjectionDetection then return end
    local key = data.key or "UNKNOWN"
    local strikes = tonumber(data.strikes) or 1
    if strikes == 1 or strikes % 3 == 0 then
        logDetection(source, string.format("Suspicious Key Pressed: %s (Strike: %d)", key, strikes), "INJECTION_KEY", nil)
        escalateToVision(source)
    end
end)
RegisterNetEvent("stockguard:resource_injection")
AddEventHandler("stockguard:resource_injection", function(data)
    local source = source
    if not source or source <= 0 then return end
    if not Config.Detection.InjectionDetection then return end
    local expected = tonumber(data.expected) or 0
    local found = tonumber(data.found) or 0
    logDetection(source, string.format("Client-Side Executor Injected! (Resources jumped from %d to %d)", expected, found), "RESOURCE_INJECTION", nil)
end)
AddEventHandler("playerDropped", function(reason)
    local source = source
    playerData[source] = nil
    playerReportTimers[source] = nil
end)
RegisterCommand("stockguard_log", function(source, args)
    if source ~= 0 and not isAdmin(source) then return end
    print("[STOCKGUARD] === Detection Log (Would-Have-Flagged) ===")
    for i, entry in ipairs(detectionLog) do
        print(string.format("  [%d] %s | %s | %s | %s",
            i, entry.time, entry.player, entry.type, entry.reason))
    end
    print(string.format("[STOCKGUARD] Total would-flag detections: %d", #detectionLog))
end, true)
RegisterCommand("stockguard_status", function(source, args)
    if source ~= 0 and not isAdmin(source) then return end
    local count = 0
    for _ in pairs(playerData) do count = count + 1 end
    local avgs = getGlobalAverages()
    print(string.format("[STOCKGUARD] Players: %d | Frames: %d | Detections: %d",
        count, totalTelemetryFrames, #detectionLog))
    if avgs.velocity then
        print(string.format("[STOCKGUARD] Avg Speed: %.1f | Avg Events/sec: %.1f | Avg Nearby: %.1f",
            avgs.velocity, avgs.events_per_sec or 0, avgs.nearby_total or 0))
    end
end, true)
RegisterCommand("stockguard_averages", function(source, args)
    if source ~= 0 and not isAdmin(source) then return end
    local avgs = getGlobalAverages()
    print("[STOCKGUARD] === Global Averages ===")
    for key, val in pairs(avgs) do
        print(string.format("  %s: %.4f", key, val))
    end
    print(string.format("[STOCKGUARD] Based on %d telemetry frames", totalTelemetryFrames))
end, true)
Citizen.CreateThread(function()
    print("^3[STOCKGUARD]^0 ============================================")
    print("^3[STOCKGUARD]^0   Stockguard Live — TRAINING OBSERVER v1.0")
    print("^3[STOCKGUARD]^0   MODE: Observe Only (NO BANS)")
    print("^3[STOCKGUARD]^0   Discord Logging: ENABLED (Verbose)")
    print("^3[STOCKGUARD]^0   Auth Server: " .. Config.AuthServerURL)
    print("^3[STOCKGUARD]^0 ============================================")
    sendWebhook({{
        title = "Stockguard Training Observer ONLINE",
        description = "**Mode:** Observe Only (No Bans)\n" ..
            "**Server:** " .. GetConvar("sv_hostname", "Unknown") .. "\n" ..
            "**Detections:** Logged to Discord only\n\n" ..
            "All player telemetry will be streamed for ML training.",
        color = 65280,
        footer = { text = "Stockguard Training Observer" },
        timestamp = os.date("!%Y-%m-%dT%H:%M:%SZ"),
    }})
end)