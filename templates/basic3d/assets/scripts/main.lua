-- 在 Studio 中编辑场景。在这里添加自己的规则。
local function start(ctx)
    ctx.state = {phase = "ready"}
end

local function update(ctx)
    -- 每秒 60 个模拟步
end

return {start = start, update = update}
