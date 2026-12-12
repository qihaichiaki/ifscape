local rules = require("rules")
local panel = require("panel")

local function start(ctx)
    local s = ctx.state
    s.phase = "flying"
    s.delivered, s.gold, s.boost, s.flightTicks = 0, 0, 0, 0
    s.last, s.target, s.lastWind, s.route = "", "", "", ""
    s.entities = {
        pilot = {kind = "pilot", name = "飞邮艇", boost = 0, speed = ctx.config.speed,
                 dx = 0, dy = 0, left = false, target = ""}
    }
    for _, id in ipairs(rules.winds) do
        s.entities[id] = {kind = "wind", name = "风环", ready = true, inside = false, uses = 0,
                          cooldown = 0, lastFrame = -1, boostTicks = rules.boostTicks}
    end
    for _, id in ipairs(rules.stops) do
        s.entities[id] = {kind = "station", name = ctx.entity(id).properties.name,
                          delivered = false, gold = false, frame = -1}
    end
end

local function point(ctx, id)
    local position = ctx.entity(id).position
    return position[1], position[2]
end

local function navigate(ctx, s)
    -- Query the actual press location, even if the pointer moved again before this tick.
    for _, id in ipairs(rules.stops) do
        local x, y = point(ctx, id)
        if ctx.clicked(x - 96, y - 91, 192, 203) then s.target = id end
    end
    for _, id in ipairs(rules.winds) do
        local x, y = point(ctx, id)
        if ctx.clicked(x - 54, y - 54, 108, 108) then s.target = id end
    end
end

local function steer(ctx, s, dt)
    local x, y = point(ctx, "pilot")
    local pilot = s.entities.pilot
    local dx, dy = 0, 0
    if ctx.held("RIGHT") or ctx.held("D") then dx = dx + 1 end
    if ctx.held("LEFT") or ctx.held("A") then dx = dx - 1 end
    if ctx.held("UP") or ctx.held("W") then dy = dy - 1 end
    if ctx.held("DOWN") or ctx.held("S") then dy = dy + 1 end

    local stride = ctx.config.speed * dt
    if s.boost > 0 then stride = stride * rules.speedFactor end
    if dx ~= 0 or dy ~= 0 then
        s.target = ""
    else
        navigate(ctx, s)
        if s.target ~= "" then
            local tx, ty = point(ctx, s.target)
            dx, dy = tx - x, ty - y
            local remaining = math.sqrt(dx*dx + dy*dy)
            if remaining <= stride then
                stride, s.target = remaining, ""
            end
        end
    end
    local length = math.sqrt(dx*dx + dy*dy)
    if length > 0 then
        dx, dy = dx / length, dy / length
        if dx ~= 0 then pilot.left = dx < 0 end
    end
    x = math.max(89, math.min(1191, x + dx * stride))
    y = math.max(136, math.min(591, y + dy * stride))
    if length > 0 or s.flightTicks > 0 then s.flightTicks = s.flightTicks + 1 end
    pilot.dx, pilot.dy, pilot.target = dx, dy, s.target
    local tilt = (pilot.left and -1 or 1) * dy * 10 + math.sin(ctx.time * 2.2) * 1.4
    ctx.set("pilot", {position = {x, y, 0}, rotation = {0, 0, tilt}, flipX = pilot.left})
    return x, y
end

local function inside(ctx, id, x, y, radius)
    local u, v = point(ctx, id)
    return (u-x)*(u-x) + (v-y)*(v-y) <= radius*radius
end

local function takeWind(ctx, s, x, y)
    for i, id in ipairs(rules.winds) do
        local ring = s.entities[id]
        ring.cooldown = math.max(0, ring.cooldown - 1)
        local crossed = inside(ctx, id, x, y, rules.windRadius)
        if crossed and not ring.inside and ring.cooldown == 0 then
            s.boost, s.lastWind = rules.boostTicks, id
            ring.cooldown, ring.lastFrame = rules.rechargeTicks, ctx.frame
            ring.uses = ring.uses + 1
            ctx.play("assets/audio/gust.wav", 0.6)
        end
        ring.inside = crossed
        ring.ready = ring.cooldown == 0
        local scale = ring.ready and (1 + math.sin(ctx.time * 3.5 + i) * 0.045) or 0.83
        ctx.set(id, {scale = {scale, scale, 1}, color = ring.ready and "#ffffff" or "#85a7af"})
    end
end

local function deliver(ctx, s, x, y, carried)
    for _, id in ipairs(rules.stops) do
        local stop = s.entities[id]
        if not stop.delivered and inside(ctx, id, x, y, rules.mailRadius) then
            stop.delivered, stop.frame, stop.gold = true, ctx.frame, carried
            s.delivered, s.last, s.boost = s.delivered + 1, id, 0
            if carried then s.gold = s.gold + 1 end
            s.route = s.route == "" and id or (s.route .. "/" .. id)
            if s.delivered == #rules.stops then
                s.phase = "complete"
                s.target, s.entities.pilot.target = "", ""
                ctx.play("assets/audio/finale.wav", 0.68)
            elseif carried then
                ctx.play("assets/audio/gold.wav", 0.65)
            else
                ctx.play("assets/audio/post.wav", 0.65)
            end
            break
        end
    end
end

local function update(ctx, dt)
    local s = ctx.state
    if ctx.pressed("R") or ctx.clicked(1010, 657, 121, 41)
        or (s.phase == "complete" and ctx.clicked(527, 407, 226, 46)) then
        ctx.reset()
        return
    end
    if s.phase == "complete" then return end
    ctx.set("sails", {rotation = {0, 0, (22 + ctx.time * 51) % 360}})
    -- A ring pays out on entry. The following N moves, including the last, can earn gold.
    local carried = s.boost > 0
    local x, y = steer(ctx, s, dt)
    s.boost = math.max(0, s.boost - 1)
    takeWind(ctx, s, x, y)
    deliver(ctx, s, x, y, carried)
    s.entities.pilot.boost = s.boost
    s.entities.pilot.speed = ctx.config.speed * (s.boost > 0 and rules.speedFactor or 1)
end

return {start = start, update = update, draw = function(ctx) panel.draw(ctx, rules) end}
