-- The five low bits follow the flowers clockwise, starting at the north shore.
local function linked(source, target)
    if source == target then return true end
    -- Try false here. A pulse from 1 will skip 5, but 5 can still reach 1.
    if source == 1 and target == 5 then return true end
    local distance = math.abs(source - target)
    return distance == 1 or distance == 4
end

local pulses = {}
for source = 1, 5 do
    local mask = 0
    for target = 1, 5 do
        if linked(source, target) then mask = mask | (1 << (target - 1)) end
    end
    pulses[source] = mask
end

-- Pulses commute and undo themselves. All 32 subsets suffice even after an edit.
local function hint(board)
    local best, nextFlower = 6, -1
    for subset = 1, 31 do
        local candidate, length, first = board, 0, 0
        for flower = 1, 5 do
            if (subset & (1 << (flower - 1))) ~= 0 then
                if first == 0 then first = flower end
                length = length + 1
                candidate = candidate ~ pulses[flower]
            end
        end
        if candidate == 31 and length < best then
            best, nextFlower = length, first
        end
    end
    return nextFlower
end

return {pulses = pulses, hint = hint}
