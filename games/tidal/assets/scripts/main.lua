local rules = require("rules")

local function publish(s, frame)
    local count = 0
    for i = 1, 5 do
        local id = "lotus" .. i
        local flower = s.entities[id] or {index = i}
        local opened = (s.board & (1 << (i - 1))) ~= 0
        if flower.open ~= opened then flower.changedAt = frame end
        flower.open = opened
        flower.pulse = rules.pulses[i]
        s.entities[id] = flower
        if opened then count = count + 1 end
    end
    s.opened = count
    s.phase = count == 5 and "won" or "playing"
    s.entities.beacon = {lit = count == 5, petals = count}
end

local function begin(ctx, tide)
    local s = ctx.state
    local tides = {ctx.config.opening, 29, 25}
    s.tide, s.board = tide, tides[tide]
    assert(s.board >= 0 and s.board <= 30 and s.board % 1 == 0, "opening must be an integer from 0 to 30")
    s.moves, s.hint, s.last, s.lastPulse = 0, 0, 0, 0
    s.turnAt, s.history, s.entities = ctx.frame, "", {}
    publish(s, ctx.frame)
end

local function start(ctx)
    begin(ctx, 1)
end

-- C++ writes one physical command each step. Keep the puzzle state in the
-- exported JSON table so a different host can explain the same marked frame.
local function update(ctx, dt)
    local s = ctx.state
    local command = s.command
    if command == 0 then return end
    if command == -3 and s.phase == "won" then
        begin(ctx, s.tide % 3 + 1)
        return
    end
    if command == -2 and s.phase == "playing" then
        s.hint = rules.hint(s.board)
        return
    end

    local before = s.board
    if command == -1 and #s.history >= 2 then
        -- Keep the last 32 boards, independent of any change to a pulse rule.
        s.board = tonumber(string.sub(s.history, -2))
        s.history = string.sub(s.history, 1, -3)
        s.moves = s.moves - 1
    elseif command >= 1 and command <= 5 and s.phase == "playing" then
        s.history = string.sub(s.history .. string.format("%02d", before), -64)
        s.board = before ~ rules.pulses[command]
        s.moves = s.moves + 1
    else
        return
    end
    s.last = command
    s.lastPulse = before ~ s.board
    s.turnAt = ctx.frame
    s.hint = 0
    publish(s, ctx.frame)
end

return {start = start, update = update}
