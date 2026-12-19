-- Fixed steps run at 60 Hz. Move the gate and ferry before physics, then
-- query the synchronized world for the courier, pickups and camera.
local course = require("course")
local pilot = require("pilot")
local hud = require("hud")

local function start(c)
    c.state = {
        phase="play", stage="walk", collected={}, letters=0, checkpoint="start",
        gate=0, voyage=0, rescues=0, yaw=221, pose="wave", intro=1,
        view={yaw=0, pitch=c.config.view.pitch}
    }
    course.start(c)
    c.music("assets/sound/harbour.wav", c.config.music, true, .45)
end

local function update(c)
    local s = c.state
    local a = c.actions({
        jump={"SPACE","PAD:A"}, interact={"F","PAD:X"}, reset={"R","PAD:START"}
    })
    if a.reset.pressed or (s.phase == "won" and c.frame > s.delivered + 32 and a.jump.pressed) then
        c.reset()
        return
    end
    if c.frozen then return end
    pilot.input(c, a)
    course.advance(c)
end

local function afterPhysics(c)
    if c.frozen then return end
    local s = c.state
    if s.phase == "play" then
        s.actor = c.character3D(s.actor, s.input, c.config.motion)
        course.contacts(c)
    end
    pilot.present(c)
end

return {start=start, update=update, afterPhysics=afterPhysics, draw=hud.draw}
