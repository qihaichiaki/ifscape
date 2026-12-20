local camera = require("camera")
local drive = require("drive")
local pose = require("pose")
local fall = require("fall")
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
    -- Scene replacement happens after this tick's physics callbacks.
    if a.reset.pressed then s.resetting = true; c.reset(); return end
    if c.frozen then return end
    local pad = c.gamepad()
    if a.help.pressed then s.help = not s.help end
    if a.stats.pressed then s.stats = not s.stats end
    if s.bindings.mantle and a.mantle.pressed then
        if s.mantle then
            c.destroy("mantle")
        else
            c.create("mantle", c.config.mantle, {parent="actor", parentNode=s.bindings.mantle})
        end
        s.mantle = not s.mantle
    end
    overlay.input(c, s, pad)
    camera.input(c, s, a, pad, dt)
    drive.input(c, s, a, pad)
    fall.update(c, s, a.fall.pressed, dt)
end

local function afterPhysics(c, dt)
    if c.frozen or c.state.resetting then return end
    local s = c.state
    if s.fall then
        fall.step(c, s, dt)
        camera.follow(c, s)
        return
    end
    local support = drive.step(c, s, dt)
    if s.actor.feet[2] < (c.config.resetBelow or -4) then c.reset(); return end
    pose.step(c, s, dt, support)
    camera.follow(c, s)
end

return {start=start, update=update, afterPhysics=afterPhysics, draw=overlay.draw}
