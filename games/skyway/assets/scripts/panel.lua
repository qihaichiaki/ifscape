-- Only draw commands live here. Animation derives from the frame being inspected.
local navy, teal, cream, gold = "#173b50", "#24636a", "#fff8dc", "#ffca62"
local art = "assets/images/"

local function image(ctx, name, x, y, size, angle, alpha)
    ctx.image(art .. name .. ".png", x - size/2, y - size/2, size, size,
              "#ffffff", angle or 0, alpha or 1)
end

local function point(ctx, id)
    local p = ctx.entity(id).position
    return p[1], p[2]
end

local function top(ctx, s)
    ctx.image(art .. "ticket.png", 327, 12, 626, 80)
    ctx.text("云笺驿站", 504, 34, 31, navy, "center")
    ctx.text("已投递", 603, 39, 20, teal)
    ctx.text(string.format("%d / 3", s.delivered), 704, 34, 27, navy, "center")
    image(ctx, "gold", 784, 51, 34, 9)
    ctx.text("金戳", 809, 39, 20, teal)
    ctx.text(string.format("%d / 3", s.gold), 890, 34, 27, navy, "center")
end

local function guidance(ctx, s)
    local message = "靠近驿站送信，乘风送达可盖金戳"
    local last = s.entities[s.last]
    if s.boost > 0 then
        message = string.format("顺风加速  %.1f 秒    趁风抵达，赢取金戳", s.boost / 60)
    elseif last and ctx.frame - last.frame < 96 then
        message = last.name .. (last.gold and " · 乘风送达，收下金戳！" or " · 已送达，收到回信！")
    elseif s.delivered == 2 then
        message = "还剩最后一封，去找信封标记的驿站"
    end
    ctx.rect(134, 652, 1012, 52, navy, 22, 0.95)
    ctx.rect(150, 662, 77, 32, cream, 8)
    ctx.text("WASD", 188, 667, 19, navy, "center")
    ctx.text("或方向键飞行", 238, 666, 19, cream)
    ctx.text("点击驿站导航", 368, 666, 19, "#a8e3d8")
    ctx.rect(505, 666, 2, 24, cream, 1, 0.28)
    ctx.text(message, 758, 665, 20, gold, "center")
    ctx.rect(1010, 657, 121, 41, teal, 16)
    ctx.rect(1021, 663, 30, 30, cream, 7)
    ctx.text("R", 1036, 667, 19, navy, "center")
    ctx.text("重飞", 1065, 666, 19, cream)
end

local function mailStops(ctx, s, rules)
    for _, id in ipairs(rules.stops) do
        local x, y = point(ctx, id)
        local stop = s.entities[id]
        local color = stop.delivered and "#216956" or navy
        if s.target == id then
            ctx.rect(x - 68, y + 77, 136, 39, gold, 17)
        end
        ctx.rect(x - 65, y + 80, 130, 33, color, 15, 0.96)
        local badge = stop.delivered and (stop.gold and "gold" or "stamp") or "letter"
        image(ctx, badge, x - 42, y + 96, 28)
        ctx.text(stop.name, x + 14, y + 84, 20, cream, "center")
        local ticks = ctx.frame - stop.frame
        if stop.delivered and ticks < 56 then
            local t = ticks / 56
            image(ctx, badge, x + 55, y - 45 - t*54, 52 + 12*math.sin(t*3.14),
                  -15 + 23*t, math.min(1, (1-t)*3))
            for i=1, 8 do
                local a = .7854*i
                local r = 22 + t*85
                image(ctx, "spark", x + math.cos(a)*r, y + math.sin(a)*r - t*20,
                    10 + (i%3)*5, 120*t, 1-t)
            end
        end
    end
end

local function winds(ctx, s, rules)
    for i, id in ipairs(rules.winds) do
        local x, y = point(ctx, id)
        local ring = s.entities[id]
        if ring.ready then
            local a = ctx.time * 2.1 + i
            image(ctx, "spark", x + math.cos(a)*51, y + math.sin(a)*51, 19, a*45)
            image(ctx, "spark", x - math.cos(a)*54, y - math.sin(a)*54, 11, a*34)
        else
            ctx.rect(x - 25, y + 47, 50, 6, navy, 3)
            ctx.rect(x - 24, y + 48, 48 * (1 - ring.cooldown / rules.rechargeTicks), 4, cream, 2)
        end
        if i == 1 and s.lastWind == "" and s.delivered == 0 then
            ctx.rect(x - 54, y + 62, 108, 30, teal, 14)
            ctx.text("穿环加速", x, y + 66, 18, cream, "center")
        end
    end
    local x, y = point(ctx, "pilot")
    local p = s.entities.pilot
    if p.dx ~= 0 or p.dy ~= 0 then
        local carried = s.boost > 0
        for i=1, (carried and 8 or 4) do
            local t = (ctx.time*1.8 + i*.13) % 1
            local radius = 55 + t*(carried and 103 or 46)
            local sway = math.sin(i*4 + ctx.time*4)*11
            local u = x - radius*p.dx - sway*p.dy
            local v = y - radius*p.dy + sway*p.dx
            local r = 1 + (1-t)*3.5
            if carried then
                image(ctx, "spark", u, v, r*4, i*42, 1-t)
            else
                ctx.rect(u-r, v-r, 2*r, 2*r, cream, r, .82*(1-t))
            end
        end
    end
    if s.boost > 0 then
        ctx.rect(x-43, y+46, 86, 9, navy, 4)
        ctx.rect(x-41, y+48, 82 * s.boost / rules.boostTicks, 5, gold, 2)
    end
end

local function receipt(ctx, s, rules)
    ctx.rect(0, 0, 1280, 720, navy, 0, 0.41)
    ctx.image(art .. "receipt.png", 370, 230, 540, 260)
    ctx.text(s.gold == 3 and "乘风信使" or "云笺送达", 640, 254, 33, navy, "center")
    for i, id in ipairs(rules.stops) do
        local stamp = s.entities[id].gold and "gold" or "stamp"
        image(ctx, stamp, 640+(i-2)*80, 333, 59, 12*(i-2))
    end
    ctx.text(string.format("投递 3 封    金戳 %d 枚    飞行 %.1f 秒", s.gold, s.flightTicks/60),
             640, 370, 20, teal, "center")
    ctx.rect(527, 407, 226, 46, navy, 17)
    ctx.text("R    再飞一趟", 640, 416, 22, cream, "center")
    for i=1, 14 do
        local a = i*.449 + ctx.time*.21
        image(ctx, "spark", 640 + math.cos(a)*366, 360 + math.sin(a)*209, 12 + (i%4)*5, ctx.time*32)
    end
end

local function draw(ctx, rules)
    local s = ctx.state
    winds(ctx, s, rules)
    mailStops(ctx, s, rules)
    top(ctx, s)
    guidance(ctx, s)
    if s.phase == "complete" then receipt(ctx, s, rules) end
end

return {draw = draw}
