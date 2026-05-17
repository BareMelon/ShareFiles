local currentResourceName = GetCurrentResourceName()
local localVersion = LoadResourceFile(currentResourceName, "version.txt")
if not localVersion then
    localVersion = "v0.0"
else
    localVersion = localVersion:gsub("%s+", "")
end
Citizen.CreateThread(function()
    Citizen.Wait(2000)
    print("[Stockguard] Checking for updates... (Local Version: " .. localVersion .. ")")
    local checkUrl = Config.AuthServerURL .. "/api/v1/update/check"
    PerformHttpRequest(checkUrl, function(statusCode, responseText, headers)
        if statusCode ~= 200 then
            print("^1[Stockguard Updater] Error checking version! Code: " .. tostring(statusCode) .. "^0")
            return
        end
        local ok, response = pcall(json.decode, responseText)
        if not ok or not response then
            print("^1[Stockguard Updater] Invalid JSON from update server.^0")
            return
        end
        local remoteVersion = response.version
        if remoteVersion and remoteVersion ~= localVersion then
            print("^3[Stockguard] Update found! Downloading version " .. remoteVersion .. "...^0")
            local payloadUrl = Config.AuthServerURL .. "/api/v1/update/payload"
            PerformHttpRequest(payloadUrl, function(code, payloadText, head)
                if code ~= 200 then
                    print("^1[Stockguard Updater] Failed to download payload. Code: " .. tostring(code) .. "^0")
                    return
                end
                local pOk, payloadData = pcall(json.decode, payloadText)
                if not pOk or not payloadData then return end
                if payloadData.client_code and payloadData.server_code then
                    SaveResourceFile(currentResourceName, "client.lua", payloadData.client_code, -1)
                    SaveResourceFile(currentResourceName, "server.lua", payloadData.server_code, -1)
                    SaveResourceFile(currentResourceName, "version.txt", remoteVersion, -1)
                    print("^2[Stockguard] Successfully updated to " .. remoteVersion .. "! Restarting resource...^0")
                    ExecuteCommand("ensure " .. currentResourceName)
                end
            end, "GET", "", { ["Authorization"] = "Bearer " .. Config.APIKey })
        else
            print("^2[Stockguard] Up to date (" .. localVersion .. ").^0")
        end
    end, "GET", "", { ["Authorization"] = "Bearer " .. Config.APIKey })
end)