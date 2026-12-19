-- Placement comes from the editable scene. The moving platforms keep their
-- starting transforms and the checks use sensor IDs, not screen coordinates.
local M = {}
local stamps = {"stamp1", "stamp2", "stamp3"}

function M.start(c)
    local s = c.state
    s.home = c.entity("courier").position
    s.actor = {feet=s.home}
    s.gateBase = c.entity("gate").position
    s.quay = c.entity("ferry").position
    s.dock = c.entity("dock").position
    s.target = "stamp1"
    s.origins = {}
    for _, id in ipairs(stamps) do s.origins[id] = c.entity(id).position end
    c.path3D("gulls", {closed=true, points={
        {-7,4.8,-12},{7,5.8,-11},{12,7,-27},{5,5,-37},{-7,5.7,-31},{-12,8,-21}
    }})
end

local function smooth(t)
    return t*t*(3-2*t)
end

function M.advance(c)
    local s, cfg = c.state, c.config.crossing
    if s.rang and s.gate < 1 then
        s.gate = math.min(1, s.gate + 1/cfg.gateTicks)
        local p, lift = s.gateBase, cfg.gateLift*smooth(s.gate)
        c.set("gate", {position={p[1], p[2] + lift, p[3]}})
        c.set("cables", {scale={1,math.max(.04, 3.76-lift),1}})
    end
    if s.stage == "sailing" then
        s.voyage = math.min(1, s.voyage + 1/cfg.ferryTicks)
        local p, t = {}, smooth(s.voyage)
        for i=1,3 do p[i] = s.quay[i] + (s.dock[i]-s.quay[i])*t end
        c.set("ferry", {position=p})
        for side=-1,1,2 do
            c.trail("wake"..side, {p[1]+side*1.83,p[2]-.34,p[3]+1.96}, "#55fbf3", .11, .85, 1.7)
        end
    end
    local wing = c.along3D("gulls", c.worldTime*5, true, 11)
    c.set("wing", {position=wing.position, rotation=wing.rotation})
    for i, id in ipairs(stamps) do
        if not s.collected[id] then
            local p = s.origins[id]
            local beat = c.worldTime*2.3 + i
            c.set(id, {position={p[1],p[2]+.14*math.sin(beat),p[3]}, rotation={0,32*math.cos(beat),0}})
            if s.target == id and c.frame%6 == 0 then
                c.emit({in3D=true, position={p[1]+c.random(-.46,.46),p[2]-.38,p[3]+.2},
                        color="#ffdf8c", endColor="#ffeacb00", size=.083, endSize=0,
                        velocity={.1,1.23,0}, life=.88, glow=1.96})
            end
        end
    end
end

local function sparks(c, p, count)
    for i=1,count do
        local angle = i*2.4
        local color = i % 3 == 0 and "#63ffed" or "#ffcc51"
        local speed = c.random(.6, 2.9)
        c.emit({
            in3D=true, position=p, velocity={speed*math.cos(angle), c.random(.1, 4), speed*math.sin(angle)},
            acceleration={0,-5,0}, color=color, endColor="#ffe18500", size=.13, endSize=.02,
            life=c.random(.49, .92), glow=2.1, stretch=.04
        })
    end
end

local function collect(c, id)
    local s = c.state
    s.collected[id] = c.frame
    s.letters = s.letters + 1
    c.set(id, {visible=false})
    c.play("assets/sound/letter.wav", .38, 0, ({1, 1.26, 1.5})[s.letters])
    sparks(c, c.entity(id).position, 20)
    c.post("collected", {id=id, total=s.letters})
end

local function scatterLetters(c)
    local box = c.entity("postbox").position
    for i=1,14 do
        local angle = i*2.4
        c.emit({
            in3D=true, model="assets/models/paper.glb", position={box[1], box[2]+2, box[3]},
            velocity={3*math.cos(angle), c.random(2.3, 4.8), 3*math.sin(angle)},
            acceleration={0,-5,0}, drag=.65, angles={0,i*24,0},
            angularVelocity={140,i*21,77}, life=c.random(1.62,2.19), size=.36, endSize=0, endColor="#fff7ed"
        })
    end
end

local function rescue(c)
    local s = c.state
    local p = s.checkpoint == "start" and s.home or c.entity(s.checkpoint).position
    if s.checkpoint ~= "harbourSpawn" then
        s.voyage = 0
        c.set("ferry", {position=s.quay})
    end
    s.rescues, s.rescued = s.rescues + 1, c.frame
    s.mustRelease = true
    s.actor = c.character3D({feet=p}, {move={0,0}}, c.config.motion)
    s.yaw, s.view = 0, {yaw=0, pitch=c.config.view.pitch}
    c.play("assets/sound/drop.wav", .24)
    c.post("rescued", s.checkpoint)
end

local function near(c, id)
    local p, q = c.state.actor.feet, c.entity(id).position
    return math.abs(p[2]-q[2]) < .6 and (p[1]-q[1])^2 + (p[3]-q[3])^2 < 2.53^2
end

local function progress(c)
    local s = c.state
    local floor = s.actor.floorId
    s.near = false
    if not s.collected.stamp1 then
        if floor == "island" then return "return", "stamp1" end
        return "walk", "stamp1"
    end
    if floor == "runway" then s.checkpoint = "runway" end
    if floor == "island" then s.checkpoint = "islandSpawn" end
    if floor == "harbour" then s.checkpoint = "harbourSpawn" end
    if not s.rang then
        if s.checkpoint ~= "islandSpawn" then return "jump" end
        s.near = near(c, "bell")
        if not (s.near and s.use) then return "bell", "bell" end
        s.rang = c.frame
        c.play("assets/sound/signal.wav", .42)
        c.set("bell", {emissive=.09})
        c.post("gateOpened")
    end
    if not s.collected.stamp2 then return "gate", "stamp2" end
    if s.voyage < 1 then
        if s.stage == "sailing" and s.voyage > 0 then return "sailing" end
        if floor ~= "ferry" or not near(c, "ferry") or s.actor.feet[3] > s.quay[3]+.94 then
            return "board", "ferry"
        end
        c.play("assets/sound/signal.wav", .31, 0, 1.5)
        c.post("departed")
        return "sailing"
    end
    if not s.collected.stamp3 then return "shore", "stamp3" end
    s.near = floor == "harbour" and near(c, "postbox") and s.actor.feet[3] >= c.entity("postbox").position[3]
    if not (s.near and s.use) then return "deliver", "postbox" end
    s.phase, s.delivered = "won", c.frame
    c.play("assets/sound/arrival.wav", .53)
    c.post("delivered", {letters=s.letters, rescues=s.rescues})
    local p = s.actor.feet
    sparks(c, {p[1],p[2]+1,p[3]}, 62)
    scatterLetters(c)
    return "won"
end

function M.contacts(c)
    local s = c.state
    if s.actor.stuck or s.actor.feet[2] < c.config.crossing.rescueY then rescue(c) end
    for _, id in ipairs(s.actor.sensors) do
        if s.origins[id] and not s.collected[id] then collect(c, id) end
    end
    s.stage, s.target = progress(c)
end

return M
