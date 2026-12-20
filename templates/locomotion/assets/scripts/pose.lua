-- Owns the mesh pose only. The capsule and camera stay at the physical feet.
local pose = {}
local graph = "assets/actor.graph.json"

local function leg(side)
    -- Contact points measured in this rig's foot and toe frames, in metres.
    return {
        hip="thigh_"..side, knee="calf_"..side, ankle="foot_"..side, toe="ball_"..side,
        heel={0,0.006,0.117}, ball={0,0.181,0.013}, tip={0,0.064,-0.015}, halfWidth=0.049
    }
end
local feet = {leg("l"),leg("r")}

function pose.start(c, s)
    -- Resolve the graph and skeleton before the first input frame.
    local initial = c.animationGraph3D("actor", graph, nil, 0)
    s.phase, s.blendSpeed, s.steps = initial.phase, 0, 0
    s.motion, s.fade, s.rule = initial.state, initial.fadeWeight, ""
    s.jabTime = 1
    s.drop, s.constraints, s.locks = 0, 0, nil
    c.layer3D("actor", 1, {animation="Punch_Jab", root="spine_01", speed=0, loop=false, weight=0})
end

local function upperBody(c, s, dt)
    if s.jab and s.jabTime > 0.7 then s.jabTime = 0 end
    s.jabTime = math.min(1, s.jabTime + dt)
    local strength = math.max(0, math.min(1, s.jabTime/0.09, (0.82-s.jabTime)/0.14))
    c.layer3D("actor", 1, {time=s.jabTime, weight=strength})
end

local function smooth(t)
    t = math.max(0,math.min(1,t))
    return t*t*(3-2*t)
end

local function support(s, frame, offset)
    if frame.state == "rest" then return 0,1 end
    if frame.state ~= "move" then return 0,0 end
    -- The support windows measured by asset gait occupy 40% of a walk
    -- and 13% of a jog. A mixed leg starts lifting well before mid-blend.
    local blend = (s.blendSpeed-s.walkSpeed)/(s.jogSpeed-s.walkSpeed)
    local span = 0.40 - 0.27*smooth(blend/0.24)
    local phase = (frame.phase-offset)%1
    local lock = s.speed >= 0.24 and (1-smooth((phase-span)/0.055)) or 0
    -- Start tilting before touchdown. At rest both feet follow the slope.
    local tail = 0.08 + 0.08*smooth(blend)
    local contact = math.max(1-smooth((phase-span)/tail),smooth((phase-1+tail)/tail))
    local align = 1-smooth(s.speed/s.walkSpeed)*(1-contact)
    return frame.fadeWeight*lock,frame.fadeWeight*align
end

local function grounding(c, s, frame)
    -- Clear last tick's corrections before sampling this tick's authored pose.
    for i=s.constraints,1,-1 do c.constraint3D("actor", i, false) end
    s.constraints = 0
    if not c.config.footIK or not s.actor.grounded then
        s.drop, s.locks = 0, nil
        return
    end
    for i,foot in ipairs(feet) do
        local lock,align = support(s,frame,(i-1)*0.5)
        foot.plant = c.config.footLocks and lock or 0
        foot.align = c.config.footAlignment and align or 0
    end
    if s.locks then
        for _,lock in pairs(s.locks) do
            lock.position[1] = lock.position[1]+s.actor.carried[1]
            lock.position[2] = lock.position[2]+s.actor.carried[3]
        end
    end
    local fit = c.footing3D("actor", feet, {
        drop=s.drop, locks=s.locks, maxDrop=0.09, maxLift=0.26, maxShift=0.21,
        nearPlant=c.config.footLocks and 1 or 0, lockSpeed=2.7, minStance=0.10,
        mask=c.config.motion.mask, slope=c.config.motion.slope
    })
    s.drop, s.constraints, s.locks = fit.drop, #fit.constraints, fit.locks
    local p = s.actor.feet
    if fit.drop > 0 then c.set("actor", {position={p[1],p[2]-fit.drop,p[3]}}) end
    for i, rule in ipairs(fit.constraints) do c.constraint3D("actor", i, rule) end
end

local function sound(c, s, frame)
    local volume = c.config.volume
    if s.actor.landed and c.frame > 1 then
        c.play("assets/sound/step.wav", volume, 0, 0.79)
    elseif s.actor.jumped then
        c.play("assets/sound/step.wav", volume*0.6, 0, 1.18)
    elseif s.actor.grounded and s.speed > 0.24 then
        for _, e in ipairs(frame.events) do
            if e.name=="step" then
                s.steps = s.steps + 1
                s.lastFoot = e.tag
                local pan = e.tag=="ball_l" and -0.09 or 0.09
                local gain = math.min(1, 0.32+s.speed*0.06)
                c.play("assets/sound/step.wav", volume*gain, pan, c.random(0.95,1.06))
            end
        end
    end
end

function pose.step(c, s, dt)
    c.set("actor", {position=s.actor.feet, rotation={0,s.yaw,0}})
    -- Enter the stop before crossing the narrow walk-to-idle speed range.
    -- A reversal briefly brakes in the old direction. Slow analog motion
    -- in the requested direction should keep its walk cycle instead.
    local input, v = s.input.move, s.actor.velocity
    local released = math.abs(input[1])+math.abs(input[2]) < 0.0001
    local reverse = v[1]*input[1]+v[3]*input[2] < -0.0001
    local rest = s.speed < 0.035 or ((released or reverse) and s.speed < 1.12*s.walkSpeed)
    -- Both states sample the same gait. Sync into rest so the final short
    -- travel can still trigger a real step, then start from a planted foot.
    s.blendSpeed = rest and s.speed or math.max(s.speed, s.blendSpeed-48*dt)
    local travel = s.actor.grounded and s.distance or 0
    if s.blendSpeed < 0.035 then s.blendSpeed, travel = 0, 0 end
    local frame = c.animationGraph3D("actor", graph, {
        grounded=s.actor.grounded, rest=rest, speed=s.blendSpeed, travel=travel
    })
    s.motion, s.fade = frame.state, frame.fadeWeight
    if frame.entered and frame.lastTransition then s.rule = frame.lastTransition.rule end
    -- The HUD keeps a stable readout across native and Web math libraries.
    -- Playback retains the graph's full precision and never reads this value.
    s.phase = math.floor(frame.phase*1000000 + 0.5) / 1000000
    s.stride = frame.stride
    upperBody(c, s, dt)
    grounding(c, s, frame)
    sound(c, s, frame)
end

return pose
