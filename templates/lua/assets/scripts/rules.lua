-- Reload after changing a branch. A held space bar affects only the crossing tick.
local function points(charged)
    if charged then return 2 end
    return 1
end

return { points = points }
