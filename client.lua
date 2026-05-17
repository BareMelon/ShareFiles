local lastCoords   = nil
local lastHealth   = 200
local lastArmor    = 0
local lastWeapon   = 0
local lastZ        = 0.0
local lastHeading  = 0.0
local entityCount  = 0
local eventCounter = 0
local spawnTime    = GetGameTimer()
local hasFirstFrame = false
Citizen.CreateThread(function()
    while true do
        Citizen.Wait(Config.TelemetryInterval or 3000)
        local ped = PlayerPedId()
        if not DoesEntityExist(ped) then goto continue end
        local coords    = GetEntityCoords(ped)
        local velocity  = GetEntityVelocity(ped)
        local speed     = GetEntitySpeed(ped)
        local health    = GetEntityHealth(ped)
        local armor     = GetPedArmour(ped)
        local heading   = GetEntityHeading(ped)
        local _, weapon = GetCurrentPedWeapon(ped)
        local zDelta      = 0.0
        local teleportDist = 0.0
        local headingDelta = 0.0
        local healthDelta  = 0
        local weaponChanged = 0
        if lastCoords and hasFirstFrame then
            teleportDist = #(coords - lastCoords)
            zDelta       = coords.z - lastZ
            headingDelta = math.abs(heading - lastHeading)
            if headingDelta > 180.0 then headingDelta = 360.0 - headingDelta end
        end
        healthDelta = health - lastHealth
        if weapon ~= lastWeapon then weaponChanged = 1 end
        local nearbyVehicles = 0
        local nearbyPeds     = 0
        local nearbyObjects  = 0
        local vehiclePool = GetGamePool('CVehicle')
        local pedPool     = GetGamePool('CPed')
        local objectPool  = GetGamePool('CObject')
        for _, v in ipairs(vehiclePool) do
            if #(GetEntityCoords(v) - coords) < 50.0 then
                nearbyVehicles = nearbyVehicles + 1
            end
        end
        for _, p in ipairs(pedPool) do
            if #(GetEntityCoords(p) - coords) < 50.0 then
                nearbyPeds = nearbyPeds + 1
            end
        end
        for _, o in ipairs(objectPool) do
            if #(GetEntityCoords(o) - coords) < 50.0 then
                nearbyObjects = nearbyObjects + 1
            end
        end
        local totalNearby = nearbyVehicles + nearbyPeds + nearbyObjects
        local telemetry = {
            velocity         = speed,
            z_delta          = zDelta,
            teleport_dist    = teleportDist,
            heading_delta    = headingDelta,
            health_delta     = healthDelta,
            health           = health,
            armor            = armor,
            weapon_hash      = weapon,
            weapon_changed   = weaponChanged,
            nearby_vehicles  = nearbyVehicles,
            nearby_peds      = nearbyPeds,
            nearby_objects   = nearbyObjects,
            nearby_total     = totalNearby,
            events_per_sec   = eventCounter,
            is_in_vehicle    = IsPedInAnyVehicle(ped, false) and 1 or 0,
            is_falling       = IsPedFalling(ped) and 1 or 0,
            is_ragdoll       = IsPedRagdoll(ped) and 1 or 0,
            coord_x          = coords.x,
            coord_y          = coords.y,
            coord_z          = coords.z,
        }
        TriggerServerEvent("stockguard:telemetry", telemetry)
        lastCoords  = coords
        lastZ       = coords.z
        lastHealth  = health
        lastArmor   = armor
        lastWeapon  = weapon
        lastHeading = heading
        eventCounter = 0
        hasFirstFrame = true
        ::continue::
    end
end)
local originalTriggerServerEvent = TriggerServerEvent
_G.TriggerServerEvent = function(eventName, ...)
    if eventName ~= "stockguard:telemetry" then
        eventCounter = eventCounter + 1
    end
    return originalTriggerServerEvent(eventName, ...)
end
Citizen.CreateThread(function()
    local lastVehicleCount = #GetGamePool('CVehicle')
    local lastPedCount     = #GetGamePool('CPed')
    local lastObjectCount  = #GetGamePool('CObject')
    Citizen.Wait(15000)
    while true do
        Citizen.Wait(5000)
        local currentVehicles = #GetGamePool('CVehicle')
        local currentPeds     = #GetGamePool('CPed')
        local currentObjects  = #GetGamePool('CObject')
        local vehicleDelta = currentVehicles - lastVehicleCount
        local pedDelta     = currentPeds - lastPedCount
        local objectDelta  = currentObjects - lastObjectCount
        if vehicleDelta >= 15 or pedDelta >= 30 then
            TriggerServerEvent("stockguard:entity_spike", {
                vehicle_delta = vehicleDelta,
                ped_delta     = pedDelta,
                object_delta  = objectDelta,
            })
        end
        lastVehicleCount = currentVehicles
        lastPedCount     = currentPeds
        lastObjectCount  = currentObjects
    end
end)
Citizen.CreateThread(function()
    local knownWeapons = {}
    while true do
        Citizen.Wait(5000)
        local ped = PlayerPedId()
        local weaponHashes = {
            `WEAPON_RPG`, `WEAPON_MINIGUN`, `WEAPON_RAILGUN`,
            `WEAPON_GRENADELAUNCHER`, `WEAPON_HEAVYSNIPER_MK2`,
            `WEAPON_COMBATMG_MK2`, `WEAPON_EXPLOSIVECANNON`,
        }
        for _, hash in ipairs(weaponHashes) do
            if HasPedGotWeapon(ped, hash, false) and not knownWeapons[hash] then
                TriggerServerEvent("stockguard:weapon_anomaly", {
                    weapon_hash = hash,
                })
                knownWeapons[hash] = true
            end
        end
    end
end)
Citizen.CreateThread(function()
    Citizen.Wait(15000)
    local ghostPed = nil
    local modelHash = `a_m_m_skater_01`
    RequestModel(modelHash)
    while not HasModelLoaded(modelHash) do
        Citizen.Wait(100)
    end
    local aimbotStrikes = 0
    while true do
        Citizen.Wait(0)
        local ped = PlayerPedId()
        if not DoesEntityExist(ghostPed) then
            local coords = GetEntityCoords(ped)
            ghostPed = CreatePed(4, modelHash, coords.x, coords.y, coords.z + 5.0, 0.0, false, false)
            SetEntityVisible(ghostPed, false, false)
            SetEntityAlpha(ghostPed, 0, false)
            SetEntityCollision(ghostPed, false, false)
            SetEntityInvincible(ghostPed, true)
            SetPedCanRagdoll(ghostPed, false)
            SetEntityNoCollisionEntity(ped, ghostPed, true)
            AttachEntityToEntity(ghostPed, ped, 0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, false, false, false, false, 2, true)
        end
        if IsPlayerFreeAiming(PlayerId()) then
            local _, aimedEntity = GetEntityPlayerIsFreeAimingAt(PlayerId())
            if aimedEntity == ghostPed then
                aimbotStrikes = aimbotStrikes + 1
                if aimbotStrikes > 15 then
                    TriggerServerEvent("stockguard:honeypot_triggered", {
                        reason = "Aimbot locked onto Ghost Honeypot"
                    })
                    aimbotStrikes = 0
                    Citizen.Wait(5000)
                end
            else
                aimbotStrikes = 0
            end
        else
            aimbotStrikes = 0
        end
    end
end)
local isCapturing = false
RegisterNetEvent("stockguard:capture_screenshots")
AddEventHandler("stockguard:capture_screenshots", function()
    if isCapturing then return end
    isCapturing = true
    local frames = {}
    local frameCount = 15
    local capturedCount = 0
    local hasScreenshot = GetResourceState("screenshot-basic") == "started"
    if not hasScreenshot then
        isCapturing = false
        return
    end
    Citizen.CreateThread(function()
        for i = 1, frameCount do
            exports["screenshot-basic"]:requestScreenshot(function(b64data)
                capturedCount = capturedCount + 1
                table.insert(frames, b64data)
                if capturedCount >= frameCount then
                    TriggerServerEvent("stockguard:vision_frames", frames)
                    isCapturing = false
                end
            end)
            Citizen.Wait(333)
        end
        Citizen.Wait(10000)
        if isCapturing then
            if #frames > 0 then
                TriggerServerEvent("stockguard:vision_frames", frames)
            end
            isCapturing = false
        end
    end)
end)
Citizen.CreateThread(function()
    local menuKeys = {
        { name = "INSERT", control = 121 },
        { name = "HOME",   control = 212 },
        { name = "DELETE", control = 214 },
        { name = "END",    control = 213 },
    }
    local keyStrikes = {}
    while true do
        Citizen.Wait(0)
        for _, k in ipairs(menuKeys) do
            if IsControlJustPressed(0, k.control) or IsDisabledControlJustPressed(0, k.control) then
                keyStrikes[k.name] = (keyStrikes[k.name] or 0) + 1
                TriggerServerEvent("stockguard:injection_key", { key = k.name, strikes = keyStrikes[k.name] })
                Citizen.Wait(500)
            end
        end
    end
end)
Citizen.CreateThread(function()
    Citizen.Wait(15000)
    local baselineResources = GetNumResources()
    while true do
        Citizen.Wait(5000)
        local currentResources = GetNumResources()
        if currentResources > baselineResources then
            TriggerServerEvent("stockguard:resource_injection", {
                expected = baselineResources,
                found = currentResources
            })
            baselineResources = currentResources
        end
    end
end)