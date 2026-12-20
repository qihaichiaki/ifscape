-- Pair two non-looping animation profiles on their shared event without
-- changing either clip's speed. The shorter lead-in holds its first pose.
local handoff = {}

local function track(c, role, event)
    local path = role.motion
    local profile = c.readJson(path)
    assert(profile.loop==false and type(profile.clips)=="table" and #profile.clips==1,
           path.." needs one non-looping clip")
    local mark
    for _, e in ipairs(profile.events or {}) do
        if e.name==event then
            assert(not mark and type(e.phase)=="number" and e.phase>0 and e.phase<1,
                   path.." needs one interior "..event.." event")
            assert((e.minSpeed or 0)==0, path.." needs an unconditional "..event.." event")
            mark=e.phase
        end
    end
    assert(mark, path.." needs a "..event.." event")
    local id=role.grip.actor
    local f=c.animation3D(id,path,{phase=mark,seconds=0})
    assert(not f.hasRootMotion, path.." needs an in-place clip")
    local pose=c.entity(id) -- capture the mapped time, including any clip sync
    c.animation3D(id,path,{seconds=0})
    return {grip=role.grip, motion=path, phase=mark, duration=f.duration,
            clip=pose.animation, time=pose.time}
end

function handoff.begin(c, giver, receiver, event)
    assert(giver.grip.actor~=receiver.grip.actor,"handoff needs two different actors")
    local a,b=track(c,giver,event),track(c,receiver,event)
    return {first=a, second=b, time=-math.max(a.phase*a.duration,b.phase*b.duration),
            finish=math.max((1-a.phase)*a.duration,(1-b.phase)*b.duration)}
end

local function sample(c,t,seconds)
    local p=math.max(0,math.min(1,t.phase+seconds/t.duration))
    c.animation3D(t.grip.actor,t.motion,{phase=p,seconds=0})
end

-- Call once per fixed step. The clock is relative to contact (time zero).
-- Seek both poses without firing the same gameplay event twice.
function handoff.advance(c, s, dt)
    assert(dt>=0)
    if c.frozen then dt=0 end
    local before=s.time
    s.time=math.min(s.finish,before+dt)
    if math.abs(s.time)<1e-6 then s.time=0 end
    s.crossed=before<0 and s.time>=0
    sample(c,s.first,s.time)
    sample(c,s.second,s.time)
    return s.time>=s.finish
end

local function smooth(u)
    u=math.max(0,math.min(1,u))
    return u*u*(3-2*u)
end

-- Optional. Reserve one layer per actor, before any finger poses. Keep
-- the two wrists steady in model space as ownership changes hands.
function handoff.steady(c,s,firstSlot,secondSlot)
    local w=smooth((.30-math.abs(s.time))/.20)
    local function wrist(t,slot)
        c.layer3D(t.grip.actor,slot,{root=t.grip.node,animation=t.clip,time=t.time,
            speed=0,loop=false,weight=w,modelSpaceRotation=true})
    end
    wrist(s.first,firstSlot)
    wrist(s.second,secondSlot)
end

-- After ground correction, pass the next free constraint slot on each
-- actor. Remove these constraints with the other pose edits next tick.
function handoff.fit(c,s,firstSlot,secondSlot,softness)
    local w=smooth((.31-math.abs(s.time))/.25)
    if w<=0 then return end
    local a,b=s.first.grip,s.second.grip
    local p=c.contactPair3D(a,b,{weight=w,softness=softness or .048,bias=smooth(.5+s.time/.62)})
    c.constraint3D(a.actor,firstSlot,p.first)
    c.constraint3D(b.actor,secondSlot,p.second)
    return p
end

local function socket(grip)
    return grip.point and grip.point~="" and grip.point or grip.node
end

-- Call only after gameplay authorizes the transfer. The actual item
-- center must be at the fitted point. Preserve its world transform.
function handoff.transfer(c,s,item,fit)
    if not s.crossed or s.transferred or not fit or fit.limited or fit.first.weight<1 then return false end
    local a,b=s.first.grip,s.second.grip
    local prop=c.entity(item)
    if not prop or prop.parent~=a.actor or prop.parentNode~=socket(a) then return false end
    local center=c.worldPoint(item,{0,0,0})
    for i=1,3 do
        if math.abs(center[i]-fit.center[i])>.001 then return false end
    end
    c.attach3D(item,b.actor,socket(b))
    s.transferred=true
    return true
end

return handoff
