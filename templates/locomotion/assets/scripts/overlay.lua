-- Optional. The character, camera and pose code do not depend on this module.
local overlay = {}
local transitions = {
    land="落地", landIdle="落地", lateLand="落地", lateIdle="落地",
    takeoff="起跳", prepare="准备落地", start="起步", settle="收步"
}
local labels = {SPACE="空格", SHIFT="Shift", CTRL="Ctrl", TAB="Tab", UP="↑", DOWN="↓"}
local function isPad(key) return key:sub(1,4) == "PAD:" end

function overlay.input(c, s, pad)
    if not pad.connected or c.mouseHeld() or c.wheel ~= 0 then s.pad=false; return end
    local button = false
    for _, keys in pairs(c.config.controls) do
        for _, key in ipairs(keys) do
            if c.pressed(key) then
                -- Keyboard wins simultaneous presses, independent of table order.
                if not isPad(key) then s.pad=false; return end
                button = true
            end
        end
    end
    if button or pad.left[1] ~= 0 or pad.left[2] ~= 0 or pad.right[1] ~= 0 or pad.right[2] ~= 0 then
        s.pad=true
    end
end

local function controls(c, usePad)
    local enabled = c.state.bindings
    local function binding(action)
        for _, key in ipairs(c.config.controls[action]) do
            if isPad(key) == usePad then
                local short = usePad and key:sub(5) or key
                return labels[short] or short
            end
        end
        return "·"
    end
    local move = usePad and "左摇杆" or binding("forward")..binding("left")..binding("back")..binding("right")
    local view = usePad and "右摇杆" or "拖动"
    local hints = {move.."  移动", binding("walk").."  走"}
    if enabled.sprint then hints[#hints+1] = binding("sprint").."  冲刺" end
    hints[#hints+1] = binding("jump").."  跳"
    if enabled.jab then hints[#hints+1] = binding("jab").."  出拳" end
    if enabled.fall then hints[#hints+1] = binding("fall").."  受击" end
    if enabled.mantle then hints[#hints+1] = binding("mantle").."  披风" end
    hints[#hints+1] = view.."  镜头"
    hints[#hints+1] = binding("stats").."  数据"
    hints[#hints+1] = binding("help").."  隐藏"
    return table.concat(hints, "     ")
end

function overlay.draw(c)
    local s = c.state
    if s.help then
        local scale = math.min(c.width/1280,c.height/720)
        local h, x = c.height, c.width/2
        local width=(s.bindings.mantle and 1080 or 980)*scale
        c.rect(x-width/2,h-66*scale,width,42*scale,"#102435",7*scale,0.81)
        c.text(controls(c, s.pad==true), x,h-55*scale,17*scale,"#f0faff","center")
    end
    if not s.stats then return end
    local floor = s.actor.floorId or ""
    local foot = s.lastFoot==s.bindings.left and "左" or "右"
    if s.steps==0 then foot="—" end
    c.rect(24,24,284,134,"#102435",7,0.86)
    local speed = s.fall and s.motion=="fall" and s.fall.speed or s.speed
    c.text(string.format("%.2f m/s",speed),40,36,25,"#8effe6")
    local motion = s.motion=="approach" and "准备落地" or s.motion=="air" and "空中"
        or s.motion=="rest" and "站立" or "地面"
    if s.fall then
        motion = s.motion=="fall" and "倒地" or "起身"
        floor = s.fall.retry and "站立空间不足" or s.fall.fit and s.fall.fit.clip or "身体碰撞"
    end
    if s.fade < 1 then
        motion = string.format("%s  %.0f%%",transitions[s.rule] or motion,s.fade*100)
    end
    c.text(motion,290,44,15,"#f9af54","right")
    local detail = string.format("周期行程   %.2f m    上次落脚   %s",s.stride or 0,foot)
    if s.fall then
        detail = s.motion=="rise" and string.format("恢复进度   %.0f%%",100*s.phase)
            or string.format("骨段峰速    关节偏差  %.1f mm",1000*s.fall.gap)
    end
    c.text(detail,40,74,15,"#f0faff")
    c.rect(40,101,252,4,"#587084",2)
    c.rect(40,101,252*s.phase,4,"#f9af54",2)
    c.text(string.format("镜头距离   %.2f m    %s",s.view.length or 0,floor=="" and "空中" or floor),40,118,15,"#f0faff")
end

return overlay
