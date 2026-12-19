-- Two animated nodes, three live channels. All other shape keys, including
-- blinking, keep following the GLB clips while the player holds a note.
local bubbles = require("bubbles")
local sin, cos, min, max = math.sin, math.cos, math.min, math.max
local function clamp(x, lo, hi) return max(lo, min(hi, x)) end

local function start(c)
    local s = c.state
    s.angle, s.tilt, s.reach = .233, -.075, 1.60
    s.charge, s.calls, s.pops, s.bubbles = 0, 0, 0, 0
    s.answer, s.gaze, s.hint = -1, 0, 1
    s.mx, s.my = c.mouse.x, c.mouse.y
end

local function look(c, dt, s)
    local turn = (c.held("RIGHT") and 1 or 0) - (c.held("LEFT") and 1 or 0)
    local rise = (c.held("UP") and 1 or 0) - (c.held("DOWN") and 1 or 0)
    s.angle = s.angle + turn * dt * 1.71
    s.tilt = clamp(s.tilt + rise * dt, -.34, 1.4)
    s.reach = clamp(s.reach - .085 * c.wheel, 1.06, 2.35)
    if c.pressed("R") then s.angle, s.tilt, s.reach = .233, -.075, 1.60 end
    local d = s.reach * cos(s.tilt)
    c.camera3D({eye = {d * sin(s.angle), max(.07, .66 + s.reach * sin(s.tilt)), d * cos(s.angle) - .02}})

    if s.mx ~= c.mouse.x or s.my ~= c.mouse.y then
        s.mx, s.my, s.tracking = c.mouse.x, c.mouse.y, true
    end
    if s.tracking then
        local direction = clamp((s.mx / c.width - .5) * 3, -1, 1) * cos(s.angle)
        s.gaze = s.gaze + (direction - s.gaze) * .21
        c.morph3D("fish", "Face", "Gaze", s.gaze)
    end
end

local function update(c, dt)
    local s = c.state
    look(c, dt, s)
    local held = c.mouseHeld() or c.held("SPACE")
    if held or s.calls > 0 then s.hint = max(0, s.hint - dt * 3.5) end
    if s.answer >= 0 then
        s.answer = s.answer + dt
        if s.answer < .165 then
            -- Match the peak of the inhalation, then give the keys back.
            local k = s.answer / .165
            c.morph3D("fish", "Face", "Puff", s.charge + (1 - s.charge) * k)
            c.morph3D("fish", "Silk", "Fan", s.charge * (1 - k) + .26 * k)
        elseif s.charge > 0 then
            c.morph3D("fish", "Face", "Puff", false)
            c.morph3D("fish", "Silk", "Fan", false)
            s.charge = 0
        elseif s.answer >= 1.03 or (s.answer >= .765 and held) then
            c.animate("fish", "swim", {fade = .19})
            s.answer = -1
        end
    elseif held then
        s.charge = min(1, s.charge + dt * 1.16)
        c.morph3D("fish", "Face", "Puff", s.charge)
        c.morph3D("fish", "Silk", "Fan", s.charge)
    elseif s.charge > 0 then
        s.calls, s.answer = s.calls + 1, 0
        s.notes, s.sung = 1 + math.floor(s.charge * 4), 0
        c.animate("fish", "answer", {loop = false, time = .30, fade = .12})
    end
end

local function afterPhysics(c, dt)
    local s = c.state
    -- The animation player and the sockets now agree on this tick's pose.
    s.puff = c.morph3D("fish", "Face", "Puff")
    s.call = c.morph3D("fish", "Face", "Call")
    if s.answer >= .37 and s.sung < s.notes and s.answer >= .37 + .075 * s.sung then
        s.sung = s.sung + 1
        bubbles.sing(c, c.socket("fish", "nose").position, s.sung, s.calls)
    end
    bubbles.drift(c, dt)
end

local function draw(c)
    if c.state.hint <= 0 then return end
    local hint = "按住空格吹泡泡     ·     鼠标划过听风铃     ·     方向键环视"
    c.text(hint, 600, 671, 18, "#163852", "center", c.state.hint)
    c.text(hint, 600, 670, 18, "#fff7dc", "center", c.state.hint)
end

return {start = start, update = update, afterPhysics = afterPhysics, draw = draw}
