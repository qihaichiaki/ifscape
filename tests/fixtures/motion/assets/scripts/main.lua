-- A moving tile triggers real sounds on entry, independent of frame rate.
local function start(ctx)
  local visits = ctx.load("progress", {presses = 0})
  ctx.state = {presses = visits.presses, boost = false, gold = 0, entities = {}}
  for _, id in ipairs({"wind1", "wind2"}) do
    ctx.state.entities[id] = {uses = 0, inside = false}
  end
end

local function update(ctx, dt)
  if ctx.pressed("R") then
    ctx.reset()
    return
  end
  local state = ctx.state
  if ctx.pressed("SPACE") then
    state.presses = state.presses + 1
    ctx.save("progress", {presses = state.presses})
  end
  local position = ctx.entity("pilot").position
  local direction = (ctx.held("RIGHT") and 1 or 0) - (ctx.held("LEFT") and 1 or 0)
  local speed = ctx.config.speed * (state.boost and 2 or 1)
  local x = math.max(72, math.min(1208, position[1] + direction * speed * dt))
  ctx.set("pilot", {position = {x, position[2], 0}})
  for _, id in ipairs({"wind1", "wind2"}) do
    local gate = ctx.entity(id).position
    local inside = math.abs(x - gate[1]) <= 48 and math.abs(position[2] - gate[2]) <= 66
    local sensor = state.entities[id]
    if inside and not sensor.inside then
      sensor.uses = sensor.uses + 1
      state.boost = true
      ctx.play("assets/audio/gust.wav", 0.6)
    end
    sensor.inside = inside
  end
  if state.boost and math.abs(x - ctx.entity("goal").position[1]) <= 56 then
    state.boost = false
    state.gold = state.gold + 1
    ctx.play("assets/audio/gold.wav", 0.65)
  end
end

return {start = start, update = update}
