Config = {}
Config.AuthServerURL = "http://YOUR_VPS_IP:5000"
Config.APIKey        = "DEV_KEY"
Config.Action = {
    Mode = "log",
    NotifyAdmins = true,
    DiscordWebhook = "https://discord.com/api/webhooks/1497996724055052461/xKpcRvEvmPUvEnQdRjJ5RA6w99v3yJuBGUv6vGwOfP1PjlbeAMfg8eqCNiHbgxOqLzJr",
}
Config.Detection = {
    EntitySpawning   = true,
    WeaponSpawning   = true,
    ItemInjection    = true,
    Teleportation    = true,
    Speedhack        = true,
    Noclip           = true,
    EventSpam        = true,
    GodMode          = true,
    InjectionDetection = true,
}
Config.MaxSpeed            = 100.0
Config.TeleportDistance    = 200.0
Config.MaxEventsPerSecond  = 15
Config.HealthCheckInterval = 5000
Config.TelemetryInterval   = 5000
Config.VerboseLogging       = true
Config.StatusReportInterval = 300
Config.PlayerReportInterval = 30
Config.AdminBypass = {
    Enabled = true,
    AcePermission = "stockguard.bypass",
}