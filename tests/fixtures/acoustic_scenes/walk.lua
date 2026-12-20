-- All attenuation, ray checks and room transitions live in the scene components.
local function start(c)
    c.state = {x=0, auto=true, phase=0, yaw=0, locked=false, binaural=c.headphones(true)}
end

local function update(c)
    local s = c.state
    if c.pressed("R") then c.reset() return end
    if c.pressed("B") then s.binaural=c.headphones(not s.binaural) end
    local turn=(c.held("E") and 1 or 0)-(c.held("Q") and 1 or 0)
    s.yaw=(s.yaw+turn*math.pi/120)%(2*math.pi)
    if c.pressed("M") and not s.locked then
        c.reverb({gain=0}, .16)
        s.locked = true
    end
    for index, point in ipairs({0, 4.3, 10.5}) do
        if c.pressed(tostring(index)) then
            s.auto, s.x, s.phase, s.yaw = false, point, math.asin(point / 10.5), 0
        end
    end
    local movement = (c.held("D") and 1 or 0) - (c.held("A") and 1 or 0)
    if movement ~= 0 then s.auto = false end
    if c.pressed("SPACE") then s.auto = not s.auto end
    if s.auto then
        s.phase = s.phase + math.pi / (11 * 60)
        s.x = 10.5 * math.sin(s.phase)
    elseif movement ~= 0 then
        s.x = math.min(10.5, math.max(-10.5, s.x + movement * 4 / 60))
        s.phase = math.asin(s.x / 10.5)
        if movement < 0 then s.phase = math.pi - s.phase end
    end
    local t, x = c.time, s.x
    c.set("carrier", {position={7 * math.sin(.58*t - .2), 2.1 + .64*math.sin(1.8*t), -.5},
                      rotation={0, 12*math.cos(1.1*t), -15*math.cos(.58*t)}})
    c.set("bell", {rotation={0, 0, 5*math.sin(t * math.pi * 2 / 3)}})
    local dx,dz,co,si=-x*.43,-7.4,math.cos(s.yaw),math.sin(s.yaw)
    c.camera3D({eye={x, 1.69, 5.6}, target={x+co*dx-si*dz, 1.87, 5.6+si*dx+co*dz}})
end

local function draw(c)
    local s, audio = c.state, c.acousticInfo()
    local names = {hall="回音长廊", niche="侧龛", [""]="海台"}
    local gold, white = "#ffd592", "#fff8ec"
    c.gradient(0, 0, 1024, 145, "#0b1d35b9", "#0b1d3500")
    c.gradient(0, 428, 1024, 148, "#0b1d3500", "#0b1d35f7")
    c.text("回音踏廊", 36, 24, 28, white, "left", 1, 4)
    c.text("THE ECHO WALK", 38, 64, 12, gold, "left", 1, 2.5)
    c.text(s.binaural and "耳机空间声" or "立体声", 512, 31, 16, "#a7efff", "center", 1, 2)
    c.text(names[audio.dominant] or "", 988, 24, 22, white, "right", 1, 2)
    c.text(s.locked and "手动干声" or (s.auto and "漫游中" or "自由聆听"),
           988, 58, 14, gold, "right", 1, 1)
    c.line(344, 493, 680, 493, 1, white, .65)
    c.line(384, 493, 640, 493, 2, gold, .86)
    c.line(545, 493, 617, 493, 2, "#88ecff")
    c.arc(512 + s.x*16, 493, 6, 0, 360, 4, white)
    c.text("A / D  移动      Q / E  转头      空格  漫游      1 / 2 / 3  定点      B  耳机模式      M  关闭混响      R  重开",
           512, 526, 16, white, "center", .95)
end

return {start=start, update=update, draw=draw}
