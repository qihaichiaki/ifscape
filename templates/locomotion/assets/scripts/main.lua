local camera = require("camera")
local drive = require("drive")
local pose = require("pose")
local overlay = require("overlay")

local function start(c)
    local s = c.state
    s.help, s.stats = true, false
    drive.start(c, s)
    camera.start(c, s)
    pose.start(c, s)
end

local function update(c, dt)
    local s, a = c.state, c.actions(c.config.controls)
    if a.reset.pressed then c.reset(); return end
    if c.frozen then return end
    local pad = c.gamepad()
    if a.help.pressed then s.help = not s.help end
    if a.stats.pressed then s.stats = not s.stats end
    overlay.input(c, s, pad)
    camera.input(c, s, a, pad, dt)
    drive.input(c, s, a, pad)
end

local function afterPhysics(c, dt)
    if c.frozen then return end
    local s = c.state
    local support = drive.step(c, s, dt)
    if s.actor.feet[2] < -4 then c.reset(); return end
    pose.step(c, s, dt, support)
    camera.follow(c, s)
end

return {start=start, update=update, afterPhysics=afterPhysics, draw=overlay.draw}
