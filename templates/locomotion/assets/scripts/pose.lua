-- Owns the mesh pose only. The capsule and camera stay at the physical feet.
local rig = require("rig")
local pose = {}
local feet, jab

function pose.start(c, s)
    -- Resolve the graph and skeleton before the first input frame.
    feet, jab = rig.config.feet, rig.config.jab
    local initial = c.animationGraph3D("actor", rig.config.graph, nil, 0)
    s.phase, s.blendSpeed, s.steps = initial.phase, 0, 0
    s.motion, s.fade, s.rule = initial.state, initial.fadeWeight, ""
    s.jabTime = jab and jab.duration or 0
    s.drop, s.constraints, s.locks = nil, 0, nil
    s.plant, s.landingAge, s.fallSpeed = nil, nil, nil
    s.lastBase, s.lastNormal, s.lag, s.residual = nil, nil, nil, nil
    if jab then
        c.layer3D("actor", 1, {animation=jab.clip, root=jab.root, speed=0, loop=false, weight=0})
    end
end

local function upperBody(c, s, dt)
    if not jab then return end
    if s.jab and s.jabTime > jab.duration*0.85 then s.jabTime = 0 end
    s.jabTime = math.min(jab.duration, s.jabTime + dt)
    local strength = math.max(0, math.min(1, s.jabTime/0.09, (jab.duration-s.jabTime)/0.14))
    c.layer3D("actor", 1, {time=s.jabTime, weight=strength})
end

local function smooth(t)
    t = math.max(0,math.min(1,t))
    return t*t*(3-2*t)
end

-- Preserve the measured contact phase through the first six landing
-- steps, including on a grade. Ease in gait smoothing after the impact.
local function settled(s)
    return smooth(((s.landingAge or 1)-.10)/.12)
end

local function supportSpan(speed, side)
    -- Pick this foot's contact in synchronized phase. When mixing two
    -- cycles the one that lifts earlier can break support before mid-blend.
    local windows = rig.config.support
    local span = windows[1][side]
    for i=2,#windows do
        local lo, hi = rig.clips[i].speed, rig.clips[i+1].speed
        if speed <= lo then break end
        local t = (speed-lo)/(hi-lo)
        local nextSpan = windows[i][side]
        local active = nextSpan < span and smooth(t/0.24) or smooth((t-0.76)/0.24)
        span = span + (nextSpan-span)*active
    end
    return span
end

local function support(s, frame, side)
    if frame.state == "rest" then return 0,1,0 end
    if frame.state ~= "move" and frame.state ~= "approach" then return 0,0,0 end
    local span = supportSpan(s.blendSpeed, side)
    local blend = (s.blendSpeed-s.walkSpeed)/(s.jogSpeed-s.walkSpeed)
    local phase = (frame.phase-(side-1)*0.5)%1
    -- Leave room for a swinging toe to pass under the hip, including
    -- the last airborne steps blending into a run. Keep support at zero gap.
    local moving = smooth(s.speed/s.walkSpeed)*frame.fadeWeight
    local swing = smooth((phase-span)/0.15)*smooth((1-phase)/0.17)*moving
    -- Restore the authored heel strike before lowering the swinging shoe.
    local curl = swing*smooth((0.82-phase)/0.19)
    if frame.state == "approach" then return 0,0,swing,curl end
    local lock = s.speed >= 0.24 and (1-smooth((phase-span)/0.055)) or 0
    -- Start tilting before touchdown. At rest both feet follow the slope.
    local tail = 0.08 + 0.08*smooth(blend)
    local contact = math.max(1-smooth((phase-span)/tail),smooth((phase-1+tail)/tail))
    local align = 1-smooth(s.speed/s.walkSpeed)*(1-contact)
    -- At speed a heel can brush the ground before its marker, or a toe
    -- can drag after release. Leave the whole stance window untouched.
    local edge = math.max(0,math.min(1,math.min(phase-span,1-phase)/.065))
    local gap = math.min(.04,.012+.0032*s.speed)*moving*edge*(2-edge)
    return frame.fadeWeight*lock,frame.fadeWeight*align,swing,curl,gap
end

-- A short shin cannot always clear a long boot by flexing the knee.
-- Rotate toward the instep before sampling and solving the raised sole.
local function swingFoot(c, s, foot, weight, curl, gap)
    local lift = rig.config.swing
    foot.clearance = gap or 0
    if not lift or weight<=0 then return end
    foot.clearance = math.max(foot.clearance,weight*lift.clearance)
    if curl<=0 then return end
    local function bend(node, degrees)
        if not node or degrees==0 then return end
        s.constraints = s.constraints+1
        c.constraint3D("actor",s.constraints,{type="rotate",node=node,target={-degrees*curl,0,0}})
    end
    bend(foot.toe,lift.toe)
    bend(foot.ankle,lift.ankle)
end

-- Crossing a sharp lip can change the requested foot height by a whole
-- riser in one tick. Limit only the correction, retaining authored speed.
local function cushion(c, body, rules)
    body.lifts = body.lifts or {}
    for _,foot in ipairs(feet) do
        local node,reach = foot.ankle
        for _,rule in ipairs(rules) do
            if rule.node==node and rule.type=="reach" then reach=rule end
        end
        local p = c.localPoint("actor",c.socket("actor",node).position)
        local y = reach and reach.target[2]-p[2] or 0
        local last = body.lifts[node] or y
        local lift = math.max(last-.035,math.min(last+.045,y))
        if reach then
            reach.target[2] = p[2]+lift
        elseif lift~=0 then
            rules[#rules+1] = {type="reach",node=node,target={p[1],p[2]+lift,p[3]}}
        end
        body.lifts[node] = lift
    end
end

local function grounding(c, s, frame, platform, dip, late, feetAt, weight)
    -- Clear last tick's corrections before sampling this tick's authored pose.
    for i=s.constraints,1,-1 do c.constraint3D("actor", i, false) end
    s.constraints = 0
    local air = not s.actor.grounded and not feetAt
    if not feet or not c.config.footIK or (air and frame.state ~= "approach" and not late and not s.locks) then
        s.drop, s.locks = 0, nil
        return
    end
    for i,foot in ipairs(feet) do
        local lock,align,swing,curl,gap = support(s,frame,i)
        foot.plant = c.config.footLocks and lock or 0
        foot.align = c.config.footAlignment and align or 0
        swingFoot(c,s,foot,swing,curl,gap)
    end
    -- Keep the probe band above a rising step even while the visual root
    -- catches up. Allow full leg extension just before and during landing.
    local lag = feetAt and 0 or s.lag
    local extra = math.max(0,lag)
    local running = math.min(smooth(s.speed/s.walkSpeed),settled(s))
    local softness = (air or feetAt) and .001 or .001+.007*running
    -- On the first landing tick let the pelvis finish its descent over
    -- the lower side of a slope. The regular step filter resumes next tick.
    local dropSpeed = lag<-.001 and 3 or 1.5
    if s.actor.landed then dropSpeed = math.max(dropSpeed,math.min(6.5,s.fallSpeed or 0)) end
    local arc
    if not feetAt and not air and math.abs(s.curvature or 0)>.005 then
        arc = {curvature=s.curvature, heading=s.heading}
    end
    -- A foot hanging over the next stair may use the full recovery drop.
    -- Return to the normal standing limit with the same blend as the pose.
    local maxDrop = .115
    if feetAt then maxDrop = .20 + (maxDrop-.20)*frame.idle end
    local fit = c.footing3D("actor", feet, {
        arc=arc,
        drop=s.drop, locks=s.locks, support=platform, velocity=not feetAt and s.actor.velocity or nil,
        above=.34+extra, maxLift=math.max(.26,c.config.motion.stepHeight or 0)+extra,
        dropSpeed=dropSpeed, softness=softness,
        -- While airborne, clear high treads without anchoring or pulling
        -- the sole down. The authored Jump_Loop toe hangs below its root.
        floorOffset=late and -0.14 or (air and -0.05 or 0), below=air and 0 or 0.42,
        maxDrop=air and 0 or maxDrop, maxShift=.21, airborne=air,
        nearPlant=not feetAt and c.config.footLocks and 1 or 0, lockSpeed=2.7, minStance=0.10,
        mask=c.config.motion.mask, slope=c.config.motion.slope
    })
    if feetAt then cushion(c,s.fall,fit.constraints) end
    local offset = s.constraints
    s.drop, s.constraints, s.locks = fit.placed and fit.drop or nil, offset+#fit.constraints, fit.locks
    local p = feetAt or s.actor.feet
    if fit.drop > 0 then c.set("actor", {position={p[1],p[2]-fit.drop*(weight or 1)-dip,p[3]}}) end
    for i, rule in ipairs(fit.constraints) do
        if weight then rule.weight = weight end
        c.constraint3D("actor", offset+i, rule)
    end
end

-- A foot may sweep over the next stair while the body is still lying
-- down. These two extra reaches only lift the ankle across an obstacle.
function pose.clearance(c, s, weight)
    -- An imported rig with separate hand proxies can use fifteen slots.
    if not feet or not c.config.footIK or s.constraints+2>16 then return end
    for _,foot in ipairs(feet) do foot.plant,foot.align,foot.clearance = 0,0,0 end
    local fit = c.footing3D("actor", feet, {
        maxLift=.23, maxDrop=0, floorOffset=-.6, above=1.4, below=.2,
        mask=c.config.motion.mask, slope=c.config.motion.slope
    })
    cushion(c,s.fall,fit.constraints)
    for _,rule in ipairs(fit.constraints) do
        rule.weight = weight
        s.constraints = s.constraints+1
        c.constraint3D("actor",s.constraints,rule)
    end
end

function pose.rise(c, s, feetAt, weight, idle)
    s.lastBase, s.lastNormal, s.lag, s.residual = nil, nil, nil, nil
    grounding(c,s,{state="rest",idle=idle},nil,0,false,feetAt,weight)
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
                local pan = e.tag==rig.left and -0.09 or 0.09
                local gain = math.min(1, 0.32+s.speed*0.06)
                c.play("assets/sound/step.wav", volume*gain, pan, c.random(0.95,1.06))
            end
        end
    end
end

-- Cast the controller's lower sphere along the last part of the arc.
-- A wall or a late hit can still need toe clearance, without enough
-- time to blend a full step. Only the controller confirms contact.
local function approach(c, s, dt)
    local a, cfg = s.actor, c.config.motion
    local p, v = a.feet, a.velocity
    local lead = 0.12
    if a.grounded or v[2] >= 0.5*cfg.gravity*(lead+dt) then return end
    if s.motion ~= "air" and s.motion ~= "approach" then return end
    local dx, dz = v[1]*lead, v[3]*lead
    local dy = (v[2] - 0.5*cfg.gravity*(lead+dt))*lead - 0.006
    local ball = {center={p[1],p[2]+cfg.radius,p[3]}, radius=cfg.radius}
    local hit = c.sweep3D(ball, {dx,dy,dz}, {mask=cfg.mask})
    if not hit then return end
    local steps = math.ceil(hit.distance*lead / (math.sqrt(dx*dx+dy*dy+dz*dz)*dt))
    if hit.normal[2] < math.cos(math.rad(cfg.slope)) or (steps < 4 and s.motion ~= "approach") then
        return nil, true
    end
    return steps
end

-- Let the knees absorb impact before the feet are solved. The gameplay
-- capsule, camera and jump buffer stay on the controller timeline.
local function impact(c, s, dt)
    if not s.actor.grounded then
        s.fallSpeed, s.landingAge = math.max(0,-s.actor.velocity[2]), 0
    elseif s.landingAge and s.landingAge < 0.28 then
        local t = s.landingAge
        s.landingAge = t + dt
        if feet and c.config.footIK then return 0.72*math.min(6.5,s.fallSpeed)*t*math.exp(-36*t) end
    else
        s.fallSpeed, s.landingAge = nil, nil
    end
    return 0
end

local function landingPhase(s)
    -- Choose the lead foot of the dominant gait. During the walk-to-run
    -- blend a shorter stance can expire before the walk's mid-step pose.
    local landing = rig.config.landing
    if s.speed > (s.walkSpeed+s.jogSpeed)*.5 then return landing[2] end
    if not feet then return landing[1] end
    local phase = landing[1]%1
    local side = phase < .5 and 1 or 2
    local start = (side-1)*.5
    return math.min(phase, start+supportSpan(s.speed,side)*2/3)
end

-- A direction change can brake through zero for a tick. Keep the current
-- stride shape up to walking speed while turning, without inventing travel.
local function turningStride(c, s, input)
    if s.blendSpeed < .035 or s.speed >= 1.12*s.walkSpeed or s.actor.wallId ~= "" or s.actor.stuck then return 0 end
    local yaw = math.rad(s.yaw)
    local length = math.sqrt(input[1]^2+input[2]^2)
    local along = input[1]*math.sin(yaw)+input[2]*math.cos(yaw)
    if along >= math.sqrt(.5)*length then return 0 end
    return math.min(length*c.config.motion.speed, s.walkSpeed, s.blendSpeed)
end

function pose.step(c, s, dt, platform)
    local p, dip = s.actor.feet, impact(c, s, dt)
    -- Ease a step over several ticks without delaying platform travel or
    -- changing the capsule, jump arc or landing time.
    -- Travel on a sustained incline already belongs to the surface. Do
    -- not accumulate height lag or correct the speed measured along it.
    local n, prev = s.actor.floorNormal, s.lastNormal
    local grade = prev and n[2]<.9999 and n[1]*prev[1]+n[2]*prev[2]+n[3]*prev[3]>.99995
    local lag = 0
    if feet and c.config.footIK and s.actor.grounded and not s.actor.landed and s.lastBase then
        local climb = grade and 0 or p[2]-s.lastBase-s.actor.carried[2]
        lag = math.max(-.10,math.min(.10,(climb+s.lag)*.5))*settled(s)
    end
    s.lastBase, s.lastNormal, s.lag = p[2], s.actor.grounded and n or nil, lag
    dip = dip+lag
    c.set("actor", {position={p[1],p[2]-dip,p[3]}, rotation={0,s.yaw,0}})
    -- Enter the stop before crossing the narrow walk-to-idle speed range.
    local input, v = s.input.move, s.actor.velocity
    local released = math.abs(input[1])+math.abs(input[2]) < 0.0001
    local reverse = v[1]*input[1]+v[3]*input[2] < -0.0001
    local keep = released and 0 or turningStride(c, s, input)
    local rest = keep < .035 and (s.speed < .035 or ((released or reverse) and s.speed < 1.12*s.walkSpeed))
    -- Both states sample the same gait. Sync into rest so the final short
    -- travel can still trigger a real step, then start from a planted foot.
    -- A stair lip briefly shortens one step without slowing the controller.
    -- Filter that difference only. Input acceleration remains immediate
    -- and the phase clock below still consumes actual distance.
    local velocity = math.sqrt(v[1]*v[1]+v[3]*v[3])
    local residual = s.speed-velocity
    if s.actor.grounded and not s.actor.landed and not rest and not grade then
        residual = residual + .72*settled(s)*((s.residual or 0)-residual)
    end
    s.residual = residual
    s.blendSpeed = rest and s.speed or math.max(keep, velocity+residual, s.blendSpeed-48*dt)
    local travel = s.actor.grounded and s.distance or 0
    local lead, late = approach(c, s, dt)
    -- Keep the same lead leg through a brief stop and restart on impact.
    local plant = s.landingAge and s.landingAge <= 0.12 and s.plant or 0
    local seek = 1
    if lead then
        plant, travel = s.plant, s.distance
        if s.motion == "air" then
            plant = landingPhase(s)
            -- Back up once from the contact by the expected travel.
            -- The preview advances on actual distance from then on.
            travel, seek = s.distance*lead, -1
        end
    elseif s.motion == "approach" and s.actor.grounded then
        -- Enter on the chosen support phase. The landing sound owns this step.
        plant, travel = s.plant, 0
        rest = keep < .035 and s.speed < .035
    end
    s.plant = plant
    if s.blendSpeed < 0.035 then s.blendSpeed, travel = 0, 0 end
    local frame = c.animationGraph3D("actor", rig.config.graph, {
        grounded=s.actor.grounded, rest=rest, speed=s.blendSpeed, travel=travel,
        approach=lead~=nil, plant=plant, seek=seek
    })
    s.motion, s.fade = frame.state, frame.fadeWeight
    if frame.entered and frame.lastTransition then s.rule = frame.lastTransition.rule end
    -- The HUD keeps a stable readout across native and Web math libraries.
    -- Playback retains the graph's full precision and never reads this value.
    s.phase = math.floor(frame.phase*1000000 + 0.5) / 1000000
    s.stride = frame.stride
    upperBody(c, s, dt)
    grounding(c, s, frame, platform, dip, late)
    sound(c, s, frame)
end

return pose
