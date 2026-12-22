-- G / B: simulate the visible skeleton after a hit, then give the
-- controller back a checked standing capsule on the terrace.
local pose = require("pose")
local rig = require("rig")
local fall = {}
local blendTime, playback = 0.6, 1.25

local function clear(c, s)
    for i=s.constraints,1,-1 do c.constraint3D("actor",i,false) end
    s.constraints = 0
end

local function apply(c, s, f)
    local p, d = s.fall.base, f.offset
    c.set("actor",{position={p[1]+d[1],p[2]+d[2],p[3]+d[3]}})
    for i,rule in ipairs(f.constraints) do c.constraint3D("actor",i,rule) end
    s.constraints = #f.constraints
end

local function hit(c, s, dt)
    local visual = c.entity("actor")
    local v = s.actor.velocity or {0,0,0}
    local velocity = {v[1],v[2],v[3]}
    if s.actor.grounded and s.actor.carried then
        for i=1,3 do velocity[i] = v[i]+s.actor.carried[i]/dt end
    end
    -- A thicker back leaves room for the clasp and folds against the floor.
    -- The padding belongs to this rig. Keep other actors' profiles intact.
    local profile, padding = rig.config.ragdoll, rig.config.mantlePadding
    if s.mantle and padding then
        profile = c.readJson(profile)
        profile.mask = padding.mask
        for _,bone in ipairs(profile.bones) do
            for key,value in pairs(padding.bones[bone.node] or {}) do bone[key] = value end
        end
    end
    local ids = c.ragdoll3D("actor",profile,{velocity=velocity})
    local yaw = math.rad(s.yaw)
    c.impulse3D(ids[rig.config.impact],{-55*math.sin(yaw),4,-55*math.cos(yaw)})
    s.fall = {base=visual.position,age=0,quiet=0}
    if rig.config.jab then s.fall.layer = visual.layers[1].weight end
    s.fall.proxies, s.fall.soundAt = {}, 0
    for _,id in pairs(ids) do s.fall.proxies[id]=true end
    s.motion, s.speed, s.fade, s.phase = "fall",0,1,0
    s.actor.grounded, s.actor.floorId = false,nil
    s.locks, s.drop, s.landingAge, s.fallSpeed = nil,0,nil,nil
end

local function smooth(t)
    t = math.max(0,math.min(1,t))
    return t*t*(3-2*t)
end

local function elevation(c, x, y, z)
    local floor = c.raycast({x,y+.65,z},{0,-1,0},1.3,"",c.config.motion.mask)
    return floor and floor.point[2]
end

-- A low recovery must follow the slope under both hands and toes.
-- Sample once over a body length and ease upright as the hips rise.
local function slope(c, p)
    local x,y,z,r = p[1],p[2],p[3],.68
    local function height(a,b) return elevation(c,a,y,b) or y end
    local dx = (height(x+r,z)-height(x-r,z))/(2*r)
    local dz = (height(x,z+r)-height(x,z-r))/(2*r)
    local scale = .46/math.max(.46,math.sqrt(dx*dx+dz*dz))
    return {dx*scale,dz*scale}
end

local function tilt(c, s, weight)
    local f = s.fall
    local x,z = weight*f.slope[1],weight*f.slope[2]
    local rotation = {0,s.yaw,0}
    if x*x+z*z>.000001 then
        local yaw = math.rad(s.yaw)
        local fx,fz = -math.sin(yaw),-math.cos(yaw)
        rotation = c.look3D(f.base,{fx,fx*x+fz*z,fz},{-x,1,-z}).rotation
    end
    c.set("actor",{position=f.base,rotation=rotation})
end

local function impact(c, body)
    if body.age < body.soundAt then return end
    local speed = 0
    -- A hard landing on stairs may be caught by an arm before the torso.
    -- Play only external impacts, excluding contact between two limbs.
    for _,hit in ipairs(c.contacts3D()) do
        if hit.began and hit.points>0 and body.proxies[hit.a]~=body.proxies[hit.b] then
            speed = math.max(speed,hit.closingSpeed)
        end
    end
    if speed>1.8 then
        c.play("assets/sound/step.wav",c.config.volume*math.min(1,speed/4),0,.72)
        body.soundAt = body.age+.2
    end
end

-- Check the entire controller, independently of the visual slope.
-- Try the ideal root first. On a lip, shift onto a stable tread or
-- move back towards the fallen pelvis if a wall blocks that root.
local function place(c, goal, pivot)
    local cfg = c.config.motion
    local top = pivot[2]+.45
    local function stand(x,z)
        local shape = {feet={x,top,z},height=cfg.height,radius=cfg.radius}
        local h = c.sweep3D(shape,{0,-1.6,0},{mask=cfg.mask})
        if not h or h.depth>.001 or h.normal[2]<math.cos(math.rad(cfg.slope)) then return end
        local y = top-h.distance+.002
        local floor = elevation(c,x,y,z)
        if not floor or y-floor>.04 then
            return nil,{x+.26*h.normal[1],z+.26*h.normal[3]}
        end
        local p = {x,y,z}
        if h.normal[2]>.99 then
            local r = cfg.radius*.78
            local function away(dx,dz)
                local near = elevation(c,x+dx,y,z+dz)
                return (not near or math.abs(y-near)>.08) and -1 or 0
            end
            local a = away(r,0)-away(-r,0)
            local b = away(0,r)-away(0,-r)
            if a~=0 or b~=0 then return p,{x+.19*a,z+.19*b} end
        end
        return p
    end
    for i=0,2 do
        local t = i*.5
        local x = goal[1]+t*(pivot[1]-goal[1])
        local z = goal[3]+t*(pivot[3]-goal[3])
        local p,near = stand(x,z)
        local feet = near and stand(near[1],near[2]) or p
        if feet then return feet,p or feet end
    end
end

function fall.update(c, s, pressed, dt)
    if pressed and rig.config.ragdoll and not s.fall then hit(c,s,dt) end
    local body = s.fall
    if not body then return end
    clear(c,s)
    if body.play then return end
    c.set("actor",{position=body.base})
    if not body.fit then
        c.ragdoll3D("actor",{drive=true})
    elseif not body.blend then
        body.blend = 0
        s.yaw = body.fit.yaw
        tilt(c,s,1)
        c.animate("actor",body.fit.clip,{loop=false,fade=blendTime,speed=0})
        s.motion = "rise"
    end
end

local function settle(c, s, body, dt)
    local frame = c.ragdoll3D("actor")
    apply(c,s,frame)
    local p = frame.pivot
    if p[2] < -3 then c.reset(); return end
    body.age = body.age+dt
    impact(c,body)
    body.quiet = frame.speed<.35 and body.quiet+dt or 0
    body.speed, body.gap = frame.speed, frame.separation
    if body.age<.8 or (body.quiet<.12 and (body.age<2.2 or frame.speed>1.5)) then return end
    if body.retry and body.age<body.retry then return end
    local fit = c.ragdoll3D("actor",{align=rig.config.rise})
    local feet,low = place(c,fit.position,p)
    if not feet then body.retry=body.age+.25; return end
    body.retry = nil
    body.fit, body.base, body.feet, body.low = fit, low, feet, low
    body.slope = slope(c,low)
    c.ragdoll3D("actor",{release=true})
    body.proxies = nil
end

function fall.step(c, s, dt)
    local body = s.fall
    if body.play then
        body.play = body.play+dt*playback
        s.phase = math.min(1,body.play/body.fit.duration)
        local upright = smooth((s.phase-.31)/.27)
        local a,b = body.low,body.feet
        body.base = {a[1]+(b[1]-a[1])*upright,a[2]+(b[2]-a[2])*upright,a[3]+(b[3]-a[3])*upright}
        tilt(c,s,1-upright)
        local idle = smooth((s.phase-.84)/.16)
        if idle>0 then c.animate("actor",rig.idle,{weight=idle,time=0,speed=0}) end
        if s.phase>.48 then pose.rise(c,s,body.base,smooth((s.phase-.48)/.24),idle) end
        if body.play>=body.fit.duration then
            s.actor = {feet=body.base,grounded=true}
            s.fall, s.blendSpeed, s.motion = nil,0,"rest"
            s.jabTime = rig.config.jab and rig.config.jab.duration or 0
            s.phase, s.distance = 0,0
            return
        end
    elseif body.blend then
        body.blend = math.min(blendTime,body.blend+dt)
        local t = body.blend/blendTime
        local weight = 1-smooth(t)
        if body.layer then c.layer3D("actor",1,{weight=body.layer*weight}) end
        local frame = c.ragdoll3D("actor",{weight=weight,recovery=body.fit.clip})
        apply(c,s,frame)
        pose.clearance(c,s,smooth(t/.27)*smooth((1-t)/.25))
        if t>=1 then
            body.lifts = nil
            c.ragdoll3D("actor",false)
            c.animate("actor",body.fit.clip,{loop=false,speed=playback,time=0})
            body.play = 0
        end
    else
        settle(c,s,body,dt)
    end
    -- Track the pelvis gently without coupling camera control to its spin.
    local p = c.socket("actor",rig.config.pelvis).position
    local last = s.actor.feet
    s.actor.feet = {last[1]+(p[1]-last[1])*.20,p[2]-rig.config.hipHeight,last[3]+(p[3]-last[3])*.20}
end

return fall
