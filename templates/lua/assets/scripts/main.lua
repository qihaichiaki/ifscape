local rules = require("rules")
local gates = {"first", "second", "third"}

local function start(ctx)
    ctx.state = {phase="ready", score=0, target=ctx.config.target, entities={}}
    for _, id in ipairs(gates) do ctx.state.entities[id] = {points=0} end
end

local function update(ctx)
    if ctx.pressed("R") then ctx.reset() return end
    if not ctx.held("RIGHT") then return end
    local s = ctx.state
    if s.phase == "won" or s.phase == "missed" then return end
    s.phase = "running"
    local x = math.min(1152, ctx.entity("pulse").position[1] + ctx.config.stride)
    ctx.set("pulse", {position={x,360,0}})
    for _, id in ipairs(gates) do
        local gate = s.entities[id]
        if gate.points == 0 and x >= ctx.entity(id).position[1] then
            gate.points = rules.points(ctx.held("SPACE"))
            s.score = s.score + gate.points
            ctx.set(id, {color=gate.points > 1 and "#66edd1" or "#ffb064"})
        end
    end
    if x == 1152 then s.phase = s.score >= s.target and "won" or "missed" end
end

local function draw(ctx)
    local s = ctx.state
    local title = s.phase == "won" and "接力完成" or s.phase == "missed" and "还差一点" or "节拍接力"
    ctx.text(title, 640, 109, 48, "#f5fbff", "center")
    ctx.text(s.score .. "  /  " .. s.target, 640, 193, 28, "#66edd1", "center")
    for _, id in ipairs(gates) do
        local n = s.entities[id].points
        ctx.text(n > 0 and "+" .. n or "?", ctx.entity(id).position[1], 455, 25, "#c4deef", "center")
    end
    ctx.rect(177,564,926,73,"#183449",17)
    ctx.text("按住右方向键前进   ·   过门时按住空格得双分   ·   R 重来",640,586,24,"#f5fbff","center")
end

return {start=start, update=update, draw=draw}
