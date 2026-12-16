-- Agy-chan — floating Antigravity assistant with an animated mascot
-- Hyprland Lua config wrapper (hl.*); include from ~/.config/hypr/hyprland.lua:
--   require("config.agy_chan")
-- Adjust the path to agy_chan.py below if cloned elsewhere.

local AGY_CHAN = "python3 " .. (os.getenv("HOME") or "~") .. "/agy-chan/agy_chan.py"

-- Corner mascot: floating, pinned across workspaces, transparent without borders/shadows/blur
hl.window_rule({
    name        = "agy-chan-icon",
    match       = { class = "^agy-chan$", title = "^Agy-chan$" },
    float       = true,
    pin         = true,
    size        = { "10", "10" },
    move        = { "monitor_w-30", "monitor_h-66" },
    border_size = 0,
    rounding    = 0,
    no_shadow   = true,
    no_blur     = true,
})

-- Chat window with the mascot peeking over the top edge
hl.window_rule({
    name        = "agy-chan-chat",
    match       = { class = "^agy-chan$", title = "^Agy-chan Chat$" },
    float           = true,
    pin             = true,
    persistent_size = false,
    size            = { "270", "355" },
    move            = { "monitor_w-271", "monitor_h-501" },
    border_size     = 0,
    rounding        = 0,
    no_shadow       = true,
    no_blur         = true,
})

-- Autostart and SUPER+SHIFT+A hotkey (toggle chat)
hl.on("hyprland.start", function()
    hl.exec_cmd(AGY_CHAN)
end)
hl.bind("SUPER + SHIFT + A", hl.dsp.exec_cmd(AGY_CHAN .. " --toggle"))
