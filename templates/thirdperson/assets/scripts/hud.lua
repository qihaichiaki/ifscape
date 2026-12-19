-- Keep the lesson near the bottom of the frame and the next landmark in view.
local M = {}
local milk, gold, ink = "#fff9e9", "#ffda74", "#103248"

local function instructions(s)
    local action = s.pad and "X" or "F"
    if s.stage == "walk" then return s.pad and "左摇杆" or "WASD", "登上石阶，收取第一封飞信" end
    if s.stage == "return" then return s.pad and "A" or "空格", "回身跳过潮沟，找回第一封飞信" end
    if s.stage == "jump" then return s.pad and "A" or "空格", "助跑到金线，按住跳过潮沟" end
    if s.stage == "bell" then
        return s.near and action or nil, s.near and "敲响金铃，升起水闸" or "走近左侧的金铃"
    end
    if s.stage == "gate" then return nil, "穿过水闸，收取第二封飞信" end
    if s.stage == "board" then return nil, "走到青色渡舟的罗盘上" end
    if s.stage == "sailing" then return nil, "渡舟驶向远岸，稍候靠岸" end
    if s.stage == "shore" then return nil, "上岸收取最后一封飞信" end
    return s.near and action or nil, s.near and "投递所有飞信" or "走到红色邮筒的正面"
end

local function envelope(c, x, y, color)
    c.rect(x-13, y-9, 26, 18, color, 3)
    c.line(x-11, y-6, x, y+2, 2, ink)
    c.line(x, y+2, x+11, y-6, 2, ink)
end

local function landmark(c, id)
    if not id then return end
    local p = c.entity(id).position
    local rise = ({bell=1.73, postbox=2.41})[id] or .64
    local pixel = c.project(p[1], p[2]+rise, p[3])
    if pixel[3] < 0 or pixel[3] > 1 or pixel[1] < 20 or pixel[1] > 1260 then
        local camera = c.camera3D()
        local a, b = camera.eye, camera.target
        local side = (b[1]-a[1])*(p[3]-a[3]) - (b[3]-a[3])*(p[1]-a[1])
        local x, sign = side < 0 and 48 or 1232, side < 0 and -1 or 1
        c.rect(x-18,342,36,36,ink,18,.77)
        c.line(x-sign*5,352,x+sign*5,360,3,gold)
        c.line(x-sign*5,368,x+sign*5,360,3,gold)
        return
    end
    local x, y = pixel[1], pixel[2] + 3*math.sin(c.time*5)
    for i, color in ipairs({ink,gold}) do
        c.line(x-8, y-5, x, y+1, 8-2.5*i, color)
        c.line(x, y+1, x+8, y-5, 8-2.5*i, color)
    end
end

local function delivered(c, s)
    local fade = math.min(1, (c.frame-s.delivered)/32)
    c.gradient(0,0,742,720,"#072b43f0","#0d2e4100",true)
    c.text("DELIVERED", 82,232,16,gold,"left",fade,5)
    c.text("飞信已送达", 78,267,51,milk,"left",fade,3)
    c.line(82,348,328,348,2,gold,fade)
    c.text("三封飞信，一路好风。", 82,372,23,milk,"left",fade)
    if fade >= 1 then
        c.text(s.pad and "按 A 再出发" or "按空格再出发", 82,472,20,gold)
    end
end

function M.draw(c)
    if c.held("H") or c.held("PAD:BACK") then return end
    local s = c.state
    if s.phase == "won" then delivered(c, s) return end
    c.gradient(0,0,1280,154,"#04293f8c","#0b314500")
    c.gradient(0,507,1280,213,"#092b3d00","#052338ee")
    c.text("云桥信使", 44,28,29,milk,"left",1,3)
    c.text("SKY COURIER", 46,70,12,gold,"left",1,3.1)
    for i=1,3 do
        local x, y = 1090+i*43, 55
        local taken = s.collected["stamp"..i]
        c.rect(x-18,y-18,36,36,ink,18,.68)
        if taken then
            envelope(c, x, y, gold)
            c.arc(x,y,18,-90,360,1.4,gold)
        else
            c.arc(x,y,14,-90,360,1.4,milk,.73)
            c.rect(x-2,y-2,4,4,milk,2)
        end
    end
    landmark(c, s.target)
    local key, tip = instructions(s)
    if s.mustRelease then key, tip = nil, "已回到停靠点，松开方向再出发" end
    if key then
        local width = 22 + 17*utf8.len(key)
        c.rect(640-width/2,570,width,33,gold,8)
        c.text(key,640,574,19,ink,"center",1,1.2)
    elseif s.stage == "sailing" then
        c.arc(640,586,13,-90,360,3,milk,.36)
        c.arc(640,586,13,-90,s.voyage*360,3,gold)
    end
    c.text(tip,640,620,25,ink,"center",.6,1)
    c.text(tip,640,618,25,milk,"center",1,1)
    local help = s.pad and "右摇杆转动视角     ·     按下右摇杆回正     ·     START 重来"
                        or "鼠标拖动或 Q / E 转动视角     ·     C 回正     ·     R 重来"
    c.text(help,640,667,16,milk,"center",.91)
end

return M
