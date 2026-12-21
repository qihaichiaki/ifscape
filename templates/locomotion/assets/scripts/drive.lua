-- Camera-relative input. The character controller owns the world transform.
local rig = require("rig")
local drive = {}

function drive.start(c, s)
    local actor = rig.bind(c)
    local clips = rig.clips
    -- The draw VM sees the snapshot, not this module's cached tables.
    s.bindings = {sprint=#clips>3, jab=rig.config.jab~=nil, fall=rig.config.ragdoll~=nil, left=rig.left}
    if c.config.mantle and c.config.controls.mantle then s.bindings.mantle = actor.properties.mantleSocket end
    s.walkSpeed, s.jogSpeed = clips[2].speed, clips[3].speed
    s.actor = {feet=actor.position}
    s.yaw, s.speed = actor.rotation[2], 0
    s.curvature, s.heading = 0, 0
end

function drive.input(c, s, a, pad)
    local function amount(button) return button.held and 1 or 0 end
    local x = amount(a.right) - amount(a.left) + pad.left[1]
    local z = amount(a.back) - amount(a.forward) + pad.left[2]
    local max = c.config.motion.speed
    local speed = a.walk.held and s.walkSpeed or (a.sprint.held and rig.sprint or s.jogSpeed)
    local scale = math.min(1, speed / math.max(0.001,max)) / math.max(1, math.sqrt(x*x+z*z))
    local yaw = math.rad(s.view.yaw)
    local co, sn = math.cos(yaw), math.sin(yaw)
    s.input = {
        move={(x*co + z*sn)*scale, (z*co - x*sn)*scale},
        jump=a.jump.pressed, jumpHeld=a.jump.held, cancelled=a.cancelled
    }
    s.jab = a.jab.pressed
end

function drive.step(c, s, dt)
    local before = s.actor.feet
    local actor = c.character3D(s.actor, s.input, c.config.motion)
    s.actor = actor
    -- Ride rotating ground. The camera and desired direction stay in world space.
    local support
    local turn = c.config.motion.turnWithSupport and actor.carriedYaw or 0
    if turn ~= 0 or actor.carried[1] ~= 0 or actor.carried[3] ~= 0 then
        s.yaw = (s.yaw + turn) % 360
        support = {from=before, travel=actor.carried, yaw=turn}
    end
    -- Measure accepted travel. Pushing against a wall makes no footstep.
    local x, z = actor.feet[1]-before[1]-actor.carried[1], actor.feet[3]-before[3]-actor.carried[3]
    s.distance = math.sqrt(x*x+z*z)
    s.speed = s.distance / dt
    local curve, heading = 0, 0
    if s.speed > 0.14 then
        local target = math.deg(math.atan(x, z)) -- This model faces +Z.
        local delta = (target - s.yaw + 180) % 360 - 180
        -- At an almost exact reversal, pivot out over the landing foot.
        -- A deliberate diagonal still follows the shorter arc.
        local landing = s.motion == "approach" or (actor.grounded and s.landingAge and s.landingAge <= .12)
        if landing and s.plant and math.abs(delta) > 178 then
            delta = (s.plant < .5 and -1 or 1)*math.abs(delta)
        end
        -- Keep the airborne turn rate at contact, then regain full speed.
        local ground = actor.grounded and math.min(1,(s.landingAge or 1)/.15) or 0
        local turn = (540 + 400*ground)*dt
        local step = math.max(-turn, math.min(turn, delta * 0.32))
        s.yaw = (s.yaw + step) % 360
        -- Bend the stride on a sustained arc. A reversal, a spin on
        -- the platform or a sudden stop should not predict a tiny circle.
        if actor.grounded and s.speed>.4 and math.abs(delta)<19 then
            curve = math.max(-3,math.min(3,math.rad(step)/s.distance))
            heading = delta-step
        end
    end
    local blend = 1-math.exp(-16*dt)
    s.curvature = s.curvature + (curve-s.curvature)*blend
    s.heading = s.heading + (heading-s.heading)*blend
    return support
end

return drive
