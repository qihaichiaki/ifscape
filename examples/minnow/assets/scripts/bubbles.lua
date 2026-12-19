local air = {}
local notes = {1, 9/8, 5/4, 3/2, 5/3, 2}
local sin, cos, exp = math.sin, math.cos, math.exp

local function sing(c, p, n, phrase)
    local note = notes[1 + (n + phrase * 2 - 3) % #notes]
    local side = ((n + phrase) % 2 == 0) and 1 or -1
    local x = side * (.62 - n * .047)
    air[#air + 1] = {
        source = p, t = 0, size = .08 + .076 / n, phase = 4 * phrase + n * 2.1,
        span = x, rise = .125 + .034 * n, life = 2.32 - .16 * n, note = note
    }
    c.play("assets/drop.wav", .24, x, note * .93)
end

local function pop(c, p, b, touch)
    if touch then c.state.pops = c.state.pops + 1 end
    c.play("assets/chime.wav", touch and .45 or .18, b.span, b.note)
    for i = 1, 12 do
        local angle = i * 2.4
        local v = {cos(angle) * .28, sin(angle) * .28, sin(i * 1.2) * .23}
        c.emit({in3D = true, position = p, velocity = v, acceleration = {0, -.6, 0},
                life = .39 + i * .015, size = b.size * .23, stretch = .07,
                glow = touch and 5 or 2, color = i % 2 == 0 and "#ffda7c" or "#98eaff"})
    end
end

local function drift(c, dt)
    for i = #air, 1, -1 do
        local b = air[i]
        local p, t = b.source, b.t
        local open = 1 - exp(-t * 2.7)
        local x = p[1] + (b.span + .038 * sin(t * 5 + b.phase)) * open
        local y = p[2] + t * b.rise + (.044 * sin(t * 3 + b.phase) - .08) * open
        local z = p[3] + .22 * (1 - exp(-t * 5))
        local size = b.size * (1 - exp(-t * 11))
        local screen = c.project(x, y, z)
        local dx, dy = c.mouse.x - screen[1], c.mouse.y - screen[2]
        local yaw, radius = c.state.angle, .435 * size
        local edge = c.project(x + radius * cos(yaw), y, z - radius * sin(yaw))
        local inView = screen[3] >= 0 and screen[3] <= 1
        local hit = inView and t > .26 and dx*dx + dy*dy < (math.abs(edge[1] - screen[1]) + 7)^2
        if t > b.life or hit then
            pop(c, {x, y, z}, b, hit)
            table.remove(air, i)
        elseif size > 0 then
            c.emit({in3D = true, position = {x, y, z}, texture = "assets/bubble.png",
                    life = dt * .9, size = size, glow = 1.95})
        end
        b.t = b.t + dt
    end
    c.state.bubbles = #air
end

return {sing = sing, drift = drift}
